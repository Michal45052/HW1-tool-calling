"""Nástroje pro práci s datem a časem.

Výpočty jdou přes juliánské číslo dne (JDN) – pořadové číslo dne od roku 4713 př. n. l.
Díky tomu umíme počítat s juliánským i gregoriánským kalendářem a s roky 1–9999.

Kalendáře:
- "julian"    – juliánský kalendář (v Evropě do roku 1582),
- "gregorian" – gregoriánský kalendář, i zpětně pro data před jeho zavedením,
- "auto"      – juliánský do 4. 10. 1582, gregoriánský od 15. 10. 1582
                (dny 5.–14. 10. 1582 neexistují); odpovídá historickým pramenům.
"""

from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .base import Tool, ToolError

Calendar = Literal["auto", "gregorian", "julian"]

WEEKDAYS = ["pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle"]
GREGORIAN_START_JDN = 2299161  # 15. 10. 1582 (gregoriánský) – první den nového kalendáře
MIN_YEAR, MAX_YEAR = 1, 9999
_MAX_LISTED_YEARS = 100

_DATE_DESCRIPTION = (
    "Datum ve formátu RRRR-MM-DD, např. 2026-12-24 nebo 454-08-16 (roky 1–9999 n. l.)."
)
_CALENDAR_DESCRIPTION = (
    "Kalendář: 'auto' (výchozí) = juliánský do 4. 10. 1582 a gregoriánský od 15. 10. 1582, "
    "jak to uvádějí historické prameny; 'gregorian' = gregoriánský i zpětně; 'julian' = juliánský."
)


# --------------------------------------------------------------- kalendářní matematika


def _is_leap(year: int, calendar: str) -> bool:
    if calendar == "julian":
        return year % 4 == 0
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _days_in_month(year: int, month: int, calendar: str) -> int:
    if month == 2:
        return 29 if _is_leap(year, calendar) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def _to_jdn(year: int, month: int, day: int, calendar: str) -> int:
    """Datum → juliánské číslo dne (standardní algoritmus, celočíselná aritmetika)."""
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    jdn = day + (153 * m + 2) // 5 + 365 * y + y // 4
    if calendar == "julian":
        return jdn - 32083
    return jdn - y // 100 + y // 400 - 32045


def _from_jdn(jdn: int, calendar: str) -> tuple[int, int, int]:
    """Juliánské číslo dne → (rok, měsíc, den)."""
    if calendar == "julian":
        b, c = 0, jdn + 32082
    else:
        a = jdn + 32044
        b = (4 * a + 3) // 146097
        c = a - 146097 * b // 4
    d = (4 * c + 3) // 1461
    e = c - 1461 * d // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + m // 10
    return year, month, day


def _resolve_calendar(year: int, month: int, day: int, calendar: str) -> str:
    """Pro 'auto' určí, který kalendář pro dané datum platí."""
    if calendar != "auto":
        return calendar
    if (year, month, day) >= (1582, 10, 15):
        return "gregorian"
    if (year, month, day) <= (1582, 10, 4):
        return "julian"
    raise ToolError(
        f"Datum {day}. {month}. {year} neexistuje: při přechodu na gregoriánský kalendář "
        "následoval po 4. 10. 1582 rovnou 15. 10. 1582. Případně použij calendar='gregorian'."
    )


def _calendar_for_jdn(jdn: int, calendar: str) -> str:
    if calendar != "auto":
        return calendar
    return "gregorian" if jdn >= GREGORIAN_START_JDN else "julian"


