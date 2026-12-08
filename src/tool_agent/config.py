"""Načtení konfigurace z proměnných prostředí / souboru .env.

API klíč se nikdy nepíše do kódu – čte ho přímo Anthropic SDK
z proměnné ANTHROPIC_API_KEY (kterou sem doplní .env).
"""

import os
from dataclasses import dataclass

from dotenv import find_dotenv, load_dotenv

ALLOWED_EFFORTS = ("low", "medium", "high")


class ConfigError(Exception):
    """Chybějící nebo neplatné nastavení."""


@dataclass(frozen=True)
class Settings:
    model: str
    effort: str
    max_steps: int
    max_tokens: int


def load_settings() -> Settings:
    # usecwd=True: hledá .env od aktuální složky nahoru (funguje i při spuštění přes `uv run`)
    load_dotenv(find_dotenv(usecwd=True))

    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        raise ConfigError(
            "Chybí ANTHROPIC_API_KEY. Zkopíruj .env.example jako .env a doplň do něj svůj klíč."
        )

    effort = os.environ.get("CLAUDE_EFFORT", "low").strip().lower()
    if effort not in ALLOWED_EFFORTS:
        raise ConfigError(f"CLAUDE_EFFORT musí být jedno z {ALLOWED_EFFORTS}, ne '{effort}'.")

    try:
        max_steps = int(os.environ.get("MAX_STEPS", "8"))
    except ValueError as exc:
        raise ConfigError("MAX_STEPS musí být celé číslo.") from exc
    if not 1 <= max_steps <= 50:
        raise ConfigError("MAX_STEPS musí být mezi 1 a 50.")

    return Settings(
        model=os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5").strip(),
        effort=effort,
        max_steps=max_steps,
        max_tokens=16000,
    )
