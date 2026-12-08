"""Testy webového serveru – s falešným modelem, bez API."""

import json
from types import SimpleNamespace

import pytest
from anthropic.types import TextBlock, ToolUseBlock
from fastapi.testclient import TestClient

from tool_agent import history
from tool_agent.agent import Agent
from tool_agent.config import Settings
from tool_agent.web import create_app

SETTINGS = Settings(model="claude-sonnet-5-5", effort="low", max_steps=4, max_tokens=1000)
SESSION = "testsession123"


def usage():
    return SimpleNamespace(input_tokens=100, output_tokens=10)


class ScriptedClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **params):
        self.calls.append(params)
        return self.responses.pop(0)


def calculator_then_answer():
    # skutečné třídy bloků z SDK, aby šla odpověď i uložit do historie
    return [
        SimpleNamespace(
            stop_reason="tool_use",
            content=[ToolUseBlock(type="tool_use", id="t1", name="calculate",
                                  input={"expression": "2+2"})],
            usage=usage(),
        ),
        SimpleNamespace(
            stop_reason="end_turn",
            content=[TextBlock(type="text", text="2 + 2 = **4**")],
            usage=usage(),
        ),
    ]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_DIR", tmp_path / "history")
    app = create_app(SETTINGS, agent_factory=lambda: Agent(
        SETTINGS, client=ScriptedClient(calculator_then_answer())))
    return TestClient(app)


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_index_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Asistent s nástroji" in response.text


def test_info(client):
    info = client.get("/api/info").json()
    assert info["model"] == "claude-sonnet-5-5"
    assert "calculate" in info["tools"]


def test_chat_streams_progress_and_answer(client):
    response = client.post("/api/chat", json={"session_id": SESSION, "message": "Kolik je 2+2?"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = parse_sse(response.text)
    assert [name for name, _ in events] == ["step", "tool", "step", "answer"]
    tool = events[1][1]
    assert tool["name"] == "calculate" and tool["is_error"] is False
    answer = events[-1][1]
    assert answer["answer"] == "2 + 2 = **4**"
    assert answer["tool_calls"] == 1
    assert answer["cost_usd"] > 0


def test_chat_is_saved_to_history(client):
    client.post("/api/chat", json={"session_id": SESSION, "message": "Kolik je 2+2?"})
    saved = history.list_conversations()
    assert len(saved) == 1
    assert saved[0].first_question == "Kolik je 2+2?"


def test_invalid_request_rejected(client):
    assert client.post("/api/chat", json={"session_id": SESSION, "message": ""}).status_code == 422
    assert client.post("/api/chat", json={"message": "ahoj"}).status_code == 422


def test_reset(client):
    assert client.post("/api/reset", json={"session_id": SESSION}).json() == {"ok": True}


def test_magic_ball_answers_without_llm(client):
    response = client.post("/api/magic-ball", json={"question": "Vyhraju zítra zápas?"})
    assert response.status_code == 200
    data = response.json()
    assert data["answer_type"] in ("kladná", "neutrální", "záporná")
    assert data["answer"]


def test_magic_ball_blocks_rude_question(client):
    response = client.post("/api/magic-ball", json={"question": "Je můj šéf kokot?"})
    assert response.status_code == 400
    assert "neodpovídá" in response.json()["detail"]


def test_magic_ball_too_short_question(client):
    response = client.post("/api/magic-ball", json={"question": "  a "})
    assert response.status_code == 400


def test_info_lists_models(client):
    ids = [m["id"] for m in client.get("/api/info").json()["models"]]
    assert "claude-haiku-5-5" in ids and "claude-sonnet-5-5" in ids


def test_chat_uses_selected_model(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_DIR", tmp_path / "history")
    fake = ScriptedClient(calculator_then_answer())
    app = create_app(SETTINGS, agent_factory=lambda: Agent(SETTINGS, client=fake))
    response = TestClient(app).post(
        "/api/chat", json={"session_id": SESSION, "message": "2+2?", "model": "claude-haiku-5-5"})
    answer = [data for event, data in parse_sse(response.text) if event == "answer"][0]
    assert answer["model"] == "claude-haiku-5-5"
    assert {call["model"] for call in fake.calls} == {"claude-haiku-5-5"}
    assert all("fallbacks" not in call for call in fake.calls)  # Haiku fallback nemá


def test_chat_rejects_unknown_model(client):
    response = client.post(
        "/api/chat", json={"session_id": SESSION, "message": "ahoj", "model": "gpt-5"})
    assert response.status_code == 400


def test_outfit_simulation_hot_day(client):
    response = client.post("/api/outfit/simulate", json={"temperature": 40, "sun": True})
    assert response.status_code == 200
    data = response.json()
    assert data["level"] == "horko"
    assert any("kraťasy" in c["item"] for c in data["clothes"])


def test_outfit_simulation_cold_rain_becomes_snow(client):
    data = client.post("/api/outfit/simulate", json={"temperature": -3, "rain": True}).json()
    assert any("kluzké" in tip for tip in data["tips"])


def test_outfit_simulation_validates_range(client):
    assert client.post("/api/outfit/simulate", json={"temperature": 80}).status_code == 422


def test_outfit_unknown_city_is_400(client, monkeypatch):
    from tool_agent.tools import weather
    monkeypatch.setattr(weather, "_get_json", lambda url, params: {})
    response = client.post("/api/outfit", json={"city": "Xyzzy"})
    assert response.status_code == 400
    assert "nenašel" in response.json()["detail"]


def test_outfit_passes_time_to_tool(client, monkeypatch):
    from tool_agent.tools import TOOLS_BY_NAME
    from tool_agent.tools import outfit as outfit_module
    seen = {}

    def fake(args):
        seen.update(args.model_dump())
        return {"ok": True}

    monkeypatch.setitem(TOOLS_BY_NAME, "outfit_advice",
                        outfit_module.Tool(name="outfit_advice", description="x",
                                           input_model=outfit_module.OutfitInput, func=fake))
    response = client.post("/api/outfit", json={"city": " Praha ", "hour": 18, "duration_hours": 2})
    assert response.status_code == 200
    assert seen == {"city": "Praha", "country_code": None, "day_offset": 0, "hour": 18, "duration_hours": 2}
