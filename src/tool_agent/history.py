"""Ukládání a načítání historie konverzací (složka history/, soubory JSON).

Ukládá se celá historie zpráv tak, jak šla do API – včetně volání nástrojů
a jejich výsledků –, takže po načtení model přesně ví, o čem byla řeč.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

HISTORY_DIR = Path("history")


@dataclass(frozen=True)
class ConversationInfo:
    path: Path
    updated: str
    first_question: str
    questions: int


def to_jsonable(messages: list[dict]) -> list[dict]:
    """Převede zprávy na čisté JSON struktury (objekty z SDK → slovníky)."""
    converted = []
    for message in messages:
        content = message["content"]
        if isinstance(content, list):
            content = [
                block.to_dict() if hasattr(block, "to_dict") else block for block in content
            ]
        converted.append({"role": message["role"], "content": content})
    return converted


def new_path() -> Path:
    return HISTORY_DIR / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.json"


def save(path: Path, messages: list[dict], model: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "model": model,
        "updated": datetime.now().isoformat(timespec="seconds"),
        "messages": to_jsonable(messages),
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["messages"]


def _user_questions(messages: list[dict]) -> list[str]:
    # dotazy uživatele = zprávy role "user" s textem (ne s výsledky nástrojů)
    return [m["content"] for m in messages if m["role"] == "user" and isinstance(m["content"], str)]


def list_conversations() -> list[ConversationInfo]:
    """Uložené konverzace, nejnovější první. Poškozené soubory přeskočí."""
    conversations = []
    for path in sorted(HISTORY_DIR.glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            questions = _user_questions(data["messages"])
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            continue
        if questions:
            conversations.append(
                ConversationInfo(path, data.get("updated", "?"), questions[0], len(questions))
            )
    return conversations


def summary(messages: list[dict]) -> str:
    questions = _user_questions(messages)
    if not questions:
        return "prázdná"
    count = len(questions)
    word = "dotaz" if count == 1 else "dotazy" if 2 <= count <= 4 else "dotazů"
    return f"{count} {word}, poslední: „{questions[-1]}“"


# ---------------------------------------------------------------- pro web

def is_conversation_name(name: str) -> bool:
    """Jen názvy, které vytváří new_path() – brání zápisu/mazání mimo složku history/."""
    try:
        datetime.strptime(name, "%Y-%m-%d_%H-%M-%S.json")
    except ValueError:
        return False
    return True


def delete(path: Path) -> None:
    path.unlink(missing_ok=True)


def transcript(messages: list[dict]) -> list[dict]:
    """Uložené zprávy → kola pro zobrazení: otázka, volané nástroje, odpověď."""
    turns: list[dict] = []
    pending: dict[str, dict] = {}  # tool_use_id → volání čekající na výsledek
    for message in to_jsonable(messages):
        content = message["content"]
        if message["role"] == "user" and isinstance(content, str):
            turns.append({"question": content, "tools": [], "answer": ""})
            continue
        if not turns or not isinstance(content, list):
            continue
        turn = turns[-1]
        for block in content:
            kind = block.get("type")
            if kind == "tool_use":
                pending[block["id"]] = {"name": block["name"], "input": block.get("input", {})}
            elif kind == "text" and message["role"] == "assistant":
                turn["answer"] = (turn["answer"] + "\n\n" + block["text"]).strip()
            elif kind == "tool_result":
                call = pending.pop(block.get("tool_use_id"), {"name": "?", "input": {}})
                output = block.get("content", "")
                if isinstance(output, list):  # výsledek může být i seznam textových bloků
                    output = "\n".join(part.get("text", "") for part in output)
                turn["tools"].append(
                    {**call, "output": output, "is_error": bool(block.get("is_error")),
                     "duration_ms": None}
                )
    return turns
