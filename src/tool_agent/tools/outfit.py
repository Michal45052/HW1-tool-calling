"""Nástroj `outfit_advice` – co si vzít na sebe podle předpovědi počasí.

Doporučení NEvymýšlí AI, ale jednoduchá pravidla níže (funkce `recommend`):
podle pocitové teploty zvolí oblečení, pak přidá věci podle deště, sněhu,
větru a UV indexu. Díky tomu je výsledek předvídatelný a dá se otestovat.

Data o počasí bere z Open-Meteo stejně jako nástroj `weather`.
"""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from . import weather as weather_tool
from .base import Tool, ToolError
from .dates import WEEKDAYS

_SNOW_CODES = {71, 73, 75, 77, 85, 86}
_STORM_CODES = {95, 96, 99}

# (od jaké pocitové teploty, název, oblečení) – první vyhovující řádek vyhrává
_LEVELS = [
    (30, "horko", [
        ("🩳", "kraťasy nebo lehká sukně"),
        ("👕", "lehké tričko nebo tílko (ideálně světlé barvy)"),
        ("🧢", "kšiltovka nebo klobouk"),
        ("🕶️", "sluneční brýle"),
        ("🩴", "sandály nebo vzdušné boty"),
    ]),
    (23, "teplo", [
        ("🩳", "kraťasy nebo lehké kalhoty"),
        ("👕", "tričko"),
        ("🕶️", "sluneční brýle"),
        ("👟", "tenisky"),
    ]),
    (17, "příjemně", [
        ("👖", "dlouhé lehké kalhoty (na kraťasy je spíš chladno)"),
        ("👕", "tričko"),
        ("🧥", "lehká mikina nebo košile přes"),
        ("👟", "tenisky"),
    ]),
    (10, "chladněji", [
        ("👖", "dlouhé kalhoty"),
        ("👚", "triko s dlouhým rukávem"),
        ("🧥", "mikina nebo lehká bunda"),
        ("👟", "uzavřené boty"),
    ]),
    (3, "zima", [
        ("👖", "dlouhé kalhoty"),
        ("🧶", "svetr nebo teplá mikina"),
        ("🧥", "přechodná nebo zimní bunda"),
        ("🥾", "uzavřené pevné boty"),
        ("🧣", "šála nebo nákrčník"),
    ]),
    (-5, "chladno", [
        ("👖", "teplé kalhoty"),
        ("🧶", "svetr"),
        ("🧥", "zimní bunda"),
        ("❄️", "zimní čepice"),
        ("🧤", "rukavice"),
        ("🧣", "šála"),
        ("🥾", "zimní boty"),
    ]),
    (-100, "mráz", [
        ("🩲", "termoprádlo pod oblečení"),
        ("👖", "teplé (zateplené) kalhoty"),
        ("🧶", "silný svetr nebo fleece"),
        ("🧥", "teplá zimní bunda"),
        ("❄️", "zimní čepice přes uši"),
        ("🧤", "teplé rukavice"),
        ("🧣", "šála"),
        ("🥾", "zateplené zimní boty"),
    ]),
]


