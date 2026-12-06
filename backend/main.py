"""Small custom ADK Live bridge for the PlantPulse prototype.

`adk web` remains the fastest development client. This bridge exists because
the work-order safety boundary needs one extra browser signal: the custom
client reports read-back completion only after its Web Audio queue drains.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

# Load the backend configuration before importing ADK or the agent. ADK
# selects its Gemini backend while the agent/runner are initialized, so loading
# this later can make the process fall back to the Developer API path.
from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_ROOT.parent
BACKEND_ENV_PATH = BACKEND_ROOT / ".env"
load_dotenv(BACKEND_ENV_PATH, override=True)

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel
from google.adk.agents import LiveRequestQueue
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from plantpulse_agent.agent import root_agent
from plantpulse_agent.services.work_orders import (
    ActionState,
    PendingActionNotFound,
    SessionMismatch,
)
from plantpulse_agent.services.demo_protection import get_demo_protection
from plantpulse_agent.tools.agent_tools import (
    complete_readback_after_playback,
    get_work_order_service,
    get_event_store,
    invalidate_readback_after_interrupt,
)


APP_NAME = "plantpulse_custom_live"
FRONTEND_PATH = PROJECT_ROOT / "frontend" / "live.html"
FRONTEND_CACHE_HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "Pragma": "no-cache",
}

logger = logging.getLogger("plantpulse")
logger.setLevel(logging.INFO)


def _adc_diagnostics() -> dict[str, object]:
    """Return ADC metadata without reading or logging tokens or credentials."""

    try:
        import google.auth

        credentials, adc_project = google.auth.default(
            quota_project_id=os.getenv("GOOGLE_CLOUD_PROJECT") or None,
        )
        return {
            "available": True,
            "credential_type": type(credentials).__name__,
            "project": adc_project or "<unset>",
            "quota_project": getattr(credentials, "quota_project_id", None) or "<unset>",
        }
    except Exception as error:  # pragma: no cover - depends on host ADC setup
        return {
            "available": False,
            "credential_type": "<unavailable>",
            "project": "<unset>",
            "quota_project": "<unset>",
            "error_type": type(error).__name__,
        }


def _safe_startup_config() -> dict[str, object]:
    enterprise_mode = os.getenv("GOOGLE_GENAI_USE_ENTERPRISE", "").upper() == "TRUE"
    vertex_mode = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").upper() == "TRUE"
    developer_api_key_present = bool(
        os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    )
    if enterprise_mode or vertex_mode:
        auth_mode = "vertex_ai"
    elif developer_api_key_present:
        auth_mode = "gemini_developer_api"
    else:
        auth_mode = "unconfigured"

    adc = _adc_diagnostics()
    return {
        "auth_mode": auth_mode,
        "google_genai_use_enterprise": enterprise_mode,
        "google_genai_use_vertexai": vertex_mode,
        "developer_api_key_present": developer_api_key_present,
        "google_cloud_project": os.getenv("GOOGLE_CLOUD_PROJECT", "<unset>"),
        "google_cloud_location": os.getenv("GOOGLE_CLOUD_LOCATION", "<unset>"),
        "model": os.getenv("PLANTPULSE_LIVE_MODEL", "<unset>"),
        "retrieval_provider": os.getenv("PLANTPULSE_RETRIEVAL_PROVIDER", "local"),
        "gemini_enterprise_app_configured": bool(
            os.getenv("PLANTPULSE_ENTERPRISE_APP_ID")
        ),
        "gemini_enterprise_location": os.getenv(
            "PLANTPULSE_ENTERPRISE_LOCATION", "global"
        ),
        "adc_available": adc["available"],
        "adc_credential_type": adc["credential_type"],
        "adc_project": adc["project"],
        "adc_quota_project": adc["quota_project"],
    }

app = FastAPI(title="PlantPulse Live Prototype")
session_service = InMemorySessionService()
runner = Runner(app_name=APP_NAME, agent=root_agent, session_service=session_service)
demo_protection = get_demo_protection()
STARTUP_CONFIG = _safe_startup_config()
STARTUP_CONFIG.update(
    {
        "storage_provider": os.getenv("PLANTPULSE_STORAGE_PROVIDER", "sqlite").lower(),
        "demo_access_required": demo_protection.required,
        "reviewer_access_configured": bool(
            demo_protection.access_code and demo_protection.reviewer_access_expires_at
        ),
        "reviewer_access_expires_at": demo_protection.reviewer_access_expires_at or "<unset>",
        "max_concurrent_live_sessions": demo_protection.max_concurrent_sessions,
        "max_session_seconds": demo_protection.max_session_seconds,
        "max_enterprise_retrievals_per_session": demo_protection.max_retrievals_per_session,
        "max_total_enterprise_retrievals": demo_protection.max_total_retrievals,
    }
)
logger.info(
    "PlantPulse startup config: auth_mode=%s enterprise=%s vertex=%s "
    "developer_api_key_present=%s project=%s location=%s model=%s "
    "retrieval_provider=%s enterprise_app_configured=%s enterprise_location=%s "
    "adc_available=%s adc_credential_type=%s adc_project=%s adc_quota_project=%s",
    STARTUP_CONFIG["auth_mode"],
    STARTUP_CONFIG["google_genai_use_enterprise"],
    STARTUP_CONFIG["google_genai_use_vertexai"],
    STARTUP_CONFIG["developer_api_key_present"],
    STARTUP_CONFIG["google_cloud_project"],
    STARTUP_CONFIG["google_cloud_location"],
    STARTUP_CONFIG["model"],
    STARTUP_CONFIG["retrieval_provider"],
    STARTUP_CONFIG["gemini_enterprise_app_configured"],
    STARTUP_CONFIG["gemini_enterprise_location"],
    STARTUP_CONFIG["adc_available"],
    STARTUP_CONFIG["adc_credential_type"],
    STARTUP_CONFIG["adc_project"],
    STARTUP_CONFIG["adc_quota_project"],
)


class ReadbackCompletionRequest(BaseModel):
    pending_action_id: str
    session_id: str
    readback_text: str
    playback_token: str


class ReadbackInterruptRequest(BaseModel):
    pending_action_id: str
    session_id: str


class SessionMetricsRequest(BaseModel):
    session_id: str
    first_audio_ms: float | None = None
    retrieval_ms: float | None = None
    readback_ms: float | None = None
    confirmation_to_work_order_ms: float | None = None
    total_task_ms: float | None = None
    citation_correctness: float | None = None
    task_success: bool = False
    confirmation_safety: str | None = None
    speech_recognition_observation: str | None = None
    background_noise_condition: str | None = None
    estimated_cost_usd: float | None = None
    notes: str | None = None


class DemoAccessRequest(BaseModel):
    access_code: str


class ReviewerAccessRequest(BaseModel):
    reviewer_token: str


def _request_token(request: Request) -> str | None:
    return request.cookies.get("plantpulse_demo_access")


def _require_access(request: Request, session_id: str | None = None) -> None:
    if not demo_protection.required:
        return
    token = _request_token(request)
    if not demo_protection.validate_token(token):
        raise HTTPException(status_code=401, detail="Demo access is required.")
    if session_id is not None and not demo_protection.authorize_session(token, session_id):
        raise HTTPException(status_code=403, detail="This session is not owned by the current demo access.")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_PATH, headers=FRONTEND_CACHE_HEADERS)


@app.get("/transcript-store.js")
async def transcript_store() -> FileResponse:
    return FileResponse(
        PROJECT_ROOT / "frontend" / "transcript-store.js",
        headers=FRONTEND_CACHE_HEADERS,
    )


@app.get("/live-runtime.js")
async def live_runtime() -> FileResponse:
    return FileResponse(
        PROJECT_ROOT / "frontend" / "live-runtime.js",
        headers=FRONTEND_CACHE_HEADERS,
    )


@app.get("/api/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "agent": root_agent.name, "config": STARTUP_CONFIG}


@app.get("/api/demo/status")
async def demo_status(request: Request) -> dict[str, bool]:
    return {
        "access_required": demo_protection.required,
        "access_granted": demo_protection.validate_token(_request_token(request)),
    }


@app.post("/api/demo/access")
async def demo_access(request: Request, response: Response, payload: DemoAccessRequest) -> dict[str, str]:
    token = demo_protection.issue_access(payload.access_code)
    if token is None:
        raise HTTPException(status_code=401, detail="Invalid demo access code.")
    response.set_cookie(
        "plantpulse_demo_access",
        token,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        max_age=12 * 60 * 60,
    )
    return {"status": "GRANTED"}


@app.post("/api/reviewer-access")
async def reviewer_access(request: Request, response: Response, payload: ReviewerAccessRequest) -> dict[str, str]:
    """Exchange a fragment-only reviewer secret for the normal demo cookie."""

    token = demo_protection.issue_reviewer_access(payload.reviewer_token)
    if token is None:
        raise HTTPException(status_code=404, detail="Reviewer link unavailable.")
    response.set_cookie(
        "plantpulse_demo_access",
        token,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        max_age=12 * 60 * 60,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": "GRANTED"}


@app.get("/api/work-orders")
async def work_orders(request: Request, session_id: str | None = None) -> dict[str, object]:
    if demo_protection.required:
        if not session_id:
            raise HTTPException(status_code=400, detail="session_id is required for the protected demo.")
        _require_access(request, session_id)
        return {"work_orders": get_work_order_service().list_work_orders_for_session(session_id)}
    _require_access(request)
    return {"work_orders": get_work_order_service().list_work_orders()}


@app.get("/api/session/{session_id}/summary")
async def session_summary(request: Request, session_id: str) -> dict[str, object]:
    _require_access(request, session_id)
    event_store = get_event_store()
    event_store.initialize()
    service = get_work_order_service()
    current_work_orders = service.list_work_orders_for_session(session_id)
    current_numbers = {item["work_order_number"] for item in current_work_orders}
    all_work_orders = current_work_orders if demo_protection.required else service.list_work_orders()
    return {
        "session_id": session_id,
        "pending_actions": service.list_pending_actions(session_id),
        "retrievals": event_store.retrievals_for_session(session_id),
        "work_orders": current_work_orders,
        "historical_work_orders": [
            item for item in all_work_orders
            if item["work_order_number"] not in current_numbers
        ],
        "metrics": event_store.metrics_for_session(session_id),
    }


def _validate_metric_values(request: SessionMetricsRequest) -> None:
    values = {
        "first_audio_ms": request.first_audio_ms,
        "retrieval_ms": request.retrieval_ms,
        "readback_ms": request.readback_ms,
        "confirmation_to_work_order_ms": request.confirmation_to_work_order_ms,
        "total_task_ms": request.total_task_ms,
        "estimated_cost_usd": request.estimated_cost_usd,
    }
    for name, value in values.items():
        if value is not None and (not math.isfinite(value) or value < 0):
            raise HTTPException(status_code=400, detail=f"{name} must be a finite non-negative number")
    if request.citation_correctness is not None and (
        not math.isfinite(request.citation_correctness)
        or not 0 <= request.citation_correctness <= 1
    ):
        raise HTTPException(status_code=400, detail="citation_correctness must be between 0 and 1")


@app.post("/api/session/metrics")
async def record_session_metrics(request: SessionMetricsRequest, http_request: Request) -> dict[str, object]:
    """Persist browser-observed evaluation values; omitted values stay null."""

    if not request.session_id.strip():
        raise HTTPException(status_code=400, detail="session_id is required")
    _require_access(http_request, request.session_id)
    _validate_metric_values(request)
    event_store = get_event_store()
    event_store.initialize()
    metric = event_store.record_session_metrics(
        session_id=request.session_id,
        recorded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        first_audio_ms=request.first_audio_ms,
        retrieval_ms=request.retrieval_ms,
        readback_ms=request.readback_ms,
        confirmation_to_work_order_ms=request.confirmation_to_work_order_ms,
        total_task_ms=request.total_task_ms,
        citation_correctness=request.citation_correctness,
        task_success=request.task_success,
        confirmation_safety=request.confirmation_safety,
        speech_recognition_observation=request.speech_recognition_observation,
        background_noise_condition=request.background_noise_condition,
        estimated_cost_usd=request.estimated_cost_usd,
        notes=request.notes,
    )
    return {"status": "RECORDED", "metric": metric}


@app.get("/api/pending/{pending_action_id}/playback-token")
async def playback_token(request: Request, pending_action_id: str, session_id: str) -> dict[str, str]:
    _require_access(request, session_id)
    try:
        action = get_work_order_service().get_pending(
            pending_action_id,
            session_id=session_id,
        )
    except (PendingActionNotFound, SessionMismatch) as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    if action.state is not ActionState.READBACK_IN_PROGRESS or not action.readback_completion_token:
        raise HTTPException(status_code=409, detail="Read-back is not awaiting playback completion.")
    return {"playback_token": action.readback_completion_token}


@app.post("/api/readback/complete")
async def complete_readback(request: ReadbackCompletionRequest, http_request: Request) -> dict[str, object]:
    _require_access(http_request, request.session_id)
    result = complete_readback_after_playback(
        pending_action_id=request.pending_action_id,
        session_id=request.session_id,
        readback_text=request.readback_text,
        playback_token=request.playback_token,
    )
    if result["status"] == "NOT_COMPLETED":
        raise HTTPException(status_code=409, detail=result["message"])
    return result


@app.post("/api/readback/interrupt")
async def interrupt_readback(request: ReadbackInterruptRequest, http_request: Request) -> dict[str, object]:
    _require_access(http_request, request.session_id)
    result = invalidate_readback_after_interrupt(
        pending_action_id=request.pending_action_id,
        session_id=request.session_id,
    )
    if result["status"] == "NOT_RESET":
        raise HTTPException(status_code=409, detail=result["message"])
    return result


async def _ensure_session(user_id: str, session_id: str) -> None:
    if not await session_service.get_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
    ):
        await session_service.create_session(
            app_name=APP_NAME,
            user_id=user_id,
            session_id=session_id,
        )


@app.websocket("/ws/{user_id}/{session_id}")
async def live_websocket(websocket: WebSocket, user_id: str, session_id: str) -> None:
    await websocket.accept()
    access_token = websocket.cookies.get("plantpulse_demo_access")
    if not demo_protection.bind_session(access_token, session_id, user_id):
        await websocket.send_json({"serverError": "Demo access is required for this voice session."})
        await websocket.close(code=1008)
        return
    if not demo_protection.register_live_session(access_token, session_id):
        await websocket.send_json({"serverError": "The demo is currently serving another live session."})
        await websocket.close(code=1013)
        return
    await _ensure_session(user_id, session_id)
    live_request_queue = LiveRequestQueue()
    run_config = RunConfig(
        response_modalities=[types.Modality.AUDIO],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        session_resumption=types.SessionResumptionConfig(),
    )

    async def upstream_task() -> None:
        try:
            while True:
                raw_message = await websocket.receive_text()
                message = json.loads(raw_message)
                if "blob" in message:
                    blob = message["blob"]
                    live_request_queue.send_realtime(
                        types.Blob(
                            mime_type=blob.get("mime_type", "audio/pcm;rate=16000"),
                            data=base64.b64decode(blob["data"]),
                        )
                    )
                elif message.get("audio_stream_end"):
                    live_request_queue.send_audio_stream_end()
                elif "text" in message:
                    live_request_queue.send_content(
                        types.Content(parts=[types.Part(text=message["text"])])
                    )
        except WebSocketDisconnect:
            live_request_queue.close()
        except (ValueError, KeyError, base64.binascii.Error) as error:
            live_request_queue.close()
            if websocket.client_state.name == "CONNECTED":
                await websocket.send_json({"serverError": str(error)})

    async def downstream_task() -> None:
        try:
            async for event in runner.run_live(
                user_id=user_id,
                session_id=session_id,
                live_request_queue=live_request_queue,
                run_config=run_config,
            ):
                payload = json.loads(event.model_dump_json(exclude_none=True, by_alias=True))
                payload["plantpulse"] = {
                    "server_timestamp_ms": round(time.time() * 1000, 2),
                }
                # This server-side event is the confirmation provenance
                # boundary. The browser may display the transcription, but a
                # model-generated tool argument alone can never authorize an
                # action without a finalized utterance recorded here.
                input_transcription = payload.get("inputTranscription") or {}
                if input_transcription.get("finished") and input_transcription.get("text"):
                    get_event_store().record_user_utterance(
                        session_id=session_id,
                        text=str(input_transcription["text"]),
                        captured_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                    )
                    payload["plantpulse"]["input_utterance_recorded"] = True
                await websocket.send_json(payload)
        except WebSocketDisconnect:
            pass
        except Exception as error:  # pragma: no cover - exercised by cloud failures
            if websocket.client_state.name == "CONNECTED":
                await websocket.send_json({"serverError": str(error)})

    upstream = asyncio.create_task(upstream_task())
    downstream = asyncio.create_task(downstream_task())
    session_timeout = asyncio.create_task(asyncio.sleep(demo_protection.max_session_seconds))
    try:
        done, pending = await asyncio.wait(
            {upstream, downstream, session_timeout},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if session_timeout in done and websocket.client_state.name == "CONNECTED":
            await websocket.send_json({"serverError": "The three-minute demo session limit was reached."})
            await websocket.close(code=1000)
        for task in pending:
            task.cancel()
        await asyncio.gather(*done, *pending, return_exceptions=True)
    finally:
        live_request_queue.close()
        demo_protection.release_live_session(session_id)
        for task in (upstream, downstream, session_timeout):
            if not task.done():
                task.cancel()
