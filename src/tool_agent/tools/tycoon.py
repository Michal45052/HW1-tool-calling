"""Nástroj `tycoon_catalog` – vyhledávání v lokálním katalogu podniků (vymyšlená tycoon hra).

Data jsou v souboru data/tycoon_catalog.json. Nástroj umí hledat podle názvu,
kategorie, ceny a úrovně hráče a řadit výsledky. Návratnost investice schválně
nepočítá – na to má model kalkulačku.
"""

import json
import unicodedata
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .base import Tool, ToolError

CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "tycoon_catalog.json"

Category = Literal["jídlo a pití", "služby", "zábava", "technologie", "ubytování", "výroba"]


class Business(BaseModel):
    """Jeden podnik v katalogu – kontroluje i to, že je datový soubor v pořádku."""

    id: int
    name: str
    category: Category
    price: int = Field(gt=0)
    monthly_income: int = Field(ge=0)
    monthly_costs: int = Field(ge=0)
    employees: int = Field(ge=0)
    unlock_level: int = Field(ge=1)
    description: str


class TycoonCatalogInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(
        default=None,
        max_length=100,
        description="Hledaný text v názvu nebo popisu podniku, např. 'pizzerie'. Nevadí diakritika.",
    )
    category: Category | None = Field(default=None, description="Jen podniky z této kategorie.")
    max_price: int | None = Field(
        default=None, ge=0, description="Jen podniky s cenou nejvýše tolik Kč (rozpočet hráče)."
    )
    player_level: int | None = Field(
        default=None, ge=1, le=100, description="Jen podniky odemčené pro hráče této úrovně."
    )
    sort_by: Literal["price", "monthly_profit", "employees", "name"] = Field(
        default="price", description="Podle čeho řadit výsledky."
    )
    descending: bool = Field(default=False, description="True = od největšího po nejmenší.")
    limit: int = Field(default=12, ge=1, le=12, description="Kolik podniků nejvýše vrátit.")


def _normalize(text: str) -> str:
    """Malá písmena bez diakritiky: 'Kavárna' → 'kavarna'."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


@cache
def load_catalog() -> tuple[Business, ...]:
    try:
        raw = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ToolError(f"Katalog podniků se nepodařilo načíst ({exc}).") from exc
    return tuple(TypeAdapter(list[Business]).validate_python(raw))


def tycoon_catalog(args: TycoonCatalogInput) -> dict:
    businesses = list(load_catalog())

    if args.query:
        needle = _normalize(args.query)
        businesses = [
            b for b in businesses if needle in _normalize(f"{b.name} {b.description}")
        ]
    if args.category:
        businesses = [b for b in businesses if b.category == args.category]
    if args.max_price is not None:
        businesses = [b for b in businesses if b.price <= args.max_price]
    if args.player_level is not None:
        businesses = [b for b in businesses if b.unlock_level <= args.player_level]

    def sort_key(business: Business):
        if args.sort_by == "monthly_profit":
            return business.monthly_income - business.monthly_costs
        if args.sort_by == "name":
            return _normalize(business.name)
        return getattr(business, args.sort_by)

    businesses.sort(key=sort_key, reverse=args.descending)

    results = [
        {
            **business.model_dump(),
            "monthly_profit": business.monthly_income - business.monthly_costs,
        }
        for business in businesses[: args.limit]
    ]
    response = {"count": len(results), "currency": "CZK", "businesses": results}
    if not results:
        response["note"] = "Žádný podnik neodpovídá zadaným filtrům."
    return response


TOOL = Tool(
    name="tycoon_catalog",
    description=(
        "Vyhledá podniky v katalogu tycoon hry (stánek, pizzerie, kino, hotel, zábavní park...). "
        "Vrací cenu, měsíční příjem, náklady a zisk v Kč, počet zaměstnanců a úroveň, od které "
        "se podnik odemkne. Umí filtrovat podle názvu, kategorie, rozpočtu a úrovně hráče a "
        "řadit (např. podle zisku). Bez filtrů vrátí celý katalog. Údaje o podnicích neodhaduj, "
        "vždy je zjisti tímto nástrojem."
    ),
    input_model=TycoonCatalogInput,
    func=tycoon_catalog,
)
