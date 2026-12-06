"""Optional Gemini Enterprise StreamAssist adapter.

The adapter is intentionally disabled until a Gemini Enterprise app, license,
and data store are configured. It uses the official
``google-cloud-discoveryengine`` AssistantServiceClient when that dependency
is installed. The local synthetic search remains the explicit fallback.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any


class EnterpriseSearchUnavailable(RuntimeError):
    """Raised when Gemini Enterprise is not configured for this prototype."""


_SYNTHETIC_DATASET = (
    Path(__file__).resolve().parents[3] / "knowledge" / "synthetic_documents.json"
)
_PROVIDER = "GEMINI_ENTERPRISE_STREAMASSIST"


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


def _synthetic_catalog() -> dict[str, dict[str, Any]]:
    """Return metadata keyed by exact source references in the uploaded set.

    Enterprise remains the authority for whether a citation was returned. This
    local catalog only restores fields that were present in a prepared source
    document but omitted from a citation response; it never creates a result.
    """

    try:
        payload = json.loads(_SYNTHETIC_DATASET.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        str(document.get("source_reference")): document
        for document in payload.get("documents", [])
        if document.get("source_reference")
    }


def _first(mapping: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = mapping.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _document_id_from_resource(value: str) -> str:
    """Extract a document ID from a returned document resource name."""

    if not value:
        return ""
    candidate = value.rstrip("/").rsplit("/", 1)[-1]
    return candidate if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", candidate) else ""


def _result(
    *,
    document_id: str = "",
    title: str = "",
    reference: str = "",
    excerpt: str = "",
    catalog: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Build one result from source fields returned by Enterprise."""

    source = catalog or {}
    returned = metadata or {}

    def field(name: str, fallback: str = "") -> str:
        value = returned.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
        return str(source.get(name, fallback))

    return {
        "document_id": document_id or field("document_id"),
        "title": title or field("title"),
        "version": field("version"),
        "approval_status": field("approval_status"),
        "equipment_id": field("equipment_id"),
        "production_line": field("production_line"),
        "document_type": field("document_type"),
        "relevant_section": field(
            "relevant_section",
            ", ".join(str(value) for value in source.get("sections", [])),
        ),
        "supporting_excerpt": excerpt or field("content"),
        "source_reference": reference or field("source_reference"),
        "retrieval_mode": _PROVIDER,
    }


def _structured_document_payload(document: Any) -> dict[str, Any]:
    """Read a SearchResult document without assuming one storage encoding."""

    payload = dict(document) if isinstance(document, dict) else _message_dict(document)
    json_data = payload.get("jsonData", "")
    if json_data:
        try:
            decoded = json.loads(json_data)
            if isinstance(decoded, dict):
                payload.update(decoded)
        except json.JSONDecodeError:
            pass
    struct_data = payload.get("structData")
    if isinstance(struct_data, dict):
        payload.update(struct_data)
    return payload


def _search_result_to_citation(
    search_result: Any,
    catalog_by_id: dict[str, dict[str, Any]],
    raw_payload: dict[str, Any] | None = None,
) -> dict[str, str] | None:
    raw = raw_payload or _message_dict(search_result)
    if not raw:
        raw = {
            "id": str(getattr(search_result, "id", "") or ""),
            "document": _message_dict(getattr(search_result, "document", None)),
        }
    payload = _structured_document_payload(raw.get("document", {}))
    result_id = str(raw.get("id") or getattr(search_result, "id", "") or "")
    document_id = str(payload.get("document_id") or payload.get("id") or result_id)
    if not document_id:
        return None
    source = catalog_by_id.get(document_id, {})
    metadata = {
        "document_id": document_id,
        "title": payload.get("title", ""),
        "version": payload.get("version", ""),
        "approval_status": payload.get("approval_status", ""),
        "equipment_id": payload.get("equipment_id", ""),
        "production_line": payload.get("production_line", ""),
        "document_type": payload.get("document_type", ""),
        "relevant_section": payload.get("relevant_section", ""),
        "source_reference": payload.get("source_reference") or payload.get("uri", ""),
        "content": payload.get("content", ""),
    }
    return _result(
        document_id=document_id,
        title=str(metadata["title"]),
        reference=str(metadata["source_reference"]),
        excerpt=str(metadata["content"]),
        catalog=source,
        metadata=metadata,
    )


