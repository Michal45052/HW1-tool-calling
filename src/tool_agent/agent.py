"""Smyčka agenta – srdce aplikace.

1. Dotaz uživatele se pošle LLM spolu se seznamem nástrojů.
2. LLM buď odpoví rovnou (stop_reason "end_turn"),
   nebo požádá o jeden či více nástrojů (stop_reason "tool_use").
3. Program nástroje spustí, výsledky (i chyby) pošle zpět LLM a pokračuje bodem 2.
4. Smyčka končí finální textovou odpovědí, nebo po MAX_STEPS voláních (pojistka).

Agent nezná konkrétní nástroje – dostane je jako seznam objektů Tool.
"""

import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

import anthropic
from pydantic import ValidationError

from .config import Settings
from .tools import ALL_TOOLS, Tool, ToolError

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """Jsi užitečný asistent. Odpovídej česky, stručně a věcně.

Máš k dispozici nástroje. Pro převody a jakékoli údaje, které nástroje umí zjistit, \
je vždy použij místo odhadu z hlavy. Každý výpočet, i jednoduché sčítání nebo dělení, \
prováděj nástrojem calculate – nepočítej z hlavy. Když potřebuješ spočítat víc hodnot, \
zavolej calculate pro každou z nich. Na obecné otázky, které nástroj nepotřebují, odpověz přímo.

Hody kostkou a odpovědi věštecké koule nikdy nevymýšlej – vždy použij nástroj a výsledek \
sděl přesně. Odpověď koule podávej jako zábavu, ne jako skutečnou radu. Na vulgární, \
nevhodné nebo nebezpečné otázky kostky ani kouli nepoužívej a slušně odmítni. Pokud otázka \
naznačuje, že je někdo v ohrožení, odpověz vážně a s ohledem na jeho bezpečí.

Když nástroj vrátí chybu, vysvětli uživateli srozumitelně, co se stalo. \
Pokud chybu způsobil špatně zadaný vstup a dokážeš ho opravit, zkus nástroj zavolat znovu."""

# Modely, u kterých umí API při odmítnutí (stop_reason "refusal") automaticky
# zopakovat dotaz na záložním modelu. U ostatních se parametr neposílá.
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_PARALLEL_TOOLS = 8  # kolik nástrojů může běžet současně


@dataclass
class ToolCall:
    """Záznam o jednom spuštění nástroje (pro výpis a logování)."""

    name: str
    input: Any
    output: str
    is_error: bool
    duration_ms: float


@dataclass
class AgentResult:
    answer: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    llm_calls: int = 0
    stop_reason: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


