"""ADK function tools for the PlantPulse prototype.

The retrieval provider is configured explicitly and reports whether results
came from Gemini Enterprise Search or the labeled local synthetic fallback.
Work-order execution uses SQLite locally and Firestore when the deployment
storage provider is explicitly selected.
"""

from __future__ import annotations

import os
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from google.adk.tools import ToolContext

from ..services.database import Database
from ..services.demo_protection import get_demo_protection
from ..services.enterprise_search import (
    EnterpriseSearchUnavailable,
    search_discovery_engine,
    search_enterprise,
)
from ..services.work_orders import (
    ConfirmationRejected,
    InvalidReadback,
    InvalidTransition,
    PendingActionNotFound,
    SessionMismatch,
    WorkOrderService,
)
from ..services.firestore import create_event_store, create_work_order_service
from .knowledge import (
    RETRIEVAL_MODE,
    known_document_ids,
    search_synthetic_knowledge,
    validate_equipment_identifier,
)


_work_order_service: Any | None = None
_retrieval_database = create_event_store()
logger = logging.getLogger("plantpulse.agent_tools")


def get_work_order_service() -> Any:
    """Return the configured durable work-order service.

    SQLite remains the default. Cloud Run sets ``PLANTPULSE_STORAGE_PROVIDER``
    to ``firestore`` so proposal state and execution idempotency survive an
    instance restart.
    """

    global _work_order_service
    if _work_order_service is None:
        _work_order_service = create_work_order_service()
    return _work_order_service


def get_event_store() -> Any:
    """Return the configured audit, metrics, and utterance store."""

    global _retrieval_database
    return _retrieval_database


def _session_id(tool_context: ToolContext) -> str:
    return tool_context.session.id


def _context_state(tool_context: ToolContext | None) -> Any:
    return getattr(tool_context, "state", None) if tool_context is not None else None


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _pending_action_dict(action: Any, *, include_playback_token: bool = False) -> dict[str, Any]:
    result = {
        "pending_action_id": action.pending_action_id,
        "session_id": action.session_id,
        "equipment_id": action.equipment_id,
        "production_line": action.production_line,
        "issue_description": action.issue_description,
        "recommended_inspection": action.recommended_inspection,
        "priority": action.priority,
        "supporting_document_ids": list(action.supporting_document_ids),
        "state": action.state.value,
        "proposal_version": action.proposal_version,
        "expires_at": action.expires_at,
        "readback_completed": bool(action.readback_completed_at),
    }
    if include_playback_token:
        result["readback_completion_token"] = action.readback_completion_token
    return result


