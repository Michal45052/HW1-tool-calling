"""Nástroj `convert_currency` – převod měn podle aktuálního kurzovního lístku ČNB.

Data: veřejné API České národní banky (bez API klíče)
https://api.cnb.cz/cnbapi/exrates/daily

ČNB uvádí, kolik korun stojí `amount` jednotek dané měny (např. 100 JPY = 9,6 Kč).
Převod mezi dvěma cizími měnami jde přes koruny: EUR → CZK → USD.
"""

import json
import threading
import time
import urllib.error
import urllib.request

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .base import Tool, ToolError

CNB_URL = "https://api.cnb.cz/cnbapi/exrates/daily?lang=EN"
_CACHE_SECONDS = 3600  # kurzy ČNB se mění jednou denně, stačí stahovat jednou za hodinu
_TIMEOUT_SECONDS = 10

_cache: dict = {"fetched_at": 0.0, "rates": None, "valid_for": None}
_cache_lock = threading.Lock()  # nástroj může běžet ve více vláknech zároveň (paralelní volání)


class ConvertCurrencyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float = Field(gt=0, le=1e12, description="Částka k převodu, např. 100.")
    from_currency: str = Field(
        pattern=r"^[A-Za-z]{3}$", description="Kód zdrojové měny podle ISO 4217, např. EUR."
    )
    to_currency: str = Field(
        pattern=r"^[A-Za-z]{3}$", description="Kód cílové měny podle ISO 4217, např. CZK."
    )

    @field_validator("from_currency", "to_currency")
    @classmethod
    def _uppercase(cls, value: str) -> str:
        return value.upper()


def _fetch_rates() -> tuple[dict[str, float], str]:
    """Stáhne kurzovní lístek. Vrací ({kód: Kč za 1 jednotku}, datum platnosti)."""
    request = urllib.request.Request(CNB_URL, headers={"User-Agent": "tool-agent-homework/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            data = json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ToolError(f"Kurzy ČNB se nepodařilo stáhnout ({exc}). Zkus to později.") from exc

    try:
        rates = {row["currencyCode"]: row["rate"] / row["amount"] for row in data["rates"]}
        valid_for = data["rates"][0]["validFor"]
    except (KeyError, IndexError, TypeError, ZeroDivisionError) as exc:
        raise ToolError("ČNB vrátila data v neočekávaném formátu.") from exc

    rates["CZK"] = 1.0
    return rates, valid_for


def _get_rates() -> tuple[dict[str, float], str]:
    with _cache_lock:
        if _cache["rates"] is None or time.time() - _cache["fetched_at"] > _CACHE_SECONDS:
            _cache["rates"], _cache["valid_for"] = _fetch_rates()
            _cache["fetched_at"] = time.time()
        return _cache["rates"], _cache["valid_for"]


def convert_currency(args: ConvertCurrencyInput) -> dict:
    rates, valid_for = _get_rates()

    for code in (args.from_currency, args.to_currency):
        if code not in rates:
            raise ToolError(
                f"Měnu '{code}' ČNB nevede. Dostupné měny: {', '.join(sorted(rates))}."
            )

    czk_per_from = rates[args.from_currency]
    czk_per_to = rates[args.to_currency]
    rate = czk_per_from / czk_per_to  # kolik cílové měny dostanu za 1 jednotku zdrojové

    return {
        "amount": args.amount,
        "from_currency": args.from_currency,
        "to_currency": args.to_currency,
        "result": round(args.amount * rate, 2),
        "rate": round(rate, 6),
        "rates_valid_for": valid_for,
        "source": "Česká národní banka",
    }


TOOL = Tool(
    name="convert_currency",
    description=(
        "Převede částku mezi měnami podle aktuálního kurzovního lístku České národní banky. "
        "Použij vždy, když uživatel chce převod měn nebo aktuální kurz – kurzy neodhaduj. "
        "Podporuje CZK a cca 30 hlavních světových měn (EUR, USD, GBP, JPY, PLN, ...)."
    ),
    input_model=ConvertCurrencyInput,
    func=convert_currency,
)