class Agent:
    def __init__(
        self,
        settings: Settings,
        tools: list[Tool] = ALL_TOOLS,
        client=None,
        on_tool_call: Callable[[ToolCall], None] | None = None,
        on_step: Callable[[int], None] | None = None,
    ):
        self.settings = settings
        self.client = client or anthropic.Anthropic()  # klíč si SDK vezme z ANTHROPIC_API_KEY
        self.tools = {tool.name: tool for tool in tools}
        self.tool_schemas = [tool.schema() for tool in tools]
        self.messages: list[dict] = []  # historie konverzace (navazující dotazy ji sdílejí)
        # Volitelná hlášení průběhu (pro výpis v CLI a živý průběh na webu):
        self.on_tool_call = on_tool_call  # po každém spuštění nástroje
        self.on_step = on_step  # před každým voláním LLM (číslo kroku)

    def reset(self) -> None:
        self.messages = []

    # ------------------------------------------------------------------ smyčka

    def ask(self, question: str) -> AgentResult:
        log.info("Dotaz uživatele: %s", question)
        checkpoint = len(self.messages)
        self.messages.append({"role": "user", "content": question})
        try:
            return self._run()
        except BaseException:
            # Selhalo API (síť, limit...) nebo uživatel stiskl Ctrl+C: vrátíme historii
            # do stavu před dotazem, aby šlo v konverzaci normálně pokračovat.
            del self.messages[checkpoint:]
            raise

    def _run(self) -> AgentResult:
        result = AgentResult(answer="")

        for step in range(1, self.settings.max_steps + 1):
            log.info("Krok %d: volám LLM (%s)", step, self.settings.model)
            if self.on_step:
                self.on_step(step)
            response = self._call_llm()
            result.llm_calls += 1
            result.stop_reason = response.stop_reason
            result.input_tokens += response.usage.input_tokens
            result.output_tokens += response.usage.output_tokens

            # Celou odpověď modelu (včetně tool_use a thinking bloků) uložíme do historie beze změny.
            self.messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason != "tool_use":
                result.answer = self._final_text(response)
                log.info("Hotovo (stop_reason=%s) po %d volání LLM", response.stop_reason, step)
                return result

            tool_uses = [block for block in response.content if block.type == "tool_use"]
            executed = self._execute_tools(tool_uses)
            result.tool_calls.extend(call for _, call in executed)

            # Všechny výsledky jdou zpět v JEDNÉ zprávě role "user" (ve stejném pořadí jako požadavky).
            self.messages.append({"role": "user", "content": [block for block, _ in executed]})

        log.warning("Dosažen limit %d volání LLM – zastavuji.", self.settings.max_steps)
        result.answer = (
            f"Zastavil jsem se: dosažen limit {self.settings.max_steps} kroků. "
            "Zkus dotaz rozdělit na menší části."
        )
        result.stop_reason = "max_steps"
        # Uzavřeme tah asistenta, aby šlo v konverzaci normálně pokračovat.
        self.messages.append({"role": "assistant", "content": result.answer})
        return result

    # ----------------------------------------------------------------- pomocné

    def _call_llm(self):
        params = dict(
            model=self.settings.model,
            max_tokens=self.settings.max_tokens,
            system=SYSTEM_PROMPT,
            tools=self.tool_schemas,
            messages=self.messages,
            output_config={"effort": self.settings.effort},
        )
        if self.settings.model in _FALLBACK_MODELS:
            return self.client.beta.messages.create(
                **params, betas=[_FALLBACK_BETA], fallbacks="default"
            )
        return self.client.messages.create(**params)

    def _execute_tools(self, blocks: list) -> list[tuple[dict, ToolCall]]:
        """Spustí nástroje; když jich model chce víc najednou, běží současně ve vláknech.

        Nezávislé nástroje (např. počasí pro Prahu a Řím) tak na sebe nečekají.
        Výsledky se vrací ve stejném pořadí, v jakém o ně model požádal.
        """
        if len(blocks) == 1:
            executed = [self._execute_tool(blocks[0])]
            self._report(executed[0][1])
            return executed

        log.info("Spouštím %d nástroje paralelně", len(blocks))
        results: list[tuple[dict, ToolCall] | None] = [None] * len(blocks)
        with ThreadPoolExecutor(max_workers=min(len(blocks), MAX_PARALLEL_TOOLS)) as pool:
            futures = {pool.submit(self._execute_tool, block): i for i, block in enumerate(blocks)}
            for future in as_completed(futures):  # hlásíme v pořadí, jak nástroje doběhnou
                index = futures[future]
                results[index] = future.result()  # _execute_tool výjimky nevyhazuje
                self._report(results[index][1])
        return results

    def _report(self, call: ToolCall) -> None:
        if self.on_tool_call:
            self.on_tool_call(call)

    def _execute_tool(self, block) -> tuple[dict, ToolCall]:
        """Spustí jeden nástroj. Nikdy nevyhodí výjimku – chyba se vrátí modelu s is_error=True."""
        started = time.perf_counter()
        tool = self.tools.get(block.name)
        is_error = True
        try:
            if tool is None:
                raise ToolError(
                    f"Nástroj '{block.name}' neexistuje. Dostupné: {', '.join(self.tools)}."
                )
            if not isinstance(block.input, dict):
                raise ToolError("Argumenty nástroje musí být JSON objekt.")
            output = json.dumps(tool.run(block.input), ensure_ascii=False)
            is_error = False
        except ValidationError as exc:
            output = "Neplatné argumenty: " + _format_validation_error(exc)
        except ToolError as exc:
            output = f"Chyba: {exc}"
        except Exception:
            log.exception("Neočekávaná chyba v nástroji %s", block.name)
            output = "Chyba: nástroj selhal neočekávanou chybou. Zkus to jinak nebo to oznam uživateli."

        duration_ms = (time.perf_counter() - started) * 1000
        log.info(
            "Nástroj %s(%s) -> %s%s",
            block.name,
            json.dumps(block.input, ensure_ascii=False),
            "CHYBA: " if is_error else "",
            output,
        )
        result_block = {
            "type": "tool_result",
            "tool_use_id": block.id,  # musí odpovídat id z požadavku modelu
            "content": output,
            "is_error": is_error,
        }
        return result_block, ToolCall(block.name, block.input, output, is_error, duration_ms)

    @staticmethod
    def _final_text(response) -> str:
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        if response.stop_reason == "refusal":
            return text or "Model odmítl na tento dotaz odpovědět."
        if response.stop_reason == "max_tokens":
            return text + "\n\n(Odpověď byla zkrácena – model dosáhl limitu délky.)"
        return text


def _format_validation_error(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(item) for item in error["loc"]) or "vstup"
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)
