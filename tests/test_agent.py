"""Testy smyčky agenta s falešným (fake) klientem – bez API, zdarma.

Fake klient vrací předem připravené odpovědi „modelu“, takže můžeme
přesně otestovat, co program udělá s tool_use, chybami a limitem kroků.
"""

from types import SimpleNamespace

import pytest

from tool_agent.agent import Agent
from tool_agent.config import Settings

SETTINGS = Settings(model="test-model", effort="low", max_steps=4, max_tokens=1000)


def text_response(text):
    return SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )


def tool_response(*calls):
    """calls = (id, jméno_nástroje, vstup)"""
    blocks = [SimpleNamespace(type="tool_use", id=i, name=n, input=inp) for i, n, inp in calls]
    return SimpleNamespace(
        stop_reason="tool_use",
        content=blocks,
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **params):
        # uložíme kopii zpráv, jak vypadaly v okamžiku volání
        self.requests.append({**params, "messages": list(params["messages"])})
        response = self.responses.pop(0)
        if isinstance(response, Exception):  # simulace výpadku API
            raise response
        return response


def last_tool_results(client):
    """Výsledky nástrojů z posledního požadavku poslaného modelu."""
    return client.requests[-1]["messages"][-1]["content"]


def test_answer_without_tools():
    client = FakeClient([text_response("Babičku napsala Božena Němcová.")])
    result = Agent(SETTINGS, client=client).ask("Kdo napsal Babičku?")

    assert result.answer == "Babičku napsala Božena Němcová."
    assert result.tool_calls == []
    assert result.llm_calls == 1


def test_single_tool_call_result_sent_back():
    client = FakeClient(
        [
            tool_response(("t1", "calculate", {"expression": "17 * 23"})),
            text_response("17 × 23 = 391"),
        ]
    )
    result = Agent(SETTINGS, client=client).ask("Kolik je 17 * 23?")

    assert result.answer == "17 × 23 = 391"
    assert [c.name for c in result.tool_calls] == ["calculate"]
    sent = last_tool_results(client)
    assert sent[0]["tool_use_id"] == "t1"
    assert sent[0]["is_error"] is False
    assert '"result": 391' in sent[0]["content"]


def test_tool_error_is_reported_to_model():
    client = FakeClient(
        [
            tool_response(("t1", "calculate", {"expression": "1/0"})),
            text_response("Nulou dělit nelze."),
        ]
    )
    result = Agent(SETTINGS, client=client).ask("Kolik je 1/0?")

    sent = last_tool_results(client)[0]
    assert sent["is_error"] is True
    assert "nulou" in sent["content"]
    assert result.tool_calls[0].is_error


def test_invalid_arguments_and_unknown_tool_do_not_crash():
    client = FakeClient(
        [
            tool_response(
                ("t1", "calculate", {"vyraz": "1+1"}),  # špatný název argumentu
                ("t2", "neexistuje", {}),  # neznámý nástroj
            ),
            text_response("Omlouvám se, něco se nepovedlo."),
        ]
    )
    Agent(SETTINGS, client=client).ask("test")

    first, second = last_tool_results(client)
    assert first["is_error"] and "Neplatné argumenty" in first["content"]
    assert second["is_error"] and "neexistuje" in second["content"]


def test_multiple_sequential_tool_calls():
    client = FakeClient(
        [
            tool_response(("t1", "calculate", {"expression": "2 + 3"})),
            tool_response(("t2", "calculate", {"expression": "5 * 10"})),
            text_response("Výsledek je 50."),
        ]
    )
    result = Agent(SETTINGS, client=client).ask("Spočítej (2+3)*10 postupně")

    assert len(result.tool_calls) == 2
    assert result.llm_calls == 3
    assert result.answer == "Výsledek je 50."


def test_step_limit_stops_endless_loop():
    endless = [tool_response((f"t{i}", "calculate", {"expression": "1+1"})) for i in range(10)]
    agent = Agent(SETTINGS, client=FakeClient(endless))
    result = agent.ask("zacykli se")

    assert result.stop_reason == "max_steps"
    assert result.llm_calls == SETTINGS.max_steps
    assert agent.messages[-1]["role"] == "assistant"  # konverzace jde dál použít


def test_conversation_history_is_kept():
    client = FakeClient([text_response("Ahoj!"), text_response("Jmenuješ se Michal.")])
    agent = Agent(SETTINGS, client=client)
    agent.ask("Ahoj, jmenuji se Michal.")
    agent.ask("Jak se jmenuji?")

    sent_messages = client.requests[-1]["messages"]
    assert sent_messages[0]["content"] == "Ahoj, jmenuji se Michal."
    assert len(sent_messages) == 3  # user, assistant, user


def test_api_failure_rolls_back_history():
    """Když API uprostřed dotazu selže, historie se vrátí do stavu před dotazem."""
    client = FakeClient([
        text_response("Ahoj!"),
        tool_response(("t1", "calculate", {"expression": "2+2"})),
        ConnectionError("API je nedostupné"),
    ])
    agent = Agent(SETTINGS, client=client)
    agent.ask("Ahoj")
    before = list(agent.messages)

    with pytest.raises(ConnectionError):
        agent.ask("Kolik je 2+2?")

    assert agent.messages == before  # žádná rozbitá polovina konverzace nezůstala
