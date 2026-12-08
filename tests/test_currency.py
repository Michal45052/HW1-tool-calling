"""Testy převodu měn – bez internetu: stahování kurzů nahradíme pevnými daty."""

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, ToolError, currency

convert = TOOLS_BY_NAME["convert_currency"]

FAKE_RATES = {"CZK": 1.0, "EUR": 25.0, "USD": 20.0, "JPY": 0.15}


@pytest.fixture(autouse=True)
def fake_cnb(monkeypatch):
    """Místo skutečného API vrátí pevné kurzy a vyprázdní cache."""
    monkeypatch.setattr(currency, "_fetch_rates", lambda: (dict(FAKE_RATES), "2026-12-08"))
    monkeypatch.setitem(currency._cache, "rates", None)


def run(amount, from_currency, to_currency):
    return convert.run(
        {"amount": amount, "from_currency": from_currency, "to_currency": to_currency}
    )


def test_eur_to_czk():
    result = run(100, "EUR", "CZK")
    assert result["result"] == 2500
    assert result["rates_valid_for"] == "2026-12-08"


def test_czk_to_eur():
    assert run(2500, "CZK", "EUR")["result"] == 100


def test_cross_rate_via_czk():
    # 100 EUR = 2500 Kč = 125 USD
    assert run(100, "EUR", "USD")["result"] == 125


def test_lowercase_codes_are_accepted():
    assert run(1, "eur", "czk")["from_currency"] == "EUR"


def test_unknown_currency_is_tool_error():
    with pytest.raises(ToolError, match="ABC"):
        run(100, "ABC", "CZK")


@pytest.mark.parametrize(
    "bad_input",
    [
        {"amount": -5, "from_currency": "EUR", "to_currency": "CZK"},  # záporná částka
        {"amount": 0, "from_currency": "EUR", "to_currency": "CZK"},  # nulová částka
        {"amount": 10, "from_currency": "EURO", "to_currency": "CZK"},  # kód není 3 písmena
        {"amount": 10, "from_currency": "EUR"},  # chybí cílová měna
        {"amount": "hodně", "from_currency": "EUR", "to_currency": "CZK"},  # není číslo
    ],
)
def test_invalid_arguments_rejected(bad_input):
    with pytest.raises(ValidationError):
        convert.run(bad_input)


def test_network_failure_is_tool_error(monkeypatch):
    def offline():
        raise ToolError("Kurzy ČNB se nepodařilo stáhnout (offline).")

    monkeypatch.setattr(currency, "_fetch_rates", offline)
    with pytest.raises(ToolError, match="nepodařilo"):
        run(100, "EUR", "CZK")


def test_rates_are_cached(monkeypatch):
    calls = []

    def counting_fetch():
        calls.append(1)
        return dict(FAKE_RATES), "2026-12-08"

    monkeypatch.setattr(currency, "_fetch_rates", counting_fetch)
    run(1, "EUR", "CZK")
    run(2, "USD", "CZK")
    assert len(calls) == 1  # druhý převod už stahovat nemusel
