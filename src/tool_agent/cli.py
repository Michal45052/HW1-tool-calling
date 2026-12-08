"""Příkazová řádka aplikace.

  uv run tool-agent chat                 interaktivní chat (konverzace se ukládají do history/)
  uv run tool-agent chat --pokracuj      naváže na poslední uloženou konverzaci
  uv run tool-agent ask "dotaz"          jeden dotaz
  uv run tool-agent web                  webové rozhraní s živým průběhem (http://127.0.0.1:8000)
  uv run tool-agent scenarios            testovací scénáře ze zadání (volá skutečné API)
  uv run tool-agent scenarios --only 1,5 jen vybrané scénáře
  přepínač -v / --verbose                podrobný log kroků i do terminálu

Každý běh se loguje do souboru logs/agent.log.
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import anthropic

from . import history
from .agent import Agent, AgentResult, ToolCall
from .config import ConfigError, Settings, load_settings
from .scenarios import SCENARIOS, check

LOG_FILE = Path("logs") / "agent.log"

# Ceny v USD za milion tokenů (vstup, výstup) – jen pro orientační odhad útraty.
PRICES_PER_MTOK = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

# ---------------------------------------------------------------------- logování


def setup_logging(verbose: bool) -> None:
    LOG_FILE.parent.mkdir(exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    )
    root.addHandler(file_handler)

    if verbose:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(logging.Formatter("  [log] %(message)s"))
        root.addHandler(console)

    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# ------------------------------------------------------------------------- výpis


def _short(value, limit: int = 40) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def print_tool_call(call: ToolCall) -> None:
    args = ", ".join(f"{key}={_short(value)}" for key, value in call.input.items())
    duration = f"{call.duration_ms:.0f} ms"
    if call.is_error:
        print(f"  🔧 {call.name}({args}) ✗ {duration} · {_short(call.output, 90)}")
    else:
        print(f"  🔧 {call.name}({args}) ✓ {duration}")


def estimate_cost(result: AgentResult, model: str) -> float | None:
    if model not in PRICES_PER_MTOK:
        return None
    price_in, price_out = PRICES_PER_MTOK[model]
    return (result.input_tokens * price_in + result.output_tokens * price_out) / 1_000_000


def print_summary(result: AgentResult, settings: Settings) -> None:
    parts = [
        f"{result.llm_calls}× LLM",
        f"{len(result.tool_calls)}× nástroj",
        f"{result.input_tokens + result.output_tokens:,} tokenů".replace(",", " "),
    ]
    cost = estimate_cost(result, settings.model)
    if cost is not None:
        parts.append(f"≈ {cost:.3f} $")
    print(f"  ({' · '.join(parts)})")


def api_error_message(exc: anthropic.APIError) -> str:
    if isinstance(exc, anthropic.AuthenticationError):
        return "Neplatný API klíč – zkontroluj ANTHROPIC_API_KEY v souboru .env."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "API klíč nemá oprávnění (nebo došel kredit / byl dosažen limit útraty)."
    if isinstance(exc, anthropic.NotFoundError):
        return "Model nenalezen – zkontroluj CLAUDE_MODEL v souboru .env."
    if isinstance(exc, anthropic.RateLimitError):
        return "Příliš mnoho požadavků (rate limit) – chvíli počkej a zkus to znovu."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Nepodařilo se spojit s API – zkontroluj připojení k internetu."
    if isinstance(exc, anthropic.APIStatusError):
        return f"Chyba API ({exc.status_code}): {exc.message}"
    return f"Chyba API: {exc}"


# ----------------------------------------------------------------------- příkazy


def cmd_ask(settings: Settings, question: str) -> int:
    agent = Agent(settings, on_tool_call=print_tool_call)
    try:
        result = agent.ask(question)
    except anthropic.APIError as exc:
        print(f"❌ {api_error_message(exc)}")
        return 1
    print(f"\n🤖 {result.answer}\n")
    print_summary(result, settings)
    return 0


CHAT_HELP = """Příkazy:
  /historie   seznam uložených konverzací
  /nacti N    načte konverzaci číslo N a pokračuje v ní
  /novy       nová konverzace
  /konec      ukončit