def recommend(
    temp_max: float,
    temp_min: float,
    feels_max: float | None = None,
    rain_probability: float = 0,
    rain_mm: float = 0,
    wind_kmh: float = 0,
    uv_index: float = 0,
    weather_code: int | None = None,
) -> dict:
    """Pravidla: z počasí na jeden den udělá doporučení oblečení a tipy."""
    feels = feels_max if feels_max is not None else temp_max
    level, clothes = next((name, items) for limit, name, items in _LEVELS if feels >= limit)
    # Emoji pro zimní pletenou čepici neexistuje (🧢 je kšiltovka) – web ji kreslí
    # jako vlastní obrázek podle "icon": "beanie".
    clothes = [
        {"emoji": emoji, "item": item, **({"icon": "beanie"} if "zimní čepice" in item else {})}
        for emoji, item in clothes
    ]
    tips: list[str] = []

    def add(emoji: str, item: str) -> None:
        if all(c["item"] != item for c in clothes):
            clothes.append({"emoji": emoji, "item": item})

    def find(word: str) -> dict | None:
        return next((c for c in clothes if word in c["item"]), None)

    # horko
    if feels >= 35:
        tips.append("🥵 Extrémní horko – omez fyzickou námahu a nejteplejší část dne (11–16 h) "
                    "tráv ve stínu nebo uvnitř.")
    if feels >= 27:
        tips.append("💧 Pij dostatečně vody – aspoň 2–3 litry za den, vezmi si s sebou láhev.")
        tips.append("🌳 Drž se co nejvíc ve stínu.")
    # sluníčko
    if uv_index >= 6:
        tips.append("🧴 Silné slunce – namaž se opalovacím krémem (SPF 30+).")
        if feels >= 17 and not find("kšiltovka"):  # v zimě kšiltovku ne – tam stačí brýle
            add("🧢", "kšiltovka nebo klobouk (proti slunci)")
        add("🕶️", "sluneční brýle")
    elif uv_index >= 3 and feels >= 17:
        tips.append("🧴 Při delším pobytu venku se hodí opalovací krém.")

    # chladné ráno / večer
    if temp_max - temp_min >= 8 and temp_min < 15 and feels >= 17:
        add("🧥", "mikina nebo lehká bunda na chladnější část dne")
        tips.append(f"🌙 Ochladí se až na {round(temp_min)} °C – vezmi si vrstvu navíc.")

    # déšť a sníh
    snowing = weather_code in _SNOW_CODES
    if snowing:
        boots = find("boty")
        if boots:
            boots["item"] = "nepromokavé zimní boty"  # upravit, ne přidat druhé boty
        else:
            add("🥾", "nepromokavé zimní boty")
        tips.append("❄️ Bude sněžit – pozor na kluzké chodníky.")
    elif rain_probability >= 50 or rain_mm >= 1:
        add("☂️", "deštník")
        jacket = find("bunda")
        if jacket:
            jacket["item"] += " (ideálně nepromokavá)"
        else:
            add("🧥", "nepromokavá bunda")
        tips.append(f"🌧️ Pravděpodobně bude pršet ({round(rain_probability)} %) – deštník je povinnost.")
    elif rain_probability >= 25:
        add("☂️", "skládací deštník pro jistotu")
        tips.append(f"🌦️ Může sprchnout ({round(rain_probability)} %).")

    # vítr a bouřky
    if wind_kmh >= 60:
        tips.append(f"🌪️ Velmi silný vítr (až {round(wind_kmh)} km/h) – pozor na padající větve, "
                    "deštník nepomůže.")
    elif wind_kmh >= 35:
        if not find("bunda"):
            add("🧥", "větrovka")
        tips.append(f"💨 Bude foukat (až {round(wind_kmh)} km/h) – vítr ochlazuje, obleč se o vrstvu tepleji.")
    if weather_code in _STORM_CODES:
        tips.append("⛈️ Hrozí bouřky – při bouřce se schovej do budovy, ne pod strom.")

    if feels < -5:
        tips.append("🥶 Mráz – chraň hlavně uši, prsty a obličej a nebuď venku zbytečně dlouho.")
    if not tips:
        tips.append("😊 Příjemné počasí bez zvláštních rizik – užij si den venku.")

    return {"level": level, "clothes": clothes, "tips": tips}


class OutfitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str = Field(min_length=2, max_length=100, description="Město, např. 'Praha'.")
    country_code: str | None = Field(
        default=None, pattern=r"^[A-Za-z]{2}$", description="Volitelný kód země ISO (CZ, SK...)."
    )
    day_offset: int = Field(
        default=0, ge=0, le=6, description="Pro který den: 0 = dnes, 1 = zítra, ... 6 = za 6 dní."
    )
    hour: int | None = Field(
        default=None, ge=0, le=23,
        description="Volitelně hodina odchodu ven (0–23). Bez ní se počítá s celým dnem.",
    )
    duration_hours: int = Field(
        default=3, ge=1, le=12, description="Kolik hodin bude venku (1–12), používá se s 'hour'."
    )


