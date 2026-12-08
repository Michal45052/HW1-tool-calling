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
