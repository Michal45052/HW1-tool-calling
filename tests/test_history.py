"""Testy ukládání historie – do dočasné složky, bez API."""

import json

import pytest
from anthropic.types import TextBlock, ToolUseBlock

from tool_agent import history


@pytest.fixture(autouse=True)
def temp_history_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_DIR", tmp_path / "history")


CONVERSATION = [
    {"role": "user", "content": "Kolik je 2 + 2?"},
    {
        "role": "assistant",
        "content": [
            ToolUseBlock(type="tool_use", id="t1", name="calculate", input={"expression": "2+2"}),
        ],
    },
    {
        "role": "user",
        "content": [{"type": "tool_result", "tool_use_id": "t1", "content": '{"result": 4}'}],
    },
    {"role": "assistant", "content": [TextBlock(type="text", text="2 + 2 = 4")]},
    {"role": "user", "content": "A krát tři?"},
    {"role": "assistant", "content": [TextBlock(type="text", text="12")]},
]


def test_sdk_objects_are_converted_to_plain_json():
    converted = history.to_jsonable(CONVERSATION)
    json.dumps(converted)  # nesmí vyhodit chybu
    tool_use = converted[1]["content"][0]
    assert tool_use["type"] == "tool_use"
    assert tool_use["name"] == "calculate"
    assert tool_use["input"] == {"expression": "2+2"}
    assert converted[3]["content"][0]["text"] == "2 + 2 = 4"


def test_save_and_load_roundtrip():
    path = history.new_path()
    history.save(path, CONVERSATION, model="test-model")
    loaded = history.load(path)
    assert loaded == history.to_jsonable(CONVERSATION)


def test_list_conversations_newest_first():
    older = history.HISTORY_DIR / "2026-12-01_10-00-00.json"
    newer = history.HISTORY_DIR / "2026-12-08_10-00-00.json"
    history.save(older, [{"role": "user", "content": "Starý dotaz"}], "m")
    history.save(newer, CONVERSATION, "m")

    conversations = history.list_conversations()
    assert [c.path for c in conversations] == [newer, older]
    assert conversations[0].first_question == "Kolik je 2 + 2?"
    assert conversations[0].questions == 2  # výsledky nástrojů se jako dotazy nepočítají


def test_broken_file_is_skipped():
    history.HISTORY_DIR.mkdir(parents=True)
    (history.HISTORY_DIR / "2026-12-08_11-00-00.json").write_text("{ nevalidní", encoding="utf-8")
    assert history.list_conversations() == []


def test_summary():
    assert history.summary(history.to_jsonable(CONVERSATION)) == "2 dotazy, poslední: „A krát tři?“"
    assert history.summary([]) == "prázdná"
