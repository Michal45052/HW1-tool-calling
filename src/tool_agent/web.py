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
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import anthropic
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from . import history
from .agent import Agent, ToolCall
from .config import Settings
from .tools import TOOLS_BY_NAME
from .tools.base import ToolError
from .tools.outfit import recommend

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Modely, mezi kterými jde ve webu přepínat (model z .env se přidá automaticky).
WEB_MODELS = {
    "claude-haiku-5-5": "Haiku 5.5 · nejlevnější",
    "claude-sonnet-5-5": "Sonnet 5.5 · chytřejší",
}


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
    model: str | None = None  # None = model z .env


class MagicBallRequest(BaseModel):
    question: str = Field(max_length=300)


class OutfitRequest(BaseModel):
    city: str = Field(max_length=100)
    day_offset: int = Field(default=0, ge=0, le=6)
    hour: int | None = Field(default=None, ge=0, le=23)
    duration_hours: int = Field(default=3, ge=1, le=12)


class OutfitSimulation(BaseModel):
    """Režim „Vyzkoušej si“: vlastní počasí místo předpovědi."""

    temperature: float = Field(ge=-30, le=50)
    rain: bool = False
    wind: bool = False
    sun: bool = False


class QueenRequest(BaseModel):
    mood: str = Field(max_length=20)
    exclude: list[str] = Field(default_factory=list, max_length=50)


class OpenRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    name: str = Field(max_length=40)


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
    models = {settings.model: settings.model, **WEB_MODELS}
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
        return {
            "model": settings.model,
            "models": [{"id": model_id, "label": label} for model_id, label in models.items()],
            "tools": sorted(make_agent().tools),
        }

    @app.post("/api/reset")
    def reset(request: ResetRequest) -> dict:
        session = get_session(request.session_id)
        with session.lock:
            session.agent.reset()
            session.history_path = history.new_path()
        return {"ok": True}

    # ------------------------------------------------------------ historie
    def history_file(name: str) -> Path:
        if not history.is_conversation_name(name):
            raise HTTPException(400, "Neplatný název konverzace.")
        path = history.HISTORY_DIR / name
        if not path.is_file():
            raise HTTPException(404, "Konverzace neexistuje (možná byla smazána).")
        return path

    @app.get("/api/history")
    def list_history() -> list[dict]:
        return [
            {"name": c.path.name, "updated": c.updated, "first_question": c.first_question,
             "questions": c.questions}
            for c in history.list_conversations()
        ]

    @app.post("/api/history/open")
    def open_history(request: OpenRequest) -> dict:
        path = history_file(request.name)
        session = get_session(request.session_id)
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "Agent ještě zpracovává předchozí dotaz.")
        try:
            messages = history.load(path)
            session.agent.reset()
            session.agent.messages.extend(messages)
            session.history_path = path  # další dotazy se uloží do stejného souboru
        except (OSError, ValueError, KeyError) as exc:
            raise HTTPException(500, f"Konverzaci se nepodařilo načíst: {exc}") from None
        finally:
            session.lock.release()
        return {"name": path.name, "turns": history.transcript(messages)}

    @app.delete("/api/history/{name}")
    def delete_history(name: str) -> dict:
        path = history_file(name)
        history.delete(path)
        with sessions_lock:  # kdo měl smazanou konverzaci otevřenou, začne novou
            for session in sessions.values():
                if session.history_path == path:
                    session.agent.reset()
                    session.history_path = history.new_path()
        return {"ok": True}

    @app.post("/api/magic-ball")
    def magic_ball(request: MagicBallRequest) -> dict:
        """Záložka „Věštecká koule“: volá nástroj přímo, bez LLM (zdarma a hned)."""
        try:
            return TOOLS_BY_NAME["magic_ball"].run({"question": request.question.strip()})
        except ToolError as exc:
            raise HTTPException(400, str(exc)) from None
        except ValidationError:
            raise HTTPException(400, "Otázka musí mít 3 až 300 znaků.") from None

    @app.post("/api/outfit")
    def outfit(request: OutfitRequest) -> dict:
        """Záložka „Co na sebe“: nástroj outfit_advice napřímo, bez LLM."""
        try:
            return TOOLS_BY_NAME["outfit_advice"].run(
                {**request.model_dump(), "city": request.city.strip()}
            )
        except ToolError as exc:
            raise HTTPException(400, str(exc)) from None
        except ValidationError:
            raise HTTPException(400, "Zadej název města (aspoň 2 znaky).") from None

    @app.post("/api/queen")
    def queen(request: QueenRequest) -> dict:
        """Záložka „Queen“: nástroj queen_song napřímo, bez LLM."""
        try:
            return TOOLS_BY_NAME["queen_song"].run(request.model_dump())
        except ToolError as exc:
            raise HTTPException(400, str(exc)) from None
        except ValidationError:
            raise HTTPException(400, "Neznámá nálada.") from None

    @app.post("/api/outfit/simulate")
    def outfit_simulate(request: OutfitSimulation) -> dict:
        t = request.temperature
        return recommend(
            temp_max=t,
            temp_min=t - 6,
            rain_probability=80 if request.rain else 0,
            rain_mm=5 if request.rain else 0,
            wind_kmh=45 if request.wind else 10,
            uv_index=8 if request.sun else 2,
            weather_code=73 if request.rain and t <= 1 else None,  # pod nulou místo deště sníh
        )

    @app.post("/api/chat")
    def chat(request: ChatRequest) -> StreamingResponse:
        model = request.model or settings.model
        if model not in models:
            raise HTTPException(400, f"Neznámý model '{model}'.")
        session = get_session(request.session_id)
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "Agent ještě zpracovává předchozí dotaz.")

        events: queue.Queue[str | None] = queue.Queue()

        def work() -> None:
            agent = session.agent
            # Model jde přepnout i uprostřed konverzace – historie zůstává stejná.
            agent.settings = replace(agent.settings, model=model)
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
                            "cost_usd": estimate_cost(result, model),
                            "model": model,
                            "conversation": session.history_path.name,
                        },
                    )
                )
                try:
                    history.save(session.history_path, agent.messages, model)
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
