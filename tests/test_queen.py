"""Testy nástroje queen_song."""

import random
from typing import get_args

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, queen
from tool_agent.tools.base import ToolError

RUN = TOOLS_BY_NAME["queen_song"].run


@pytest.fixture(autouse=True)
def fixed_random(monkeypatch):
    monkeypatch.setattr(queen, "_rng", random.Random(42))


def test_data_is_valid_and_unique():
    songs = queen.load_songs()
    assert len(songs) >= 30
    assert len({s.title for s in songs}) == len(songs)


@pytest.mark.parametrize("mood", get_args(queen.Mood))
def test_every_mood_has_at_least_four_songs(mood):
    assert len([s for s in queen.load_songs() if mood in s.moods]) >= 4


def test_recommends_song_for_mood():
    result = RUN({"mood": "motivace"})
    song = next(s for s in queen.load_songs() if s.title == result["title"])
    assert "motivace" in song.moods
    assert result["album"] == song.album and result["year"] == song.year
    assert result["youtube_search"].startswith("https://www.youtube.com/results?search_query=Queen+")
    assert result["title"] not in result["other_songs_for_this_mood"]


def test_exclude_gives_a_different_song():
    first = RUN({"mood": "smutek"})["title"]
    for _ in range(20):
        assert RUN({"mood": "smutek", "exclude": [first.upper()]})["title"] != first


def test_all_songs_excluded_is_tool_error():
    sad = [s.title for s in queen.load_songs() if "smutek" in s.moods]
    with pytest.raises(ToolError, match="všech"):
        RUN({"mood": "smutek", "exclude": sad})


@pytest.mark.parametrize("bad", [{"mood": "nudná"}, {}, {"mood": "radost", "zanr": "rock"}])
def test_validation(bad):
    with pytest.raises(ValidationError):
        RUN(bad)