def _parse(date_text: str, calendar: str) -> tuple[int, str]:
    """Zvaliduje datum a vrátí (JDN, použitý kalendář)."""
    try:
        year, month, day = (int(part) for part in date_text.split("-"))
    except ValueError as exc:
        raise ToolError(f"'{date_text}' není datum ve formátu RRRR-MM-DD.") from exc
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ToolError(f"Rok musí být mezi {MIN_YEAR} a {MAX_YEAR}.")
    if not 1 <= month <= 12:
        raise ToolError(f"Měsíc {month} neexistuje.")
    used = _resolve_calendar(year, month, day, calendar)
    if not 1 <= day <= _days_in_month(year, month, used):
        raise ToolError(
            f"Datum {day}. {month}. {year} neexistuje "
            f"(měsíc má {_days_in_month(year, month, used)} dní, {_calendar_name(used)} kalendář)."
        )
    return _to_jdn(year, month, day, used), used


def _format(jdn: int, calendar: str) -> dict:
    used = _calendar_for_jdn(jdn, calendar)
    year, month, day = _from_jdn(jdn, used)
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ToolError(f"Výsledné datum je mimo podporovaný rozsah let {MIN_YEAR}–{MAX_YEAR}.")
    return {
        "date": f"{year:04d}-{month:02d}-{day:02d}",
        "weekday": WEEKDAYS[jdn % 7],  # JDN 0 připadá na pondělí
        "calendar": _calendar_name(used),
    }


def _calendar_name(calendar: str) -> str:
    return "juliánský" if calendar == "julian" else "gregoriánský"


def _today_jdn() -> int:
    today = datetime.now(ZoneInfo("Europe/Prague")).date()
    return _to_jdn(today.year, today.month, today.day, "gregorian")


# ------------------------------------------------------------------------ vstupy


class _DateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str = Field(pattern=r"^\d{1,4}-\d{1,2}-\d{1,2}$", description=_DATE_DESCRIPTION)
    calendar: Calendar = Field(default="auto", description=_CALENDAR_DESCRIPTION)


class CurrentDatetimeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(
        default="Europe/Prague",
        description="Časové pásmo podle IANA, např. Europe/Prague, America/New_York, Asia/Tokyo.",
    )


class DateInfoInput(_DateInput):
    pass


class DateDifferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: str = Field(pattern=r"^\d{1,4}-\d{1,2}-\d{1,2}$", description=_DATE_DESCRIPTION)
    end_date: str = Field(pattern=r"^\d{1,4}-\d{1,2}-\d{1,2}$", description=_DATE_DESCRIPTION)
    calendar: Calendar = Field(default="auto", description=_CALENDAR_DESCRIPTION)


class AddDaysInput(_DateInput):
    days: int = Field(
        ge=-3_660_000, le=3_660_000, description="Počet dní k přičtení (záporné číslo = odečtení)."
    )


class SameWeekdayYearsInput(_DateInput):
    from_year: int = Field(default=MIN_YEAR, description="Hledat od roku (včetně).")
    to_year: int = Field(default=MAX_YEAR, description="Hledat do roku (včetně).")

    @field_validator("from_year", "to_year")
    @classmethod
    def _year_range(cls, value: int) -> int:
        if not MIN_YEAR <= value <= MAX_YEAR:
            raise ValueError(f"rok musí být mezi {MIN_YEAR} a {MAX_YEAR}")
        return value


# ---------------------------------------------------------------------- nástroje


