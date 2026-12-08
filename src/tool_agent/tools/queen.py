"""Nástroj `queen_song` – doporučí píseň od skupiny Queen podle nálady.

Proč nástroj a ne jen znalosti modelu: písně bere z ověřeného seznamu
(data/queen_songs.json), takže si model nevymyslí neexistující píseň
ani nesplete album či rok. Texty písní v datech záměrně nejsou
(autorská práva) – jen název, album, rok a vlastní česká věta.

Model musí volnou větu uživatele („všechno mě dneska štve“) převést
na jednu z pevných nálad – jinou hodnotu validace nepustí.
"""

import random
import urllib.parse
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .base import Tool, ToolError

SONGS_PATH = Path(__file__).resolve().parent.parent / "data" / "queen_songs.json"

Mood = Literal["radost", "párty", "smutek", "vztek", "láska", "motivace", "klid", "ulítlá"]

_rng = random.Random()  # v testech se nahradí generátorem s pevným seedem


class Song(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    album: str
    year: int = Field(ge=1970, le=2000)
    moods: list[Mood] = Field(min_length=1)
    why: str


@cache
def load_songs() -> list[Song]:
    return TypeAdapter(list[Song]).validate_json(SONGS_PATH.read_bytes())


class QueenSongInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mood: Mood = Field(
        description=(
            "Nálada uživatele převedená na jednu z hodnot: radost (dobrá nálada), párty "
            "(chce tančit, slavit), smutek, vztek (štve ho to, potřebuje se vybít), láska "
            "(zamilovanost, stýskání), motivace (potřebuje povzbudit, má před sebou výzvu), "
            "klid (relax, nostalgie), ulítlá (bláznivá, praštěná nálada)."
        )
    )
    exclude: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Názvy písní, které už uživatel dostal – při žádosti o 'jinou' je sem dej.",
    )


def queen_song(args: QueenSongInput) -> dict:
    excluded = {title.casefold() for title in args.exclude}
    matching = [s for s in load_songs() if args.mood in s.moods]
    available = [s for s in matching if s.title.casefold() not in excluded]
    if not available:
        raise ToolError(
            f"Pro náladu '{args.mood}' už jsem doporučil všech {len(matching)} písní ze seznamu. "
            "Zkus jinou náladu, nebo vyprázdni seznam exclude."
        )

    song = _rng.choice(available)
    others = [s.title for s in available if s is not song]
    query = urllib.parse.quote_plus(f"Queen {song.title}")
    return {
        "mood": args.mood,
        "title": song.title,
        "album": song.album,
        "year": song.year,
        "why": song.why,
        # jen odkaz na VYHLEDÁVÁNÍ na YouTube – nic se nestahuje ani nepřehrává
        "youtube_search": f"https://www.youtube.com/results?search_query={query}",
        "other_songs_for_this_mood": _rng.sample(others, k=min(3, len(others))),
    }


TOOL = Tool(
    name="queen_song",
    description=(
        "Doporučí píseň od skupiny Queen podle nálady uživatele (náhodně z ověřeného seznamu "
        "~40 písní) – vrátí název, album, rok, proč se hodí a odkaz na vyhledání písně na "
        "YouTube (uživateli ho představ jako vyhledávání, ne jako přehrání). "
        "Píseň nikdy nevymýšlej sám, vždy použij tento nástroj. Když chce uživatel jinou, "
        "pošli předchozí názvy v 'exclude'. Texty písní necituj. Pokud je uživatel ve vážné "
        "tísni, nestačí mu poslat písničku – odpověz vážně a lidsky."
    ),
    input_model=QueenSongInput,
    func=queen_song,
)
