"""Testy nástroje outfit_advice – pravidla i napojení na (falešné) Open-Meteo."""

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, weather
from tool_agent.tools.base import ToolError
from tool_agent.tools.outfit import recommend


def items(result):
    return " | ".join(c["item"] for c in result["clothes"])


def tips(result):
    return " | ".join(result["tips"])


# ------------------------------------------------------------------- pravidla

def test_heatwave_40_degrees():
    # příklad zadání: 20. 7. 2027 a venku 40 °C
    result = recommend(temp_max=40, temp_min=26, feels_max=42, uv_index=9)
    assert result["level"] == "horko"
    assert "kraťasy" in items(result)
    assert "tričko" in items(result)
    assert "kšiltovka" in items(result)
    assert "vody" in tips(result)
    assert "stínu" in tips(result)
    assert "opalovacím krémem" in tips(result)
    assert "Extrémní horko" in tips(result)


@pytest.mark.parametrize("temp", [14.9, 12, 8, 0, -10])
def test_no_shorts_below_15(temp):
    result = recommend(temp_max=temp, temp_min=temp - 5)
    assert "kraťasy" not in items(result)
    assert "kalhoty" in items(result)


def test_pleasant_day_with_cold_evening_adds_layer():
    result = recommend(temp_max=21, temp_min=9)
    assert result["level"] == "příjemně"
    assert "chladnější část dne" in items(result)
    assert "9 °C" in tips(result)


def test_rain_adds_umbrella_and_jacket():
    result = recommend(temp_max=18, temp_min=12, rain_probability=80, rain_mm=6)
    assert "deštník" in items(result)
    assert "nepromokavá" in items(result)


def test_rain_in_winter_upgrades_jacket_instead_of_second_one():
    result = recommend(temp_max=6, temp_min=1, rain_probability=90, rain_mm=4)
    jackets = [c["item"] for c in result["clothes"] if "bunda" in c["item"]]
    assert jackets == ["přechodná nebo zimní bunda (ideálně nepromokavá)"]


def test_snow_does_not_add_second_pair_of_boots():
    # skutečný případ z Prahy: sněžení, pocitově pod nulou
    result = recommend(temp_max=3.4, temp_min=1.3, feels_max=-1.6, rain_probability=100,
                       rain_mm=5.6, weather_code=71)
    boots = [c["item"] for c in result["clothes"] if "boty" in c["item"]]
    assert boots == ["nepromokavé zimní boty"]


def test_small_chance_of_rain_is_just_in_case():
    result = recommend(temp_max=18, temp_min=12, rain_probability=30)
    assert "pro jistotu" in items(result)


def test_snow_and_frost():
    result = recommend(temp_max=-6, temp_min=-12, feels_max=-11, weather_code=73)
    assert result["level"] == "mráz"
    assert "rukavice" in items(result) and "čepice" in items(result)
    assert "kluzké" in tips(result)
    assert "deštník" not in items(result)   # na sníh deštník nedoporučujeme


def test_strong_wind_and_storm():
    result = recommend(temp_max=16, temp_min=10, wind_kmh=70, weather_code=95)
    assert "Velmi silný vítr" in tips(result)
    assert "bouřky" in tips(result)


def test_feels_like_temperature_wins():
    # 24 °C, ale pocitově jen 16 (vítr) → už ne kraťasy
    result = recommend(temp_max=24, temp_min=16, feels_max=16)
    assert "kraťasy" not in items(result)


def test_items_are_not_duplicated():
    result = recommend(temp_max=33, temp_min=22, uv_index=9)
    names = [c["item"] for c in result["clothes"]]
    assert len(names) == len(set(names))


# --------------------------------------------------- nástroj s falešným API

PLACE = {"name": "Praha", "admin1": "Hlavní město Praha", "country": "Česko",
         "country_code": "CZ", "latitude": 50.08, "longitude": 14.42}
FORECAST = {
    "daily": {
        "time": ["2027-07-19", "2027-07-20"],
        "weather_code": [1, 0],
        "temperature_2m_max": [31.0, 40.0],
        "temperature_2m_min": [19.0, 25.0],
        "apparent_temperature_max": [32.0, 42.5],
        "precipitation_sum": [0.0, 0.0],
        "precipitation_probability_max": [5, 0],
        "wind_speed_10m_max": [12.0, 9.0],
        "uv_index_max": [7.5, 9.1],
    }
}


def _hourly_day(day, temps, uv):
    return {
        "time": [f"{day}T{h:02d}:00" for h in range(24)],
        "temperature_2m": temps,
        "apparent_temperature": temps,
        "precipitation_probability": [0] * 24,
        "precipitation": [0.0] * 24,
        "weather_code": [0] * 24,
        "wind_speed_10m": [8.0] * 24,
        "uv_index": uv,
    }


