"""Nástroj `name_days` – české jmeniny (občanský kalendář).

Data: src/tool_agent/data/name_days.json, stažená skriptem scripts/download_name_days.py
ze svatky.adresa.info. Zdroj u některých dní uvádí místo jména (nebo vedle něj)
státní svátek či významný den – ty poznáme podle toho, že mají víc slov nebo číslici
(„Nový rok“, „1. svátek vánoční“), a vracíme je zvlášť.
"""

import difflib
import json
import unicodedata
from functools import cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .base import Tool, ToolError

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "name_days.json"
_DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]  # 29. 2. má svátek Horymír


class NameDaysInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str | None = Field(
        default=None,
        pattern=r"^(\d{4}-)?\d{1,2}-\d{1,2}$",
        description="Datum, pro které hledat, kdo má svátek: 'MM-DD' (12-24) nebo 'RRRR-MM-DD'.",
    )
    name: str | None = Field(
        default=None,
        min_length=2,
        max_length=40,
        description="Jméno, pro které hledat datum svátku, v oficiálním tvaru (Michal, ne Míša).",
    )

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.date is None) == (self.name is None):
            raise ValueError("zadej právě jedno z polí 'date' nebo 'name'")
        return self


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _is_holiday(entry: str) -> bool:
    return " " in entry or any(char.isdigit() for char in entry)


def _human_date(key: str) -> str:
    month, day = key.split("-")
    return f"{int(day)}. {int(month)}."


@cache
def load_calendar() -> dict[str, dict[str, list[str]]]:
    """{"MM-DD": {"names": [...], "holidays": [...]}}"""
    try:
        raw: dict[str, list[str]] = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ToolError(f"Kalendář jmenin se nepodařilo načíst ({exc}).") from exc
    return {
        key: {
            "names": [e for e in entries if not _is_holiday(e)],
            "holidays": [e for e in entries if _is_holiday(e)],
        }
        for key, entries in raw.items()
    }


def _by_date(date_text: str) -> dict:
    month, day = (int(part) for part in date_text.split("-")[-2:])
    if not 1 <= month <= 12 or not 1 <= day <= _DAYS_IN_MONTH[month - 1]:
        raise ToolError(f"Datum {day}. {month}. neexistuje.")
    key = f"{month:02d}-{day:02d}"
    entry = load_calendar()[key]
    return {"date": _human_date(key), **entry}


def _by_name(name: str) -> dict:
    wanted = _normalize(name)
    index: dict[str, list[tuple[str, str]]] = {}  # normalizované jméno → [(jméno, MM-DD)]
    for key, entry in load_calendar().items():
        for original in entry["names"]:
            index.setdefault(_normalize(original), []).append((original, key))

    if wanted in index:
        matches = index[wanted]
        return {
            "name": matches[0][0],
            "found": True,
            "dates": [_human_date(key) for _, key in matches],
        }

    suggestions = difflib.get_close_matches(wanted, index, n=3, cutoff=0.75)
    return {
        "name": name,
        "found": False,
        "note": "Jméno v českém občanském kalendáři není (zkus oficiální tvar, ne zdrobnělinu).",
        "similar_names": [
            {"name": index[s][0][0], "dates": [_human_date(k) for _, k in index[s]]}
            for s in suggestions
        ],
    }


def name_days(args: NameDaysInput) -> dict:
    if args.date is not None:
        return _by_date(args.date)
    return _by_name(args.name)


TOOL = Tool(
    name="name_days",
    description=(
        "České jmeniny podle občanského kalendáře. Zadej buď 'date' (kdo má v ten den svátek, "
        "vrátí i státní svátky a významné dny), nebo 'name' (kdy má jméno svátek). "
        "Pro 'dnes' nejdřív zjisti dnešní datum nástrojem get_current_datetime. "
        "Zdrobněliny (Míša, Honza) převeď na oficiální tvar (Michal/Michaela, Jan); když může "
        "zdrobnělina patřit k více jménům (Míša = Michal i Michaela), zjisti a uveď všechna."
    ),
    input_model=NameDaysInput,
    func=name_days,
)