def search_discovery_engine(
    query: str,
    *,
    equipment_id: str = "",
    production_line: str = "",
) -> dict[str, Any]:
    """Search the provisioned Enterprise app's default search serving config.

    This is direct document retrieval through the official Discovery Engine
    Search API, not StreamAssist. It returns only document fields that the
    Search API returned and is intentionally opt-in via the provider setting.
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
            "Install google-cloud-discoveryengine before enabling direct Enterprise search."
        ) from error

    client_options = (
        ClientOptions(api_endpoint=f"{configuration['location']}-discoveryengine.googleapis.com")
        if configuration["location"] != "global"
        else None
    )
    client = discoveryengine.SearchServiceClient(client_options=client_options)
    query_parts = [query.strip()]
    if equipment_id.strip():
        query_parts.append(f"equipment {equipment_id.strip()}")
    if production_line.strip():
        query_parts.append(f"production line {production_line.strip()}")
    serving_config = (
        f"projects/{configuration['project']}/locations/{configuration['location']}"
        f"/collections/default_collection/engines/{configuration['app_id']}"
        "/servingConfigs/default_search"
    )
    request = discoveryengine.SearchRequest(
        serving_config=serving_config,
        query="; ".join(part for part in query_parts if part),
        page_size=5,
    )
    started = time.perf_counter()
    pager = client.search(request=request)
    search_response_received_ms = round((time.perf_counter() - started) * 1000, 2)
    first_page = next(pager.pages, None)
    first_page_received_ms = round((time.perf_counter() - started) * 1000, 2)
    raw_results: list[dict[str, Any]] = []
    raw_parse_errors: list[dict[str, str]] = []
    if first_page is not None:
        for item in first_page.results:
            try:
                raw_item = _message_dict(item)
                if not raw_item:
                    raise ValueError("SearchResult converted to an empty protobuf payload")
                raw_results.append(raw_item)
            except Exception as error:
                raw_parse_errors.append(
                    {
                        "result_id": str(getattr(item, "id", "")),
                        "error_type": type(error).__name__,
                        "error": str(error),
                    }
                )
    raw_capture_ms = round((time.perf_counter() - started) * 1000, 2)

    dataset = _synthetic_catalog()
    catalog_by_id = {
        str(document.get("document_id")): document
        for document in dataset.values()
        if document.get("document_id")
    }
    results: list[dict[str, str]] = []
    result_parse_errors: list[dict[str, str]] = []
    for raw_item in raw_results:
        try:
            citation = _search_result_to_citation(
                raw_item,
                catalog_by_id,
                raw_payload=raw_item,
            )
            if citation:
                results.append(citation)
        except Exception as error:
            result_parse_errors.append(
                {
                    "result_id": str(raw_item.get("id", "")),
                    "error_type": type(error).__name__,
                    "error": str(error),
                }
            )
    parse_completed_ms = round((time.perf_counter() - started) * 1000, 2)
    duration_ms = parse_completed_ms

    deduplicated: dict[tuple[str, str], dict[str, str]] = {}
    for result in results:
        deduplicated[(result["document_id"], result["version"])] = result
    final_results = list(deduplicated.values())
    return {
        "retrieval_provider": "GEMINI_ENTERPRISE_DISCOVERY_ENGINE_SEARCH",
        "retrieval_mode": "GEMINI_ENTERPRISE_DISCOVERY_ENGINE_SEARCH",
        "grounding_status": (
            "GEMINI_ENTERPRISE"
            if final_results
            else "GEMINI_ENTERPRISE_RESULTS_UNAVAILABLE"
        ),
        "results": final_results,
        "retrieval_duration_ms": duration_ms,
        "response_count": len(raw_results),
        "serving_config": serving_config,
        "raw_response_metadata": {
            "search_response_received_ms": search_response_received_ms,
            "first_page_received_ms": first_page_received_ms if first_page is not None else None,
            "raw_capture_completed_ms": raw_capture_ms,
            "parse_completed_ms": parse_completed_ms,
            "raw_result_count": len(raw_results),
            "raw_results": raw_results,
            "raw_parse_errors": raw_parse_errors,
            "result_parse_errors": result_parse_errors,
        },
    }


def _citation_results(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Extract current and legacy citation fields returned by StreamAssist.

    Current v1 responses expose URL/title citations in ``citationMetadata``
    and grounded passages in ``textGroundingMetadata.references``. A legacy
    direct ``citations`` shape is retained for recorded fixtures.
    """

    results: list[dict[str, str]] = []
    catalog_by_reference = _synthetic_catalog()
    answer = payload.get("answer", {})
    for reply in answer.get("replies", []):
        grounded = reply.get("groundedContent", {}) or {}
        citation_metadata = grounded.get("citationMetadata", {}) or {}
        citations = list(citation_metadata.get("citations", []) or [])
        citations.extend(grounded.get("citations", []) or [])
        for citation in citations:
            reference = _first(citation, "uri", "url", "sourceReference")
            catalog = catalog_by_reference.get(reference, {})
            document_id = _first(citation, "documentId", "document_id", "id")
            if not document_id:
                document_id = _document_id_from_resource(_first(citation, "document"))
            results.append(
                _result(
                    document_id=document_id,
                    title=_first(citation, "title"),
                    reference=reference,
                    excerpt=_first(citation, "text", "snippet"),
                    catalog=catalog,
                )
            )

        text_grounding = grounded.get("textGroundingMetadata", {}) or {}
        for reference_item in text_grounding.get("references", []) or []:
            metadata = reference_item.get("documentMetadata", {}) or {}
            reference = _first(metadata, "uri", "document")
            catalog = catalog_by_reference.get(reference, {})
            document_id = _first(reference_item, "documentId", "document_id", "id")
            if not document_id:
                document_id = _document_id_from_resource(_first(metadata, "document"))
            results.append(
                _result(
                    document_id=document_id,
                    title=_first(metadata, "title"),
                    reference=reference,
                    excerpt=_first(reference_item, "content", "text"),
                    catalog=catalog,
                )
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
    request_started = time.perf_counter()
    first_response_ms: float | None = None
    first_content_ms: float | None = None
    first_citation_ms: float | None = None
    payloads: list[dict[str, Any]] = []
    for response in client.stream_assist(request=request):
        elapsed_ms = round((time.perf_counter() - request_started) * 1000, 2)
        if first_response_ms is None:
            first_response_ms = elapsed_ms
        payload = _message_dict(response)
        payloads.append(payload)
        for reply in payload.get("answer", {}).get("replies", []) or []:
            grounded = reply.get("groundedContent", {}) or {}
            content = grounded.get("content", {}) or {}
            if content.get("text") and first_content_ms is None:
                first_content_ms = elapsed_ms
        if first_citation_ms is None and _citation_results(payload):
            first_citation_ms = elapsed_ms

    total_ms = round((time.perf_counter() - request_started) * 1000, 2)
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
    final_results = list(deduplicated.values())
    return {
        "retrieval_provider": _PROVIDER,
        "retrieval_mode": _PROVIDER,
        "grounding_status": (
            "GEMINI_ENTERPRISE"
            if final_results
            else "GEMINI_ENTERPRISE_CITATIONS_UNAVAILABLE"
        ),
        "results": final_results,
        "answer_text": "".join(answer_fragments),
        "response_count": len(payloads),
        "latency_breakdown_ms": {
            "request_initiation_to_first_stream_response": first_response_ms,
            "request_initiation_to_first_meaningful_content": first_content_ms,
            "request_initiation_to_first_usable_citation": first_citation_ms,
            "request_initiation_to_final_stream_response": total_ms if payloads else None,
            "total_request_duration": total_ms,
        },
    }
