"""Testy CLI, kontroly scénářů a odolnosti agenta – bez API."""

from types import SimpleNamespace

import pytest

from tool_agent.agent import Agent, AgentResult, ToolCall
from tool_agent.cli import estimate_cost, print_tool_call
from tool_agent.config import Settings
from tool_agent.scenarios import SCENARIOS, Scenario, check

SETTINGS = Settings(model="test-model", effort="low", max_steps=4, max_tokens=1000)


def call(name, is_error=False):
    return ToolCall(name=name, input={}, output="", is_error=is_error, duration_ms=1.0)


# -------------------------------------------------------------- kontrola scénářů


def test_scenario_ids_are_unique_and_cover_assignment():
    assert len({s.id for s in SCENARIOS}) == len(SCENARIOS)
    assert len(SCENARIOS) >= 5
    assert any(s.expect_no_tools for s in SCENARIOS)
    assert any(s.expect_tool_error for s in SCENARIOS)
    assert any(len(s.must_use) > 1 for s in SCENARIOS)


def test_check_passes_when_expectations_met():
    scenario = Scenario(
        id="x", title="", question="", expected="",
        must_use=frozenset({"calculate"}), expect_tool_error=True,
    )
    result = AgentResult(answer="ok", tool_calls=[call("calculate", is_error=True)])
    assert check(scenario, result) == []


def test_check_reports_problems():
    scenario = Scenario(
        id="x", title="", question="", expected="",
        must_use=frozenset({"weather"}), must_not_use=frozenset({"magic_ball"}),
        expect_tool_error=True,
    )
    result = AgentResult(answer="", tool_calls=[call("magic_ball")])
    problems = " | ".join(check(scenario, result))
    assert "nezavolal: weather" in problems
    assert "neměl volat: magic_ball" in problems
    assert "chybu nástroje" in problems
    assert "prázdná odpověď" in problems


def test_check_no_tools_expected():
    scenario = Scenario(id="x", title="", question="", expected="", expect_no_tools=True)
    assert check(scenario, AgentResult(answer="ok")) == []
    assert check(scenario, AgentResult(answer="ok", tool_calls=[call("calculate")]))


# ------------------------------------------------------------------- CLI výpis


def test_print_tool_call(capsys):
    print_tool_call(ToolCall("weather", {"city": "Praha"}, "{}", False, 1.0))
    print_tool_call(ToolCall("convert_currency", {"from_currency": "ABC"}, "Chyba: X", True, 1.0))
    out = capsys.readouterr().out
    assert "weather(city=Praha) ✓" in out
    assert "convert_currency(from_currency=ABC) ✗ 1 ms · Chyba: X" in out


def test_estimate_cost():
    result = AgentResult(answer="", input_tokens=1_000_000, output_tokens=100_000)
    assert estimate_cost(result, "claude-sonnet-5-5") == pytest.approx(2.0 + 1.0)
    assert estimate_cost(result, "neznamy-model") is None


# -------------------------------------------------- agent: callback a odolnost


def text_response(text):
    return SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=1, output_tokens=1),
    )


def tool_response():
    return SimpleNamespace(
        stop_reason="tool_use",
        content=[SimpleNamespace(type="tool_use", id="t1", name="calculate",
                                 input={"expression": "1+1"})],
        usage=SimpleNamespace(input_tokens=1, output_tokens=1),
    )


class ScriptedClient:
    """Vrací připravené odpovědi; položka typu Exception se místo vrácení vyhodí."""

    def __init__(self, script):
        self.script = list(script)
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **params):
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_on_tool_call_callback_is_called():
    seen = []
    agent = Agent(
        SETTINGS, client=ScriptedClient([tool_response(), text_response("2")]),
        on_tool_call=seen.append,
    )
    agent.ask("1+1?")
    assert [c.name for c in seen] == ["calculate"]


def test_api_failure_rolls_back_history():
    client = ScriptedClient([text_response("Ahoj"), RuntimeError("síť spadla"), text_response("OK")])
    agent = Agent(SETTINGS, client=client)
    agent.ask("Ahoj")
    history_before = list(agent.messages)

    with pytest.raises(RuntimeError):
        agent.ask("Tohle selže")
    assert agent.messages == history_before  # nedokončený dotaz zmizel z historie

    agent.ask("Pokračujeme")  # konverzace jde dál bez chyby
    assert agent.messages[-2]["content"] == "Pokračujeme"
