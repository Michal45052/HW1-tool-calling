"""Testy datumových nástrojů – bez API."""

import random
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, ToolError

info = TOOLS_BY_NAME["date_info"]
difference = TOOLS_BY_NAME["date_difference"]
add = TOOLS_BY_NAME["add_days"]
same = TOOLS_BY_NAME["same_weekday_years"]
now = TOOLS_BY_NAME["get_current_datetime"]

WEEKDAYS = ["pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle"]


@pytest.mark.parametrize(
    ("day", "weekday"),
    [
        ("2026-12-08", "úterý"),
        ("2000-01-01", "sobota"),
        ("1918-10-28", "pondělí"),  # vznik Československa
        ("1582-10-15", "pátek"),  # první den gregoriánského kalendáře
        ("1582-10-04", "čtvrtek"),  # poslední den juliánského kalendáře
    ],
)
def test_known_weekdays(day, weekday):
    assert info.run({"date": day})["weekday"] == weekday


def test_gregorian_matches_python_for_random_dates():
    """Náš výpočet musí souhlasit s Pythonem (ten počítá gregoriánsky i zpětně)."""
    rng = random.Random(42)
    for _ in range(300):
        d = date(1, 1, 1) + timedelta(days=rng.randrange(0, 3_652_000))
        result = info.run({"date": d.isoformat(), "calendar": "gregorian"})
        assert result["weekday"] == WEEKDAYS[d.weekday()], d


def test_old_date_uses_julian_calendar_by_default():
    result = info.run({"date": "454-08-16"})
    assert result["calendar"] == "juliánský"
    assert result["date"] == "0454-08-16"
    assert result["weekday"] in WEEKDAYS


def test_julian_and_gregorian_can_differ():
    julian = info.run({"date": "454-08-16", "calendar": "julian"})["weekday"]
    gregorian = info.run({"date": "454-08-16", "calendar": "gregorian"})["weekday"]
    assert julian != gregorian


def test_calendar_switch_skips_ten_days():
    result = add.run({"date": "1582-10-04", "days": 1})
    assert result["result"]["date"] == "1582-10-15"
    assert result["result"]["weekday"] == "pátek"


def test_day_after_switch_has_correct_day_of_year():
    # 1582 měl jen 355 dní: 15. 10. je 278. den roku (4. 10. byl 277.)
    assert info.run({"date": "1582-10-15"})["day_of_year"] == 278


@pytest.mark.parametrize(
    ("day", "message"),
    [
        ("2027-02-30", "neexistuje"),
        ("2027-02-29", "neexistuje"),  # 2027 není přestupný
        ("1582-10-10", "přechodu"),  # den zmizelý při změně kalendáře
        ("2026-13-01", "Měsíc"),
        ("0-01-01", "Rok"),
    ],
)
def test_invalid_dates_are_tool_errors(day, message):
    with pytest.raises(ToolError, match=message):
        info.run({"date": day})


def test_leap_years():
    assert info.run({"date": "2024-02-29"})["is_leap_year"] is True
    assert info.run({"date": "1900-03-01"})["is_leap_year"] is False  # gregoriánsky ne
    assert info.run({"date": "1500-02-29"})["is_leap_year"] is True  # juliánsky ano


@pytest.mark.parametrize(
    "bad_input",
    [{"date": "16. 8. 454"}, {"date": "2026-12-08", "calendar": "mayský"}, {}],
)
def test_invalid_arguments_rejected(bad_input):
    with pytest.raises(ValidationError):
        info.run(bad_input)


def test_date_difference():
    result = difference.run({"start_date": "2026-12-08", "end_date": "2026-12-24"})
    assert result["days"] == 16
    assert result["weeks_and_days"] == "2 týdny a 2 dny"
    long = difference.run({"start_date": "2026-01-01", "end_date": "2026-02-06"})
    assert long["weeks_and_days"] == "5 týdnů a 1 den"


def test_add_negative_days():
    assert add.run({"date": "2026-01-01", "days": -1})["result"]["date"] == "2025-12-31"


def test_same_weekday_years():
    result = same.run({"date": "2026-12-08", "from_year": 2000, "to_year": 2030})
    expected = [
        y for y in range(2000, 2031) if y != 2026 and date(y, 12, 8).weekday() == 1  # úterý
    ]
    assert result["years"] == expected
    assert result["match_count"] == len(expected)


def test_same_weekday_years_skips_non_leap_for_feb_29():
    result = same.run({"date": "2024-02-29", "from_year": 2001, "to_year": 2100})
    assert all(y % 4 == 0 for y in result["years"])


def test_same_weekday_years_is_truncated():
    result = same.run({"date": "2026-12-08"})  # celý rozsah 1–9999
    assert result["match_count"] > 100
    assert len(result["years"]) == 100
    assert result["truncated"] is True


def test_current_datetime_and_bad_timezone():
    assert now.run({})["weekday"] in WEEKDAYS
    with pytest.raises(ToolError, match="časové pásmo"):
        now.run({"timezone": "Mars/Olympus"})