def _validate_supporting_document_ids(
    document_ids: list[str],
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Ensure proposal citations were returned by the current retrieval.

    For a real Enterprise response the current tool-context retrieval is the
    authority. When a unit caller supplies no context state, the synthetic
    catalog is the only safe local validation source. Unknown IDs are never
    silently accepted or replaced.
    """

    state = _context_state(tool_context)
    latest = state.get("plantpulse_last_retrieval", {}) if state is not None else {}
    if latest.get("retrieval_id"):
        available = {str(value) for value in latest.get("document_ids", [])}
        source = "latest_retrieval"
    else:
        available = known_document_ids()
        source = "synthetic_catalog_without_session_retrieval"

    requested = list(dict.fromkeys(str(value).strip() for value in document_ids if str(value).strip()))
    invalid = [value for value in requested if value not in available]
    return {
        "valid": not invalid,
        "requested_document_ids": requested,
        "invalid_document_ids": invalid,
        "available_document_ids": sorted(available),
        "validation_source": source,
    }


def _validate_work_order_intent(
    *,
    request_text: str,
    issue_description: str,
    recommended_inspection: str,
) -> dict[str, Any]:
    """Reject proposals built from an uncertain or implicit request."""

    normalized_request = re.sub(r"\s+", " ", request_text.lower()).strip()
    explicit_request = bool(
        re.search(
            r"(?:work\s*order|maintenance\s*order|वर्क\s*ऑर्डर).{0,40}"
            r"(?:create|make|prepare|raise|open|bana|banao|कर|बना|बनाओ)",
            normalized_request,
            re.IGNORECASE,
        )
        or re.search(
            r"(?:create|make|prepare|raise|open|bana|banao|कर|बना|बनाओ).{0,40}"
            r"(?:work\s*order|maintenance\s*order|वर्क\s*ऑर्डर)",
            normalized_request,
            re.IGNORECASE,
        )
    )
    if not explicit_request:
        return {
            "valid": False,
            "status": "WORK_ORDER_REQUEST_CLARIFICATION_REQUIRED",
            "message": "Ask whether the technician explicitly wants a maintenance work order created.",
        }

    issue_tokens = re.findall(r"[a-z0-9\u0900-\u097f-]+", issue_description.lower())
    issue_fillers = {"the", "and", "with", "this", "that", "issue", "problem", "job", "in", "que", "so"}
    meaningful_issue_tokens = [token for token in issue_tokens if len(token) >= 4 and token not in issue_fillers]
    known_fault_terms = {
        "compressor", "pressure", "drop", "leak", "vibration", "filter", "sensor",
        "alarm", "temperature", "noise", "restriction", "fault", "failure",
        "कंप्रेसर", "दबाव", "लीक", "वाइब्रेशन", "फिल्टर", "सेंसर",
    }
    if len(meaningful_issue_tokens) < 2 or not any(
        token in known_fault_terms for token in meaningful_issue_tokens
    ):
        return {
            "valid": False,
            "status": "FAULT_CLARIFICATION_REQUIRED",
            "message": "Ask the technician to repeat the equipment fault clearly before preparing the work order.",
        }

    action_tokens = re.findall(r"[a-z0-9\u0900-\u097f-]+", recommended_inspection.lower())
    action_terms = {
        "inspect", "inspection", "check", "maintenance", "diagnose", "diagnostic",
        "verify", "evaluate", "जांच", "निरीक्षण", "मेंटेनेंस",
    }
    if not meaningful_issue_tokens or not any(token in action_terms for token in action_tokens):
        return {
            "valid": False,
            "status": "ACTION_CLARIFICATION_REQUIRED",
            "message": "Ask the technician to clarify the proposed maintenance action before preparing the work order.",
        }
    return {"valid": True, "status": "VALID"}


def search_maintenance_knowledge(
    query: str,
    equipment_id: str = "",
    production_line: str = "",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Search maintenance knowledge and return citation metadata.

    Gemini Enterprise is used only when explicitly configured with an app ID;
    otherwise this returns the clearly labeled local synthetic fallback.
    """

    started_at = _timestamp()
    started = time.perf_counter()
    provider_error = ""
    provider = os.getenv("PLANTPULSE_RETRIEVAL_PROVIDER", "local").lower()
    enterprise_response: dict[str, Any] | None = None
    if provider in {"enterprise", "enterprise_streamassist"}:
        protection = get_demo_protection()
        if protection.required and not protection.consume_enterprise_retrieval(
            getattr(getattr(tool_context, "session", None), "id", "")
        ):
            provider_error = "The Enterprise retrieval allowance for this demo is exhausted."
        else:
            try:
                enterprise_response = search_enterprise(
                    query,
                    equipment_id=equipment_id,
                    production_line=production_line,
                )
            except EnterpriseSearchUnavailable as error:
                provider_error = str(error)
                logger.warning(
                    "enterprise_retrieval_failed provider=%s session_id=%s "
                    "error_type=%s error=%s",
                    provider,
                    getattr(getattr(tool_context, "session", None), "id", ""),
                    type(error).__name__,
                    str(error)[:500],
                )
            except Exception as error:  # pragma: no cover - provider/network dependent
                provider_error = f"{type(error).__name__}: {str(error)[:300]}"
                logger.warning(
                    "enterprise_retrieval_failed provider=%s session_id=%s "
                    "error_type=%s error=%s",
                    provider,
                    getattr(getattr(tool_context, "session", None), "id", ""),
                    type(error).__name__,
                    str(error)[:500],
                )
    elif provider in {"enterprise_search", "discovery_engine_search"}:
        protection = get_demo_protection()
        if protection.required and not protection.consume_enterprise_retrieval(
            getattr(getattr(tool_context, "session", None), "id", "")
        ):
            provider_error = "The Enterprise retrieval allowance for this demo is exhausted."
        else:
            try:
                enterprise_response = search_discovery_engine(
                    query,
                    equipment_id=equipment_id,
                    production_line=production_line,
                )
            except EnterpriseSearchUnavailable as error:
                provider_error = str(error)
                logger.warning(
                    "enterprise_retrieval_failed provider=%s session_id=%s "
                    "error_type=%s error=%s",
                    provider,
                    getattr(getattr(tool_context, "session", None), "id", ""),
                    type(error).__name__,
                    str(error)[:500],
                )
            except Exception as error:  # pragma: no cover - provider/network dependent
                provider_error = f"{type(error).__name__}: {str(error)[:300]}"
                logger.warning(
                    "enterprise_retrieval_failed provider=%s session_id=%s "
                    "error_type=%s error=%s",
                    provider,
                    getattr(getattr(tool_context, "session", None), "id", ""),
                    type(error).__name__,
                    str(error)[:500],
                )

    if enterprise_response is not None:
        retrieval_mode = enterprise_response["retrieval_mode"]
        grounding_status = enterprise_response["grounding_status"]
        retrieval_provider = enterprise_response["retrieval_provider"]
        result_dicts = enterprise_response["results"]
        extra = {
            "enterprise_answer_text": enterprise_response.get("answer_text", ""),
            "enterprise_latency_breakdown_ms": enterprise_response.get(
                "latency_breakdown_ms", {}
            ),
            "enterprise_serving_config": enterprise_response.get("serving_config", ""),
            "enterprise_raw_response_metadata": enterprise_response.get(
                "raw_response_metadata", {}
            ),
        }
    else:
        local_results = search_synthetic_knowledge(
            query,
            equipment_id=equipment_id or None,
            production_line=production_line or None,
        )
        retrieval_mode = RETRIEVAL_MODE
        grounding_status = "LOCAL_SYNTHETIC_FALLBACK_ONLY"
        retrieval_provider = "LOCAL_SYNTHETIC"
        result_dicts = [result.as_dict() for result in local_results]
        extra = {}

    completed_at = _timestamp()
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    retrieval_id = uuid4().hex
    document_ids = [str(result.get("document_id", "")) for result in result_dicts if result.get("document_id")]

    state = _context_state(tool_context)
    session_id = getattr(getattr(tool_context, "session", None), "id", "")
    if state is not None and session_id:
        state["plantpulse_last_retrieval"] = {
            "retrieval_id": retrieval_id,
            "document_ids": document_ids,
            "results": result_dicts,
            "retrieval_provider": retrieval_provider,
        }
        _retrieval_database.initialize()
        _retrieval_database.record_retrieval(
            retrieval_id=retrieval_id,
            session_id=session_id,
            query=query,
            equipment_id=equipment_id,
            production_line=production_line,
            retrieval_provider=retrieval_provider,
            retrieval_mode=retrieval_mode,
            grounding_status=grounding_status,
            document_ids=document_ids,
            results=result_dicts,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=duration_ms,
        )

    response: dict[str, Any] = {
        "retrieval_id": retrieval_id,
        "retrieval_provider": retrieval_provider,
        "retrieval_mode": retrieval_mode,
        "grounding_status": grounding_status,
        "retrieval_duration_ms": duration_ms,
        "results": result_dicts,
        "message": (
            "These are synthetic local documents. Do not describe them as "
            "Gemini Enterprise results or real industrial instructions."
            if retrieval_provider == "LOCAL_SYNTHETIC"
            else (
                "These results came from the configured Gemini Enterprise "
                "StreamAssist app."
                if result_dicts
                else "Gemini Enterprise responded without usable source citations; "
                "no local results were substituted."
            )
        ),
    }
    if provider_error:
        response["provider_error"] = provider_error
        response["fallback_reason"] = "ENTERPRISE_UNAVAILABLE_LOCAL_FALLBACK"
    response.update(extra)
    return response


def prepare_work_order(
    equipment_id: str,
    production_line: str,
    issue_description: str,
    recommended_inspection: str,
    priority: str,
    tool_context: ToolContext,
    supporting_document_ids: list[str] | None = None,
    work_order_request_text: str = "",
) -> dict[str, Any]:
    """Create a pending proposal; this never creates a work-order record."""

    equipment_check = validate_equipment_identifier(equipment_id, production_line)
    if not equipment_check["valid"]:
        return {
            "status": "EQUIPMENT_CLARIFICATION_REQUIRED",
            "confirmation_required": False,
            "message": (
                "The equipment identifier is not present in the available "
                "maintenance metadata. Ask the technician to clarify it before "
                "preparing a work order."
            ),
            "validation": equipment_check,
        }

    intent_validation = _validate_work_order_intent(
        request_text=work_order_request_text,
        issue_description=issue_description,
        recommended_inspection=recommended_inspection,
    )
    if not intent_validation["valid"]:
        return {
            "status": intent_validation["status"],
            "confirmation_required": False,
            "message": intent_validation["message"],
            "intent_validation": intent_validation,
        }

    if not supporting_document_ids:
        state = _context_state(tool_context)
        last_retrieval = state.get("plantpulse_last_retrieval", {}) if state is not None else {}
        supporting_document_ids = list(last_retrieval.get("document_ids", []))

    citation_validation = _validate_supporting_document_ids(
        list(supporting_document_ids or []),
        tool_context,
    )
    if not citation_validation["valid"]:
        return {
            "status": "CITATION_VALIDATION_REQUIRED",
            "confirmation_required": False,
            "message": (
                "The proposed citation was not returned by the current retrieval. "
                "Retrieve the maintenance knowledge again before preparing the work order."
            ),
            "citation_validation": citation_validation,
            "intent_validation": intent_validation,
        }

    try:
        action = get_work_order_service().prepare_proposal(
            session_id=_session_id(tool_context),
            equipment_id=equipment_id,
            production_line=production_line,
            issue_description=issue_description,
            recommended_inspection=recommended_inspection,
            priority=priority.lower(),
            supporting_document_ids=supporting_document_ids or [],
        )
        return {
            "status": "PENDING_CONFIRMATION",
            "confirmation_required": True,
            "action": _pending_action_dict(action),
            "citation_validation": citation_validation,
            "next_step": (
                "Call begin_work_order_readback, speak the returned read-back "
                "completely, and wait for playback completion before asking for confirmation."
            ),
        }
    except ValueError as error:
        return {"status": "error", "message": str(error)}


def begin_work_order_readback(
    pending_action_id: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Start the required read-back and return the exact text to speak."""

    try:
        service = get_work_order_service()
        action = service.begin_readback(
            pending_action_id,
            session_id=_session_id(tool_context),
        )
        readback_text = (
            f"Work order proposal: equipment {action.equipment_id} on {action.production_line}. "
            f"Issue: {action.issue_description}. "
            f"Proposed action: {action.recommended_inspection}. "
            f"Priority: {action.priority}. "
            "Kya aap is work order ko confirm karte hain?"
        )
        return {
            "status": "READBACK_IN_PROGRESS",
            "pending_action_id": action.pending_action_id,
            "readback_text": readback_text,
            "required_playback_signal": "client_audio_queue_drained",
            "message": (
                "Speak the complete readback exactly once. The server will not "
                "accept confirmation until the client reports playback completion."
            ),
        }
    except (PendingActionNotFound, SessionMismatch, InvalidTransition) as error:
        return {"status": "error", "message": str(error)}
    except Exception as error:  # pragma: no cover - provider/storage dependent
        logger.exception(
            "work_order_readback_start_failed pending_action_id=%s session_id=%s "
            "error_type=%s",
            pending_action_id,
            _session_id(tool_context),
            type(error).__name__,
        )
        return {
            "status": "error",
            "message": (
                "The server could not start the spoken read-back. Do not ask for "
                "confirmation; the work order remains unexecutable."
            ),
        }


def confirm_work_order(
    pending_action_id: str,
    confirmation_text: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Execute only after the server has recorded completed read-back playback."""

    try:
        result = get_work_order_service().confirm_and_execute(
            pending_action_id,
            session_id=_session_id(tool_context),
            confirmation_text=confirmation_text,
        )
        return {
            "status": result.status,
            "pending_action_id": result.pending_action_id,
            "work_order_id": result.work_order_id,
            "work_order_number": result.work_order_number,
            "message": f"Persisted work order {result.work_order_number}.",
        }
    except ConfirmationRejected as error:
        return {
            "status": "NOT_EXECUTED",
            "decision": error.decision.value,
            "message": str(error),
        }
    except (PendingActionNotFound, SessionMismatch, InvalidTransition) as error:
        return {"status": "NOT_EXECUTED", "message": str(error)}


def cancel_work_order(
    pending_action_id: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Cancel a pending proposal without creating a work order."""

    try:
        action = get_work_order_service().cancel(
            pending_action_id,
            session_id=_session_id(tool_context),
        )
        return {"status": action.state.value, "pending_action_id": action.pending_action_id}
    except (PendingActionNotFound, SessionMismatch, InvalidTransition) as error:
        return {"status": "error", "message": str(error)}


def complete_readback_after_playback(
    pending_action_id: str,
    session_id: str,
    readback_text: str,
    playback_token: str,
) -> dict[str, Any]:
    """Internal HTTP-boundary helper called only by the custom client."""

    try:
        action = get_work_order_service().complete_readback_after_playback(
            pending_action_id,
            session_id=session_id,
            readback_text=readback_text,
            playback_token=playback_token,
        )
        return {"status": action.state.value, "action": _pending_action_dict(action)}
    except (PendingActionNotFound, SessionMismatch, InvalidReadback, InvalidTransition) as error:
        return {"status": "NOT_COMPLETED", "message": str(error)}


def invalidate_readback_after_interrupt(pending_action_id: str, session_id: str) -> dict[str, Any]:
    """Internal HTTP-boundary helper called when playback is interrupted."""

    try:
        action = get_work_order_service().invalidate_readback(
            pending_action_id,
            session_id=session_id,
        )
        return {"status": action.state.value, "action": _pending_action_dict(action)}
    except (PendingActionNotFound, SessionMismatch, InvalidTransition) as error:
        return {"status": "NOT_RESET", "message": str(error)}
