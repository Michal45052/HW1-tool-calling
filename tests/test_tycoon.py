"""Testy katalogu podniků – bez API."""

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME
from tool_agent.tools.tycoon import load_catalog

catalog = TOOLS_BY_NAME["tycoon_catalog"]


def names(result):
    return [b["name"] for b in result["businesses"]]


def test_catalog_file_is_valid():
    businesses = load_catalog()
    assert len(businesses) == 12
    assert len({b.id for b in businesses}) == 12  # unikátní id


def test_without_filters_returns_all_sorted_by_price():
    result = catalog.run({})
    assert result["count"] == 12
    prices = [b["price"] for b in result["businesses"]]
    assert prices == sorted(prices)


def test_search_ignores_case_and_diacritics():
    assert names(catalog.run({"query": "KAVARNA"})) == ["Kavárna"]


def test_profit_is_computed():
    pizzeria = catalog.run({"query": "pizzerie"})["businesses"][0]
    assert pizzeria["monthly_profit"] == 260_000 - 175_000


def test_budget_and_level_filters():
    result = catalog.run({"max_price": 2_000_000, "player_level": 3})
    assert names(result) == ["Stánek s limonádou", "Food truck", "Kavárna"]


def test_category_filter():
    assert set(names(catalog.run({"category": "zábava"}))) == {"Bowling", "Kino", "Zábavní park"}


def test_most_profitable_first():
    result = catalog.run({"sort_by": "monthly_profit", "descending": True, "limit": 1})
    assert names(result) == ["Zábavní park"]


def test_no_match_is_empty_result_not_error():
    result = catalog.run({"query": "vesmírná stanice"})
    assert result["count"] == 0
    assert "note" in result


@pytest.mark.parametrize(
    "bad_input",
    [
        {"category": "letectví"},  # neexistující kategorie
        {"max_price": -1},
        {"sort_by": "reputace"},
        {"limit": 0},
        {"unknown": True},
    ],
)
def test_invalid_arguments_rejected(bad_input):
    with pytest.raises(ValidationError):
        catalog.run(bad_input)
