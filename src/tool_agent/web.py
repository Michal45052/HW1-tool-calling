"""Webové rozhraní: chat v prohlížeči s živým průběhem práce agenta.

Spuštění:  uv run tool-agent web   →  http://127.0.0.1:8000

Jak funguje živý průběh (Server-Sent Events):
1. Prohlížeč pošle dotaz na POST /api/chat.
2. Server spustí agenta ve vlákně na pozadí. Agent hlásí průběh přes callbacky
   (on_step, on_tool_call) a server každé hlášení hned posílá do prohlížeče
   jako událost:  event: tool \n data: {...}
3. Na konci přijde událost "answer" (nebo "error") a spojení se ukončí.

Server běží jen na 127.0.0.1 (tento počítač) – zvenku není dostupný.
"""

import json
import logging
import queue
import threading
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path

import anthropic
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import history
from .agent import Agent, ToolCall
from .config import Settings

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    message: str = Field(min_length=1, max_length=4000)


class ResetRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)


@dataclass
class Session:
    """Jedna konverzace v prohlížeči (jedna záložka = jedna session)."""

    agent: Agent
    history_path: Path = field(default_factory=history.new_path)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _tool_call_data(call: ToolCall) -> dict:
    data = asdict(call)
    data["duration_ms"] = round(call.duration_ms)
    return data


def create_app(settings: Settings, agent_factory: Callable[[], Agent] | None = None) -> FastAPI:
    """agent_factory umožní v testech podstrčit agenta s falešným klientem."""
    from .cli import api_error_message, estimate_cost  # sdílené formátování s CLI

    make_agent = agent_factory or (lambda: Agent(settings))
    sessions: dict[str, Session] = {}
    sessions_lock = threading.Lock()
    app = FastAPI(title="Asistent s nástroji")

    def get_session(session_id: str) -> Session:
        with sessions_lock:
            if session_id not in sessions:
                sessions[session_id] = Session(agent=make_agent())
            return sessions[session_id]

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/info")
    def info() -> dict:
        return {"model": settings.model, "tools": sorted(make_agent().tools)}

    @app.post("/api/reset")
    def reset(request: ResetRequest) -> dict:
        session = get_session(request.session_id)
        with session.lock:
            session.agent.reset()
            session.history_path = history.new_path()
        return {"ok": True}

    @app.post("/api/chat")
    def chat(request: ChatRequest) -> StreamingResponse:
        session = get_session(request.session_id)
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "Agent ještě zpracovává předchozí dotaz.")

        events: queue.Queue[str | None] = queue.Queue()

        def work() -> None:
            agent = session.agent
            agent.on_step = lambda step: events.put(_sse("step", {"step": step}))
            agent.on_tool_call = lambda call: events.put(_sse("tool", _tool_call_data(call)))
            try:
                result = agent.ask(request.message)
                events.put(
                    _sse(
                        "answer",
                        {
                            "answer": result.answer,
                            "llm_calls": result.llm_calls,
                            "tool_calls": len(result.tool_calls),
                            "tokens": result.input_tokens + result.output_tokens,
                            "cost_usd": estimate_cost(result, settings.model),
                        },
                    )
                )
                try:
                    history.save(session.history_path, agent.messages, settings.model)
                except Exception as exc:  # uložení historie nesmí pokazit odpověď uživateli
                    log.warning("Historii se nepodařilo uložit: %s", exc)
            except anthropic.APIError as exc:
                events.put(_sse("error", {"message": api_error_message(exc)}))
            except Exception:
                log.exception("Neočekávaná chyba při zpracování dotazu")
                events.put(_sse("error", {"message": "Neočekávaná chyba serveru, viz logs/agent.log."}))
            finally:
                agent.on_step = agent.on_tool_call = None
                session.lock.release()
                events.put(None)  # konec streamu

        threading.Thread(target=work, daemon=True).start()

        def stream() -> Iterator[str]:
            while (item := events.get()) is not None:
                yield item

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app