def _daily_values(place: dict, day_offset: int) -> tuple[str, int, dict]:
    """Celý den: denní maxima/minima."""
    data = weather_tool._get_json(
        weather_tool.FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,"
            "precipitation_sum,precipitation_probability_max,wind_speed_10m_max,uv_index_max",
            "timezone": "auto",
            "forecast_days": day_offset + 1,
        },
    )
    daily = data["daily"]
    i = day_offset
    return daily["time"][i], daily["weather_code"][i], {
        "temp_max": daily["temperature_2m_max"][i],
        "temp_min": daily["temperature_2m_min"][i],
        "feels_max": daily["apparent_temperature_max"][i],
        "rain_probability": daily["precipitation_probability_max"][i] or 0,
        "rain_mm": daily["precipitation_sum"][i] or 0,
        "wind_kmh": daily["wind_speed_10m_max"][i] or 0,
        "uv_index": daily["uv_index_max"][i] or 0,
    }


def _hourly_values(place: dict, day_offset: int, hour: int, duration: int) -> tuple[str, int, dict]:
    """Jen úsek, kdy je člověk venku: hodinová předpověď od `hour` na `duration` hodin."""
    data = weather_tool._get_json(
        weather_tool.FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,"
            "weather_code,wind_speed_10m,uv_index",
            "timezone": "auto",
            "forecast_days": day_offset + 2,  # +1 den rezerva, kdyby pobyt přesáhl půlnoc
        },
    )
    hourly = data["hourly"]
    start = day_offset * 24 + hour
    window = range(start, min(start + duration, len(hourly["time"])))
    if not window:
        raise ValueError("mimo rozsah předpovědi")

    def column(name: str) -> list[float]:
        return [hourly[name][i] for i in window if hourly[name][i] is not None]

    temps, feels = column("temperature_2m"), column("apparent_temperature")
    if not temps:
        raise ValueError("chybí teplota")
    return hourly["time"][start][:10], max(column("weather_code") or [0]), {
        "temp_max": max(temps),
        "temp_min": min(temps),
        "feels_max": sum(feels) / len(feels) if feels else None,  # průměrná pocitová teplota
        "rain_probability": max(column("precipitation_probability") or [0]),
        "rain_mm": sum(column("precipitation")),
        "wind_kmh": max(column("wind_speed_10m") or [0]),
        "uv_index": max(column("uv_index") or [0]),
    }


def outfit_advice(args: OutfitInput) -> dict:
    place = weather_tool._find_place(args.city, args.country_code)
    try:
        if args.hour is None:
            day, code, values = _daily_values(place, args.day_offset)
        else:
            day, code, values = _hourly_values(place, args.day_offset, args.hour, args.duration_hours)
        if values["temp_max"] is None or values["temp_min"] is None:
            raise ValueError("chybí teplota")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ToolError("Služba počasí vrátila data v neočekávaném formátu.") from exc

    if args.hour is None:
        time_window = "celý den"
    else:
        time_window = f"{args.hour}:00–{(args.hour + args.duration_hours) % 24}:00"

    year, month, day_of_month = (int(part) for part in day.split("-"))
    return {
        "location": {"name": place["name"], "region": place.get("admin1"), "country": place.get("country")},
        "date": day,
        "weekday": WEEKDAYS[date(year, month, day_of_month).weekday()],
        "time_window": time_window,
        "weather": {
            "description": weather_tool.WMO_CODES.get(code, "neznámé"),
            "temperature_min_c": round(values["temp_min"], 1),
            "temperature_max_c": round(values["temp_max"], 1),
            "feels_like_c": None if values["feels_max"] is None else round(values["feels_max"], 1),
            "precipitation_probability_pct": values["rain_probability"],
            "precipitation_mm": round(values["rain_mm"], 1),
            "wind_max_kmh": values["wind_kmh"],
            "uv_index_max": values["uv_index"],
        },
        **recommend(**values, weather_code=code),
        "source": "Open-Meteo.com + pravidla v tools/outfit.py",
    }


TOOL = Tool(
    name="outfit_advice",
    description=(
        "Doporučí, co si vzít na sebe venku v daném městě a dni (dnes až za 6 dní): podle "
        "předpovědi (pocitová teplota, déšť, sníh, vítr, UV) vrátí seznam oblečení a tipy "
        "(pití, stín, opalovací krém, deštník). Použij, když se uživatel ptá, co si obléct "
        "nebo vzít s sebou. Když řekne, v kolik a na jak dlouho jde ven, vyplň 'hour' a "
        "'duration_hours' – doporučení pak platí jen pro ten čas. Pro dny typu 'v sobotu' "
        "nejdřív zjisti dnešní datum."
    ),
    input_model=OutfitInput,
    func=outfit_advice,
)