# horký den: v noci 18 °C, odpoledne 36 °C; UV jen přes den
_TEMPS = [18] * 6 + [20, 23, 26, 29, 32, 34, 35, 36, 36, 35, 33, 30, 27, 24, 22, 20, 19, 18]
_UV = [0] * 7 + [1, 3, 5, 7, 8, 9, 9, 8, 6, 4, 2, 1] + [0] * 5
_DAY1, _DAY2 = _hourly_day("2027-07-20", _TEMPS, _UV), _hourly_day("2027-07-21", [12] * 24, [0] * 24)
HOURLY = {"hourly": {key: _DAY1[key] + _DAY2[key] for key in _DAY1}}


@pytest.fixture
def fake_api(monkeypatch):
    requests = []

    def fake_get_json(url, params):
        requests.append(params)
        if url == weather.GEOCODING_URL:
            return {"results": [PLACE]} if params["name"] == "Praha" else {}
        return HOURLY if "hourly" in params else FORECAST

    monkeypatch.setattr(weather, "_get_json", fake_get_json)
    return requests


def test_tool_for_tomorrow(fake_api):
    result = TOOLS_BY_NAME["outfit_advice"].run({"city": "Praha", "day_offset": 1})
    assert result["date"] == "2027-07-20"
    assert result["weekday"] == "úterý"
    assert result["weather"]["temperature_max_c"] == 40.0
    assert result["level"] == "horko"
    assert "kraťasy" in items(result)
    assert fake_api[-1]["forecast_days"] == 2


def test_tool_unknown_city(fake_api):
    with pytest.raises(ToolError, match="nenašel"):
        TOOLS_BY_NAME["outfit_advice"].run({"city": "Neexistujícíměsto"})


def test_tool_broken_data(monkeypatch):
    monkeypatch.setattr(weather, "_get_json",
                        lambda url, params: {"results": [PLACE]} if "name" in params else {"daily": {}})
    with pytest.raises(ToolError, match="neočekávaném"):
        TOOLS_BY_NAME["outfit_advice"].run({"city": "Praha"})


@pytest.mark.parametrize("bad", [{"city": "Praha", "day_offset": 7}, {"city": "P"}, {}])
def test_tool_validation(bad):
    with pytest.raises(ValidationError):
        TOOLS_BY_NAME["outfit_advice"].run(bad)


def test_afternoon_in_heat(fake_api):
    result = TOOLS_BY_NAME["outfit_advice"].run({"city": "Praha", "hour": 13, "duration_hours": 3})
    assert result["time_window"] == "13:00–16:00"
    assert result["weather"]["temperature_max_c"] == 36
    assert result["level"] == "horko"
    assert "opalovacím krémem" in tips(result)
    assert "hourly" in fake_api[-1]


def test_evening_is_different_from_afternoon(fake_api):
    result = TOOLS_BY_NAME["outfit_advice"].run({"city": "Praha", "hour": 20, "duration_hours": 3})
    assert result["time_window"] == "20:00–23:00"
    assert result["weather"]["uv_index_max"] == 0
    assert "opalovací" not in tips(result)      # v noci se nemažeme
    assert result["level"] == "příjemně"        # ~20 °C už není na kraťasy
    assert not any(c["item"].startswith("kraťasy") for c in result["clothes"])


def test_window_over_midnight(fake_api):
    result = TOOLS_BY_NAME["outfit_advice"].run({"city": "Praha", "hour": 22, "duration_hours": 4})
    assert result["time_window"] == "22:00–2:00"
    assert result["weather"]["temperature_min_c"] == 12   # už data z dalšího dne


@pytest.mark.parametrize("bad", [{"city": "Praha", "hour": 24}, {"city": "Praha", "hour": 10, "duration_hours": 0}])
def test_hour_validation(bad):
    with pytest.raises(ValidationError):
        TOOLS_BY_NAME["outfit_advice"].run(bad)


@pytest.mark.parametrize("temp", [8, 2, -3, -12])
def test_winter_cap_is_never_a_baseball_cap(temp):
    # i při silném UV (např. na horách na sněhu)
    result = recommend(temp_max=temp, temp_min=temp - 5, uv_index=7)
    assert all(c["emoji"] != "🧢" for c in result["clothes"])
    assert "kšiltovka" not in items(result)


def test_winter_cap_has_beanie_icon():
    result = recommend(temp_max=-2, temp_min=-8)
    caps = [c for c in result["clothes"] if "čepice" in c["item"]]
    assert caps and all(c.get("icon") == "beanie" for c in caps)


def test_summer_cap_is_baseball_cap():
    result = recommend(temp_max=33, temp_min=20, uv_index=8)
    caps = [c for c in result["clothes"] if "kšiltovka" in c["item"]]
    assert len(caps) == 1 and caps[0]["emoji"] == "🧢"
