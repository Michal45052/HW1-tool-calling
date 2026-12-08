"""Testy jmenin – bez internetu (data jsou uložená v projektu)."""

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, ToolError
from tool_agent.tools.name_days import load_calendar

name_days = TOOLS_BY_NAME["name_days"]


def test_calendar_has_every_day_including_feb_29():
    calendar = load_calendar()
    assert len(calendar) == 366
    assert calendar["02-29"]["names"] == ["Horymír"]


def test_who_has_name_day():
    assert name_days.run({"date": "09-29"})["names"] == ["Michal"]


def test_full_date_with_year_is_accepted():
    assert name_days.run({"date": "2026-12-08"})["names"] == ["Květoslava"]


def test_holidays_are_separated_from_names():
    christmas_eve = name_days.run({"date": "12-24"})
    assert set(christmas_eve["names"]) == {"Adam", "Eva"}
    assert christmas_eve["holidays"] == ["Štědrý den"]

    new_year = name_days.run({"date": "01-01"})
    assert new_year["names"] == []
    assert "Nový rok" in new_year["holidays"]


def test_silvestr_is_a_name_not_a_holiday():
    assert name_days.run({"date": "12-31"})["names"] == ["Silvestr"]


@pytest.mark.parametrize("name", ["Michal", "michal", "MICHAL", "  Michal "])
def test_when_is_name_day(name):
    result = name_days.run({"name": name})
    assert result["found"] is True
    assert result["dates"] == ["29. 9."]


def test_name_without_diacritics():
    result = name_days.run({"name": "Stepan"})
    assert result["name"] == "Štěpán"
    assert result["dates"] == ["26. 12."]


def test_unknown_name_suggests_similar():
    result = name_days.run({"name": "Michall"})
    assert result["found"] is False
    assert any(s["name"] == "Michal" for s in result["similar_names"])


def test_name_not_in_calendar():
    result = name_days.run({"name": "Xzyqw"})
    assert result["found"] is False
    assert result["similar_names"] == []


@pytest.mark.parametrize("day", ["02-30", "13-01", "04-31"])
def test_nonexistent_date_is_tool_error(day):
    with pytest.raises(ToolError, match="neexistuje"):
        name_days.run({"date": day})


@pytest.mark.parametrize(
    "bad_input",
    [
        {},  # ani datum, ani jméno
        {"date": "12-24", "name": "Eva"},  # obojí najednou
        {"date": "24.12."},  # špatný formát
        {"name": "X"},  # příliš krátké
    ],
)
def test_invalid_arguments_rejected(bad_input):
    with pytest.raises(ValidationError):
        name_days.run(bad_input)
