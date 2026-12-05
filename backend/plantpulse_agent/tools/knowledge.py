"""Clearly labeled local retrieval fallback for synthetic demo documents.

This is not Gemini Enterprise. It is a deterministic lexical adapter used to
keep local development and citation rendering moving until a Gemini Enterprise
app/data store is available and authorized.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DATASET_PATH = Path(__file__).resolve().parents[3] / "knowledge" / "synthetic_documents.json"
RETRIEVAL_MODE = "LOCAL_SYNTHETIC_FALLBACK_NOT_GEMINI_ENTERPRISE"

_ALIASES = {
    "line 3": {"line", "line-3", "line3", "l3"},
    "compressor": {"compressor", "comp"},
    "pressure": {"pressure", "pressure-drop", "drop", "dabav"},
    "safety": {"safety", "safe", "suraksha", "escalate", "escalation"},
    "history": {"history", "historical", "pehle", "before", "incident", "ticket"},
    "shift": {"shift", "handover", "handoff", "pichli", "previous"},
    "maintenance": {"maintenance", "inspection", "inspect", "check", "sop"},
}


@dataclass(frozen=True)
class KnowledgeResult:
    document_id: str
    title: str
    version: str
    approval_status: str
    equipment_id: str
    production_line: str
    document_type: str
    relevant_section: str
    supporting_excerpt: str
    source_reference: str
    retrieval_mode: str = RETRIEVAL_MODE

    def as_dict(self) -> dict[str, str]:
        return {
            "document_id": self.document_id,
            "title": self.title,
            "version": self.version,
            "approval_status": self.approval_status,
            "equipment_id": self.equipment_id,
            "production_line": self.production_line,
            "document_type": self.document_type,
            "relevant_section": self.relevant_section,
            "supporting_excerpt": self.supporting_excerpt,
            "source_reference": self.source_reference,
            "retrieval_mode": self.retrieval_mode,
        }


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9-]+", value.lower()))


def _load_documents(path: Path = DATASET_PATH) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not payload.get("dataset_label", "").startswith("SYNTHETIC DEMONSTRATION DATA"):
        raise ValueError("The local dataset must remain explicitly synthetic.")
    return payload["documents"]


def equipment_metadata(path: Path = DATASET_PATH) -> dict[str, dict[str, object]]:
    """Return equipment identifiers and their known production lines."""

    metadata: dict[str, dict[str, object]] = {}
    for document in _load_documents(path):
        equipment_id = str(document["equipment_id"])
        item = metadata.setdefault(
            equipment_id,
            {"equipment_id": equipment_id, "production_lines": set(), "document_ids": []},
        )
        item["production_lines"].add(str(document["production_line"]))
        item["document_ids"].append(str(document["document_id"]))
    return metadata


def known_document_ids(path: Path = DATASET_PATH) -> set[str]:
    """Return IDs from the explicitly synthetic local catalog."""

    return {str(document["document_id"]) for document in _load_documents(path)}


def validate_equipment_identifier(
    equipment_id: str,
    production_line: str,
    path: Path = DATASET_PATH,
) -> dict[str, object]:
    """Validate an equipment/line pair against the available demo metadata."""

    normalized_id = equipment_id.strip().upper()
    normalized_line = production_line.strip().upper().replace(" ", "-")
    metadata = equipment_metadata(path)
    equipment = metadata.get(normalized_id)
    if equipment is None:
        return {
            "valid": False,
            "reason": "UNKNOWN_EQUIPMENT",
            "equipment_id": equipment_id,
            "known_equipment_ids": sorted(metadata),
        }
    known_lines = {
        str(line).upper().replace(" ", "-") for line in equipment["production_lines"]
    }
    if normalized_line not in known_lines:
        return {
            "valid": False,
            "reason": "EQUIPMENT_LINE_CONFLICT",
            "equipment_id": equipment_id,
            "known_equipment_id": normalized_id,
            "requested_production_line": production_line,
            "known_production_lines": sorted(known_lines),
        }
    return {
        "valid": True,
        "equipment_id": normalized_id,
        "production_line": production_line,
        "document_ids": list(equipment["document_ids"]),
    }


def search_synthetic_knowledge(
    query: str,
    equipment_id: str | None = None,
    production_line: str | None = None,
    limit: int = 5,
    path: Path = DATASET_PATH,
) -> list[KnowledgeResult]:
    """Return ranked local results; never label them as Gemini Enterprise."""

    if not query.strip():
        return []
    query_tokens = _tokens(query)
    requested_equipment = (equipment_id or "").lower()
    requested_line = (production_line or "").lower().replace("_", "-")

    ranked: list[tuple[int, int, dict[str, Any]]] = []
    for document in _load_documents(path):
        searchable = " ".join(
            [
                document["title"],
                document["content"],
                document["document_type"],
                document["equipment_id"],
                document["production_line"],
                " ".join(document.get("sections", [])),
            ]
        )
        document_tokens = _tokens(searchable)
        score = len(query_tokens & document_tokens)

        for concept, aliases in _ALIASES.items():
            if query_tokens & aliases and concept in searchable.lower():
                score += 2
        if requested_equipment and document["equipment_id"].lower() == requested_equipment:
            score += 5
        if requested_line and document["production_line"].lower() == requested_line:
            score += 4
        if score:
            # Approved safety/SOP material precedes historical and informal records.
            precedence = {
                "safety_procedure": 0,
                "safety_critical_sop": 1,
                "equipment_manual": 2,
                "preventive_maintenance": 3,
                "historical_maintenance_ticket": 4,
                "shift_handover": 5,
            }.get(document["document_type"], 9)
            ranked.append((score, -precedence, document))

    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    results: list[KnowledgeResult] = []
    for _, _, document in ranked[: max(1, limit)]:
        results.append(
            KnowledgeResult(
                document_id=document["document_id"],
                title=document["title"],
                version=document["version"],
                approval_status=document["approval_status"],
                equipment_id=document["equipment_id"],
                production_line=document["production_line"],
                document_type=document["document_type"],
                relevant_section=document["sections"][0],
                supporting_excerpt=document["content"],
                source_reference=document["source_reference"],
            )
        )
    return results