def get_current_datetime(args: CurrentDatetimeInput) -> dict:
    try:
        zone = ZoneInfo(args.timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ToolError(
            f"Neznámé časové pásmo '{args.timezone}'. Použij IANA název, např. Europe/Prague."
        ) from exc
    now = datetime.now(zone)
    return {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "weekday": WEEKDAYS[now.weekday()],
        "timezone": args.timezone,
        "utc_offset": now.strftime("%z"),
    }


def date_info(args: DateInfoInput) -> dict:
    jdn, used = _parse(args.date, args.calendar)
    year = _from_jdn(jdn, used)[0]
    first_day_of_year, _ = _parse(f"{year}-1-1", args.calendar)  # v roce 1582 platí oba kalendáře
    return {
        **_format(jdn, args.calendar),
        "day_of_year": jdn - first_day_of_year + 1,
        "is_leap_year": _is_leap(year, used),
        "days_from_today": jdn - _today_jdn(),  # záporné = v minulosti
    }


def date_difference(args: DateDifferenceInput) -> dict:
    start, _ = _parse(args.start_date, args.calendar)
    end, _ = _parse(args.end_date, args.calendar)
    days = end - start
    return {
        "start": _format(start, args.calendar),
        "end": _format(end, args.calendar),
        "days": days,
        "weeks_and_days": (
            f"{_plural(abs(days) // 7, 'týden', 'týdny', 'týdnů')} "
            f"a {_plural(abs(days) % 7, 'den', 'dny', 'dní')}"
        ),
    }


def _plural(count: int, one: str, few: str, many: str) -> str:
    """Česká čísla: 1 den, 2–4 dny, 0 a 5+ dní."""
    if count == 1:
        return f"{count} {one}"
    if 2 <= count <= 4:
        return f"{count} {few}"
    return f"{count} {many}"


def add_days(args: AddDaysInput) -> dict:
    jdn, _ = _parse(args.date, args.calendar)
    return {
        "start": _format(jdn, args.calendar),
        "days_added": args.days,
        "result": _format(jdn + args.days, args.calendar),
    }


def same_weekday_years(args: SameWeekdayYearsInput) -> dict:
    if args.from_year > args.to_year:
        raise ToolError("from_year musí být menší nebo rovno to_year.")

    jdn, _ = _parse(args.date, args.calendar)
    reference = _format(jdn, args.calendar)
    ref_year, month, day = (int(part) for part in reference["date"].split("-"))
    weekday_index = jdn % 7

    matches = []
    for year in range(args.from_year, args.to_year + 1):
        if year == ref_year:
            continue
        try:
            other_jdn, _ = _parse(f"{year}-{month}-{day}", args.calendar)
        except ToolError:
            continue  # např. 29. 2. v nepřestupném roce
        if other_jdn % 7 == weekday_index:
            matches.append(year)

    return {
        "reference": reference,
        "searched_years": f"{args.from_year}–{args.to_year}",
        "match_count": len(matches),
        "years": matches[:_MAX_LISTED_YEARS],
        "truncated": len(matches) > _MAX_LISTED_YEARS,
    }


TOOLS = [
    Tool(
        name="get_current_datetime",
        description=(
            "Vrátí aktuální datum, čas a den v týdnu. Použij vždy, když odpověď závisí na tom, "
            "jaký je dnes den nebo kolik je hodin – sám to nevíš."
        ),
        input_model=CurrentDatetimeInput,
        func=get_current_datetime,
    ),
    Tool(
        name="date_info",
        description=(
            "Pro zadané datum (roky 1–9999 n. l.) zjistí den v týdnu, pořadí dne v roce, "
            "zda je rok přestupný a kolik dní je od dneška. Ověří i to, zda datum existuje."
        ),
        input_model=DateInfoInput,
        func=date_info,
    ),
    Tool(
        name="date_difference",
        description="Spočítá počet dní (a týdnů) mezi dvěma daty.",
        input_model=DateDifferenceInput,
        func=date_difference,
    ),
    Tool(
        name="add_days",
        description="Přičte k datu (nebo odečte od data) zadaný počet dní a vrátí výsledné datum.",
        input_model=AddDaysInput,
        func=add_days,
    ),
    Tool(
        name="same_weekday_years",
        description=(
            "Najde roky, ve kterých stejný den a měsíc jako v zadaném datu připadl na stejný "
            "den v týdnu (např. ve kterých letech byl 16. 8. také středa). Hledá v rozmezí "
            f"from_year–to_year; vypíše nejvýše {_MAX_LISTED_YEARS} let, ale vrátí celkový počet."
        ),
        input_model=SameWeekdayYearsInput,
        func=same_weekday_years,
    ),
]
