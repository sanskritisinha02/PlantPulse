"""Prepare PlantPulse's synthetic records as Gemini Enterprise JSON Lines.

The source of truth remains ``knowledge/synthetic_documents.json``. This
script only changes the container format: one complete document record per
NDJSON line, with ``id`` mapped from ``document_id`` for deterministic
upserts. It does not add, rewrite, or infer maintenance content.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


REQUIRED_FIELDS = {
    "document_id",
    "title",
    "version",
    "approval_status",
    "equipment_id",
    "production_line",
    "effective_date",
    "document_type",
    "source_type",
    "source_reference",
    "sections",
    "content",
}


def build_records(source: Path) -> list[dict[str, Any]]:
    dataset = json.loads(source.read_text(encoding="utf-8"))
    documents = dataset.get("documents")
    if not isinstance(documents, list) or not documents:
        raise ValueError("source dataset must contain a non-empty documents list")

    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for document in documents:
        if not isinstance(document, dict):
            raise ValueError("each source document must be an object")
        missing = REQUIRED_FIELDS - document.keys()
        if missing:
            raise ValueError(
                f"{document.get('document_id', '<unknown>')} is missing: "
                f"{', '.join(sorted(missing))}"
            )
        document_id = str(document["document_id"])
        if document_id in seen_ids:
            raise ValueError(f"duplicate document_id: {document_id}")
        seen_ids.add(document_id)
        if not str(document["content"]).strip():
            raise ValueError(f"empty content: {document_id}")

        # Keep every source field and add the API-friendly stable record ID.
        records.append(
            {
                "id": document_id,
                "dataset_label": dataset.get("dataset_label", ""),
                **document,
            }
        )
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source",
        type=Path,
        default=Path("knowledge/synthetic_documents.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("knowledge/gemini_enterprise/plantpulse_maintenance.ndjson"),
    )
    args = parser.parse_args()

    records = build_records(args.source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "".join(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n" for record in records),
        encoding="utf-8",
    )
    print(f"prepared {len(records)} records at {args.output}")


if __name__ == "__main__":
    main()
