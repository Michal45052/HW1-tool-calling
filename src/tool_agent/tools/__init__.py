"""Registr všech nástrojů, které má agent k dispozici.

Nový nástroj = nový soubor s objektem TOOL + jeden řádek do ALL_TOOLS.
Hlavní logika aplikace (agent.py) o konkrétních nástrojích nic neví.
"""

from . import calculator, chance, currency, dates, name_days, outfit, queen, tycoon, weather
from .base import Tool, ToolError

ALL_TOOLS: list[Tool] = [
    calculator.TOOL,
    currency.TOOL,
    *dates.TOOLS,
    tycoon.TOOL,
    *chance.TOOLS,
    name_days.TOOL,
    weather.TOOL,
    outfit.TOOL,
    queen.TOOL,
]

TOOLS_BY_NAME: dict[str, Tool] = {tool.name: tool for tool in ALL_TOOLS}

__all__ = ["ALL_TOOLS", "TOOLS_BY_NAME", "Tool", "ToolError"]
