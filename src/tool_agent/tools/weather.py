"""Nástroj `weather` – aktuální počasí a předpověď z Open-Meteo (zdarma, bez API klíče).

1. Geokódování: název města → souřadnice
   https://geocoding-api.open-meteo.com/v1/search
2. Předpověď pro souřadnice
   https://api.open-meteo.com/v1/forecast

Počasí API vrací jako číselné WMO kódy – překládáme je do češtiny.
"""

import json
import urllib.error
from datetime import date
import urllib.parse
import urllib.request

from pydantic import BaseModel, ConfigDict, Field

from .base import Tool, ToolError
from .dates import WEEKDAYS

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_TIMEOUT_SECONDS = 10

WMO_CODES = {
    0: "jasno",
    1: "převážně jasno",
    2: "polojasno",
    3: "zataženo",
    45: "mlha",
    48: "mrznoucí mlha",
    51: "slabé mrholení",
    53: "mírné mrholení",
    55: "silné mrholení",
    56: "slabé mrznoucí mrholení",
    57: "silné mrznoucí mrholení",
    61: "slabý déšť",
    63: "mírný déšť",
    65: "silný déšť",
    66: "slabý mrznoucí déšť",
    67: "silný mrznoucí déšť",
    71: "slabé sněžení",
    73: "mírné sněžení",
    75: "silné sněžení",
    77: "sněhová zrna",
    80: "slabé přeháňky",
    81: "mírné přeháňky",
    82: "prudké přeháňky",
    85: "slabé sněhové přeháňky",
    86: "silné sněhové přeháňky",
    95: "bouřka",
    96: "bouřka se slabým krupobitím",
    99: "bouřka se silným krupobitím",
}


class WeatherInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str = Field(
        min_length=2, max_length=100, description="Název města, např. 'Praha', 'Brno', 'Vídeň'."
    )
    country_code: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z]{2}$",
        description="Volitelný kód země ISO 3166 (CZ, SK, AT, US...) pro rozlišení stejných názvů.",
    )
    days: int = Field(default=3, ge=1, le=7, description="Na kolik dní předpověď (1–7, dnešek = 1).")


def _get_json(url: str, params: dict) -> dict:
    full_url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(full_url, headers={"User-Agent": "tool-agent-homework/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ToolError(f"Počasí se nepodařilo zjistit – služba Open-Meteo neodpovídá ({exc}).") from exc


def _find_place(city: str, country_code: str | None) -> dict:
    params = {"name": city, "count": 10, "language": "cs", "format": "json"}
    results = _get_json(GEOCODING_URL, params).get("results") or []
    if country_code:
        results = [r for r in results if r.get("country_code", "").upper() == country_code.upper()]
    if not results:
        where = f" (země {country_code.upper()})" if country_code else ""
        raise ToolError(f"Místo '{city}'{where} jsem nenašel. Zkontroluj název města.")
    return results[0]  # výsledky jsou seřazené podle významnosti (počtu obyvatel)


def weather(args: WeatherInput) -> dict:
    place = _find_place(args.city, args.country_code)
    data = _get_json(
        FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
            "precipitation,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_sum,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": args.days,
        },
    )

    try:
        current, daily = data["current"], data["daily"]
        forecast = []
        for i, day in enumerate(daily["time"]):
            year, month, day_of_month = (int(part) for part in day.split("-"))
            forecast.append(
                {
                    "date": day,
                    "weekday": WEEKDAYS[date(year, month, day_of_month).weekday()],
                    "description": WMO_CODES.get(daily["weather_code"][i], "neznámé"),
                    "temperature_min_c": daily["temperature_2m_min"][i],
                    "temperature_max_c": daily["temperature_2m_max"][i],
                    "precipitation_mm": daily["precipitation_sum"][i],
                    "precipitation_probability_pct": daily["precipitation_probability_max"][i],
                }
            )
        return {
            "location": {
                "name": place["name"],
                "region": place.get("admin1"),
                "country": place.get("country"),
            },
            "current": {
                "time": current["time"],
                "description": WMO_CODES.get(current["weather_code"], "neznámé"),
                "temperature_c": current["temperature_2m"],
                "feels_like_c": current["apparent_temperature"],
                "humidity_pct": current["relative_humidity_2m"],
                "precipitation_mm": current["precipitation"],
                "wind_kmh": current["wind_speed_10m"],
            },
            "forecast": forecast,
            "source": "Open-Meteo.com",
        }
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ToolError("Služba počasí vrátila data v neočekávaném formátu.") from exc


TOOL = Tool(
    name="weather",
    description=(
        "Aktuální počasí a předpověď na 1–7 dní pro zadané město (teplota, pocitová teplota, "
        "vítr, srážky a jejich pravděpodobnost, popis česky). Použij vždy, když se uživatel "
        "ptá na počasí – počasí nikdy neodhaduj. Pro dotazy typu 'v sobotu' nejdřív zjisti "
        "dnešní datum nástrojem get_current_datetime."
    ),
    input_model=WeatherInput,
    func=weather,
)