"""


def _print_history_list() -> list[history.ConversationInfo]:
    conversations = history.list_conversations()[:20]
    if not conversations:
        print("  (zatím žádné uložené konverzace)\n")
        return conversations
    for number, info in enumerate(conversations, start=1):
        print(f"  {number:>2}. {info.updated[:16].replace('T', ' ')}  "
              f"({info.questions}× dotaz)  {_short(info.first_question, 50)}")
    print()
    return conversations


def cmd_chat(settings: Settings, resume: bool) -> int:
    agent = Agent(settings, on_tool_call=print_tool_call)
    history_path = history.new_path()
    print(f"Asistent s nástroji (model {settings.model}). Napiš dotaz.")
    print(CHAT_HELP)

    if resume:
        conversations = history.list_conversations()
        if conversations:
            history_path = conversations[0].path
            agent.messages = history.load(history_path)
            print(f"  (pokračuji v poslední konverzaci – {history.summary(agent.messages)})\n")
        else:
            print("  (žádná uložená konverzace, začínám novou)\n")

    while True:
        try:
            question = input("🧑 Ty: ").strip().lstrip("﻿")  # BOM z přesměrovaného vstupu
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not question:
            continue
        command, _, argument = question.lower().partition(" ")
        if command in ("/konec", "/exit", "/quit"):
            break
        if command in ("/pomoc", "/help"):
            print(CHAT_HELP)
            continue
        if command in ("/novy", "/nový", "/new"):
            agent.reset()
            history_path = history.new_path()
            print("  (začínáme novou konverzaci)\n")
            continue
        if command == "/historie":
            _print_history_list()
            continue
        if command in ("/nacti", "/načti"):
            conversations = history.list_conversations()[:20]
            if not argument.strip().isdigit() or not 1 <= int(argument) <= len(conversations):
                print("  Použití: /nacti N (číslo z /historie)\n")
                continue
            history_path = conversations[int(argument) - 1].path
            agent.messages = history.load(history_path)
            print(f"  (načteno – {history.summary(agent.messages)})\n")
            continue
        if command.startswith("/"):
            print(f"  Neznámý příkaz {command}.\n{CHAT_HELP}")
            continue

        try:
            result = agent.ask(question)
        except anthropic.APIError as exc:
            print(f"❌ {api_error_message(exc)}\n")
            continue
        except KeyboardInterrupt:
            print("\n  (dotaz přerušen)\n")
            continue
        print(f"\n🤖 {result.answer}\n")
        print_summary(result, settings)
        print()

        try:
            history.save(history_path, agent.messages, settings.model)
        except OSError as exc:
            print(f"  ⚠️ Historii se nepodařilo uložit: {exc}\n")

    print("Měj se! 👋")
    return 0


def cmd_web(settings: Settings, port: int, open_browser: bool) -> int:
    import threading
    import webbrowser

    import uvicorn

    from .web import create_app

    url = f"http://127.0.0.1:{port}"
    print(f"🌐 Webové rozhraní běží na {url}  (ukončíš Ctrl+C)")
    if open_browser:
        threading.Timer(1.5, webbrowser.open, args=[url]).start()
    # host 127.0.0.1 = dostupné jen z tohoto počítače
    uvicorn.run(create_app(settings), host="127.0.0.1", port=port, log_level="warning")
    return 0


def cmd_scenarios(settings: Settings, only: str | None) -> int:
    selected = SCENARIOS
    if only:
        wanted = {part.strip() for part in only.split(",")}
        selected = [s for s in SCENARIOS if s.id in wanted]
        if not selected:
            print(f"Žádný scénář s id {only}. Dostupná id: {', '.join(s.id for s in SCENARIOS)}")
            return 2

    passed, total_cost = 0, 0.0
    for scenario in selected:
        print("=" * 78)
        print(f"Scénář {scenario.id}: {scenario.title}")
        print(f"❓ {scenario.question}")
        print(f"   Očekávám: {scenario.expected}")
        agent = Agent(settings, on_tool_call=print_tool_call)  # každý scénář s čistou historií
        try:
            result = agent.ask(scenario.question)
        except anthropic.APIError as exc:
            print(f"❌ {api_error_message(exc)}")
            continue

        print(f"\n🤖 {result.answer}\n")
        print_summary(result, settings)
        total_cost += estimate_cost(result, settings.model) or 0.0
        problems = check(scenario, result)
        if problems:
            print(f"❌ NEPROŠEL: {'; '.join(problems)}")
        else:
            passed += 1
            print("✅ PROŠEL")

    print("=" * 78)
    print(f"Výsledek: {passed}/{len(selected)} scénářů prošlo · celkem ≈ {total_cost:.3f} $")
    return 0 if passed == len(selected) else 1


# -------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # aby se ve Windows správně zobrazila čeština
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(prog="tool-agent", description="LLM asistent s nástroji.")
    parser.add_argument("-v", "--verbose", action="store_true", help="podrobný log do terminálu")
    commands = parser.add_subparsers(dest="command", required=True)
    chat = commands.add_parser("chat", help="interaktivní chat (konverzace se ukládají)")
    chat.add_argument(
        "--pokracuj", action="store_true", help="navázat na poslední uloženou konverzaci"
    )
    ask = commands.add_parser("ask", help="jeden dotaz")
    ask.add_argument("question", nargs="+", help="text dotazu")
    web = commands.add_parser("web", help="webové rozhraní na http://127.0.0.1:8000")
    web.add_argument("--port", type=int, default=8000, help="port serveru (výchozí 8000)")
    web.add_argument("--no-browser", action="store_true", help="neotevírat prohlížeč")
    scenarios = commands.add_parser("scenarios", help="spustí testovací scénáře (volá API)")
    scenarios.add_argument("--only", help="jen vybrané scénáře, např. --only 1,5")
    args = parser.parse_args(argv)

    setup_logging(args.verbose)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"❌ {exc}")
        return 2

    if args.command == "ask":
        return cmd_ask(settings, " ".join(args.question))
    if args.command == "chat":
        return cmd_chat(settings, resume=args.pokracuj)
    if args.command == "web":
        return cmd_web(settings, args.port, open_browser=not args.no_browser)
    return cmd_scenarios(settings, args.only)


if __name__ == "__main__":
    sys.exit(main())
