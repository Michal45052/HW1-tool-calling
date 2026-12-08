"""Testy počasí – bez internetu: odpovědi Open-Meteo nahradíme připravenými daty."""

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, ToolError, weather

weather_tool = TOOLS_BY_NAME["weather"]

PLACES = [
    {"name": "Plzeň", "latitude": 49.7, "longitude": 13.4, "country_code": "CZ",
     "country": "Česko", "admin1": "Plzeňský kraj"},
    {"name": "Plzen", "latitude": 49.6, "longitude": 13.2, "country_code": "SK",
     "country": "Slovensko", "admin1": "Vymyšlený kraj"},
]
FORECAST = {
    "current": {"time": "2026-12-08T21:45", "temperature_2m": -0.3, "apparent_temperature": -4.4,
                "relative_humidity_2m": 85, "precipitation": 0.0, "weather_code": 3,
                "wind_speed_10m": 10.9},
    "daily": {"time": ["2026-12-08", "2026-12-09"], "weather_code": [73, 999],
              "temperature_2m_max": [0.0, 2.0], "temperature_2m_min": [-4.2, 0.0],
              "precipitation_sum": [3.7, 5.9], "precipitation_probability_max": [100, 90]},
}


@pytest.fixture
def fake_api(monkeypatch):
    requests = []

    def fake_get_json(url, params):
        requests.append((url, params))
        if url == weather.GEOCODING_URL:
            return {"results": PLACES} if params["name"] == "Plzeň" else {}
        return FORECAST

    monkeypatch.setattr(weather, "_get_json", fake_get_json)
    return requests


def test_weather_for_city(fake_api):
    result = weather_tool.run({"city": "Plzeň", "days": 2})
    assert result["location"]["name"] == "Plzeň"
    assert result["current"]["description"] == "zataženo"
    assert result["current"]["feels_like_c"] == -4.4
    assert result["forecast"][0]["description"] == "mírné sněžení"
    assert result["forecast"][0]["weekday"] == "úterý"
    assert result["forecast"][1]["description"] == "neznámé"  # neznámý WMO kód nespadne
    forecast_params = fake_api[-1][1]
    assert forecast_params["forecast_days"] == 2
    assert forecast_params["latitude"] == 49.7


def test_country_code_picks_right_place(fake_api):
    result = weather_tool.run({"city": "Plzeň", "country_code": "sk"})
    assert result["location"]["country"] == "Slovensko"


def test_unknown_city_is_tool_error(fake_api):
    with pytest.raises(ToolError, match="nenašel"):
        weather_tool.run({"city": "Xqzwv"})


def test_unknown_city_in_country_is_tool_error(fake_api):
    with pytest.raises(ToolError, match="země AT"):
        weather_tool.run({"city": "Plzeň", "country_code": "AT"})


def test_broken_response_is_tool_error(monkeypatch):
    monkeypatch.setattr(
        weather,
        "_get_json",
        lambda url, params: {"results": PLACES} if url == weather.GEOCODING_URL else {"oops": 1},
    )
    with pytest.raises(ToolError, match="neočekávaném formátu"):
        weather_tool.run({"city": "Plzeň"})


def test_network_failure_is_tool_error(monkeypatch):
    def offline(url, params):
        raise ToolError("Počasí se nepodařilo zjistit – služba Open-Meteo neodpovídá (offline).")

    monkeypatch.setattr(weather, "_get_json", offline)
    with pytest.raises(ToolError, match="neodpovídá"):
        weather_tool.run({"city": "Plzeň"})


@pytest.mark.parametrize(
    "bad_input",
    [{"city": "Praha", "days": 0}, {"city": "Praha", "days": 8}, {"city": "P"},
     {"city": "Praha", "country_code": "CZE"}, {}],
)
def test_invalid_arguments_rejected(bad_input):
    with pytest.raises(ValidationError):
        weather_tool.run(bad_input)
