"""Test paralelního spouštění nástrojů – bez API."""

import time
from types import SimpleNamespace

from pydantic import BaseModel

from tool_agent.agent import Agent
from tool_agent.config import Settings
from tool_agent.tools.base import Tool, ToolError

SETTINGS = Settings(model="test-model", effort="low", max_steps=4, max_tokens=1000)
DELAY = 0.5


class SleepInput(BaseModel):
    label: str


def slow(args: SleepInput) -> dict:
    time.sleep(DELAY)
    if args.label == "chyba":
        raise ToolError("schválně selhalo")
    return {"label": args.label}


SLOW_TOOL = Tool(name="slow", description="test", input_model=SleepInput, func=slow)


class ScriptedClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **params):
        self.requests.append(list(params["messages"]))
        return self.responses.pop(0)


def usage():
    return SimpleNamespace(input_tokens=1, output_tokens=1)


def run_with_three_parallel_calls():
    labels = ["a", "chyba", "c"]
    client = ScriptedClient(
        [
            SimpleNamespace(
                stop_reason="tool_use",
                content=[
                    SimpleNamespace(type="tool_use", id=f"t{i}", name="slow", input={"label": lb})
                    for i, lb in enumerate(labels)
                ],
                usage=usage(),
            ),
            SimpleNamespace(
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text="hotovo")],
                usage=usage(),
            ),
        ]
    )
    reported = []
    agent = Agent(SETTINGS, tools=[SLOW_TOOL], client=client, on_tool_call=reported.append)
    started = time.perf_counter()
    result = agent.ask("spusť tři pomalé nástroje")
    return result, client, reported, time.perf_counter() - started


def test_tools_run_concurrently():
    _, _, _, elapsed = run_with_three_parallel_calls()
    assert elapsed < 2 * DELAY  # postupně by to trvalo 3 × 0,5 s


def test_results_keep_request_order_and_errors():
    result, client, reported, _ = run_with_three_parallel_calls()
    sent = client.requests[-1][-1]["content"]
    assert [block["tool_use_id"] for block in sent] == ["t0", "t1", "t2"]
    assert [block["is_error"] for block in sent] == [False, True, False]
    assert len(result.tool_calls) == 3
    assert len(reported) == 3  # každé volání bylo nahlášeno (pro výpis v CLI)
