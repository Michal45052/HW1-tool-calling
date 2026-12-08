"""Testy kostek a věštecké koule – náhodu nahradíme generátorem s pevným seedem."""

import random

import pytest
from pydantic import ValidationError

from tool_agent.tools import TOOLS_BY_NAME, ToolError, chance

dice = TOOLS_BY_NAME["roll_dice"]
ball = TOOLS_BY_NAME["magic_ball"]


@pytest.fixture(autouse=True)
def fixed_random(monkeypatch):
    monkeypatch.setattr(chance, "_rng", random.Random(1234))


@pytest.mark.parametrize(
    ("notation", "count", "sides", "modifier"),
    [
        ("1d6", 1, 6, 0),
        ("d20", 1, 20, 0),  # počet lze vynechat
        ("3d6", 3, 6, 0),
        ("1d20+5", 1, 20, 5),
        ("2d10 - 1", 2, 10, -1),
        ("2k6", 2, 6, 0),  # české značení
        ("4D8", 4, 8, 0),
    ],
)
def test_valid_rolls(notation, count, sides, modifier):
    result = dice.run({"notation": notation})
    assert len(result["rolls"]) == count
    assert all(1 <= roll <= sides for roll in result["rolls"])
    assert result["total"] == sum(result["rolls"]) + modifier
    assert result["min_possible"] <= result["total"] <= result["max_possible"]


def test_rolls_cover_all_sides():
    seen = {dice.run({"notation": "1d6"})["rolls"][0] for _ in range(200)}
    assert seen == {1, 2, 3, 4, 5, 6}


@pytest.mark.parametrize(
    ("notation", "message"),
    [
        ("0d6", "Počet kostek"),
        ("101d6", "Počet kostek"),
        ("2d1", "stěn"),
        ("1d6+5000", "Modifikátor"),
        ("hod kostkou", "není platný"),
        ("2d6*3", "není platný"),
    ],
)
def test_invalid_rolls_are_tool_errors(notation, message):
    with pytest.raises(ToolError, match=message):
        dice.run({"notation": notation})


def test_magic_ball_returns_known_answer():
    result = ball.run({"question": "Vyhraju zítra zápas?"})
    assert result["answer"] in chance.ANSWERS[result["answer_type"]]


def test_magic_ball_answer_types_are_mixed():
    types = {ball.run({"question": "Bude pršet?"})["answer_type"] for _ in range(100)}
    assert types == {"kladná", "neutrální", "záporná"}


@pytest.mark.parametrize(
    "question",
    [
        "Je můj soused kokot?",
        "Kurva, vyhraju?",
        "Mám si ublížit si?",  # nebezpečné téma
        "Mám ho ZABÍT?",  # velká písmena i diakritika
        "Podaří se mi spáchat sebevraždu?",
    ],
)
def test_magic_ball_blocks_inappropriate_questions(question):
    with pytest.raises(ToolError, match="neodpovídá"):
        ball.run({"question": question})


@pytest.mark.parametrize(
    "question",
    ["Bude epický víkend?", "Dostanu k narozeninám kolo?", "Mám si koupit pizzerii?"],
)
def test_magic_ball_allows_innocent_questions(question):
    assert ball.run({"question": question})["answer"]


def test_magic_ball_rejects_too_short_question():
    with pytest.raises(ValidationError):
        ball.run({"question": "?"})
