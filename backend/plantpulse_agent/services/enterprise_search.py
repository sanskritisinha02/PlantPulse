"""Optional Gemini Enterprise StreamAssist adapter.

The adapter is intentionally disabled until a Gemini Enterprise app, license,
and data store are configured. It uses the official
``google-cloud-discoveryengine`` AssistantServiceClient when that dependency
is installed. The local synthetic search remains the explicit fallback.
"""

from __future__ import annotations

import os
from typing import Any


class EnterpriseSearchUnavailable(RuntimeError):
    """Raised when Gemini Enterprise is not configured for this prototype."""


def _config() -> dict[str, str]:
    return {
        "project": os.getenv("PLANTPULSE_ENTERPRISE_PROJECT")
        or os.getenv("GOOGLE_CLOUD_PROJECT", ""),
        "location": os.getenv("PLANTPULSE_ENTERPRISE_LOCATION", "global"),
        "app_id": os.getenv("PLANTPULSE_ENTERPRISE_APP_ID", ""),
        "agent_id": os.getenv("PLANTPULSE_ENTERPRISE_AGENT_ID", ""),
    }


def is_configured() -> bool:
    configuration = _config()
    return bool(configuration["project"] and configuration["app_id"])


def _message_dict(message: Any) -> dict[str, Any]:
    try:
        from google.protobuf.json_format import MessageToDict

        protobuf_message = getattr(message, "_pb", message)
        return MessageToDict(protobuf_message, preserving_proto_field_name=False)
    except Exception:
        return {}


def _citation_results(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Extract only citation fields actually returned by StreamAssist."""

    results: list[dict[str, str]] = []
    answer = payload.get("answer", {})
    for reply in answer.get("replies", []):
        grounded = reply.get("groundedContent", {}) or {}
        for citation in grounded.get("citations", []) or []:
            document_id = str(
                citation.get("documentId")
                or citation.get("document_id")
                or citation.get("id")
                or ""
            )
            title = str(citation.get("title") or "")
            reference = str(
                citation.get("uri")
                or citation.get("url")
                or citation.get("sourceReference")
                or ""
            )
            excerpt = str(citation.get("text") or citation.get("snippet") or "")
            if document_id or title or reference or excerpt:
                results.append(
                    {
                        "document_id": document_id,
                        "title": title,
                        "version": "",
                        "approval_status": "",
                        "equipment_id": "",
                        "production_line": "",
                        "document_type": "",
                        "relevant_section": "",
                        "supporting_excerpt": excerpt,
                        "source_reference": reference,
                        "retrieval_mode": "GEMINI_ENTERPRISE_STREAMASSIST",
                    }
                )
    return results


def search_enterprise(
    query: str,
    *,
    equipment_id: str = "",
    production_line: str = "",
) -> dict[str, Any]:
    """Call StreamAssist for a configured Gemini Enterprise app.

    ``equipment_id`` and ``production_line`` are appended to the natural
    language query so the configured app can use them as retrieval context
    without inventing a separate filtering API.
    """

    configuration = _config()
    if not is_configured():
        raise EnterpriseSearchUnavailable(
            "Gemini Enterprise app configuration is incomplete; local fallback remains active."
        )
    try:
        from google.api_core.client_options import ClientOptions
        from google.cloud import discoveryengine_v1 as discoveryengine
    except ImportError as error:
        raise EnterpriseSearchUnavailable(
            "Install google-cloud-discoveryengine before enabling Gemini Enterprise retrieval."
        ) from error

    client_options = (
        ClientOptions(api_endpoint=f"{configuration['location']}-discoveryengine.googleapis.com")
        if configuration["location"] != "global"
        else None
    )
    client = discoveryengine.AssistantServiceClient(client_options=client_options)
    query_parts = [query.strip()]
    if equipment_id.strip():
        query_parts.append(f"equipment {equipment_id.strip()}")
    if production_line.strip():
        query_parts.append(f"production line {production_line.strip()}")
    request_kwargs: dict[str, Any] = {
        "name": client.assistant_path(
            project=configuration["project"],
            location=configuration["location"],
            collection="default_collection",
            engine=configuration["app_id"],
            assistant="default_assistant",
        ),
        "query": discoveryengine.Query(text="; ".join(part for part in query_parts if part)),
    }
    if configuration["agent_id"]:
        request_kwargs["agents_spec"] = discoveryengine.StreamAssistRequest.AgentsSpec(
            agent_specs=[
                discoveryengine.StreamAssistRequest.AgentsSpec.AgentSpec(
                    agent_id=configuration["agent_id"]
                )
            ]
        )

    request = discoveryengine.StreamAssistRequest(**request_kwargs)
    responses = list(client.stream_assist(request=request))
    payloads = [_message_dict(response) for response in responses]
    results: list[dict[str, str]] = []
    answer_fragments: list[str] = []
    for payload in payloads:
        results.extend(_citation_results(payload))
        for reply in payload.get("answer", {}).get("replies", []) or []:
            grounded = reply.get("groundedContent", {}) or {}
            content = grounded.get("content", {}) or {}
            text = content.get("text")
            if text:
                answer_fragments.append(str(text))

    deduplicated: dict[tuple[str, str, str], dict[str, str]] = {}
    for result in results:
        key = (result["document_id"], result["title"], result["source_reference"])
        deduplicated[key] = result
    return {
        "retrieval_provider": "GEMINI_ENTERPRISE_STREAMASSIST",
        "retrieval_mode": "GEMINI_ENTERPRISE_STREAMASSIST",
        "grounding_status": "GEMINI_ENTERPRISE",
        "results": list(deduplicated.values()),
        "answer_text": "".join(answer_fragments),
        "response_count": len(responses),
    }
