# Gemini Enterprise import staging

`plantpulse_maintenance.ndjson` is a locally generated, structured JSON Lines
manifest derived from `../synthetic_documents.json`. It contains one complete
record per synthetic maintenance document and uses the original
`document_id` as the stable `id` for deterministic incremental upserts.

The seven records preserve the existing titles, versions, equipment and line
identifiers, approval labels, document types, sections, content, safety
boundaries, historical context, and synthetic source references.

The [Gemini Enterprise integration record](../../docs/gemini-enterprise-integration.md) documents the seven-record import and the direct Search verification.
