"""Jednorázové stažení českého kalendáře jmenin do src/tool_agent/data/name_days.json.

Zdroj: https://svatky.adresa.info (veřejné JSON API, bez klíče).
Aplikace pak s daty pracuje lokálně a za běhu na tomto webu nezávisí.

Spuštění:  uv run python scripts/download_name_days.py
"""

import json
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

URL = "https://svatky.adresa.info/json?date={ddmm}"
OUTPUT = Path(__file__).resolve().parent.parent / "src" / "tool_agent" / "data" / "name_days.json"
PAUSE_SECONDS = 0.2  # ohleduplnost k serveru


def fetch_day(day: date) -> list[str]:
    request = urllib.request.Request(
        URL.format(ddmm=day.strftime("%d%m")), headers={"User-Agent": "tool-agent-homework/0.1"}
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        rows = json.load(response)
    return [row["name"] for row in rows]


def main() -> None:
    calendar: dict[str, list[str]] = {}
    day = date(2024, 1, 1)  # přestupný rok, aby byl i 29. 2.
    while day.year == 2024:
        key = day.strftime("%m-%d")
        calendar[key] = fetch_day(day)
        print(key, ", ".join(calendar[key]) or "(nikdo)")
        time.sleep(PAUSE_SECONDS)
        day += timedelta(days=1)

    OUTPUT.write_text(json.dumps(calendar, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"\nUloženo {len(calendar)} dní do {OUTPUT}")


if __name__ == "__main__":
    main()
