# Gemini Enterprise integration record

Status: 2026-12-06, Asia/Kolkata

## Provisioned resources

- Project: `plantpulse-hackathon`
- Location: `global`
- Data store: `plantpulse-maintenance-knowledge`
- Data store display name: `PlantPulse Maintenance Knowledge`
- Application / engine ID: `plantpulse`
- Application display name: `PlantPulse`
- Indexed documents: 7
- Import result: 7 succeeded, 0 failed

The seven imported records retain the stable IDs and source metadata from
`knowledge/synthetic_documents.json`. No additional maintenance information
was added. The data store uses structured JSON documents with `NO_CONTENT`;
the uploaded JSON includes the original content and source reference.

## Bounded retrieval smoke tests

One approved, read-only StreamAssist call was made after indexing for the Line
3 compressor pressure-drop question. The request reached the provisioned
application and returned a response from the actual provider:

- API/adapter response: successful
- Provider: `GEMINI_ENTERPRISE_STREAMASSIST`
- Grounding status: `GEMINI_ENTERPRISE`
- Stream responses: 28
- Answer text: 2,566 characters
- Observed retrieval latency: 56,749.97 ms
- Parsed citation results before the parser fix: 0

The first response exposed an adapter-schema defect: the adapter previously
read a legacy direct `citations` field. The installed official client exposes
current citations in `citationMetadata.citations` and supporting passages in
`textGroundingMetadata.references`; offline regression fixtures cover both.

A second approved request was then made with the corrected parser for a
focused Line 3 compressor pressure-drop query:

- API/adapter response: successful
- Provider: `GEMINI_ENTERPRISE_STREAMASSIST`
- Grounding status: `GEMINI_ENTERPRISE_CITATIONS_UNAVAILABLE`
- Stream responses: 30
- Answer text: 3,495 characters
- First stream response: 48,367.55 ms
- First meaningful content: 48,367.55 ms
- First usable citation: not measured; no citation was returned
- Final stream response: 50,394.33 ms
- Total request duration: 50,394.33 ms
- Parsed citation results: 0

The corrected parser therefore works against the current documented response
shapes in offline tests, but actual Enterprise citation validation still did
not pass: this request returned no source IDs, versions, passages, or
equipment metadata to validate. The raw response was not persisted, so the
exact reason the app produced an ungrounded answer cannot be distinguished
between app/data-source grounding behavior and a response-level omission from
this run. No local results were substituted.

The runtime default is now `PLANTPULSE_RETRIEVAL_PROVIDER=enterprise_search`,
shown in the UI as **Gemini Enterprise Search** after a retrieval event. Local
synthetic retrieval remains the explicitly labeled fallback. Work-order
provenance validation still requires document IDs from the active retrieval.

## Configuration and safeguards

The local environment contains the non-secret project, global location, and
`plantpulse` app ID. The provider is direct Enterprise Search. Switching back
to local retrieval remains an explicit fallback decision. ADC is used by the
official client; no key or service account JSON is stored in the repository.

The existing SQLite work-order confirmation state machine, provenance checks,
idempotency, and historical work orders are unchanged. A StreamAssist answer
cannot create a work order without the same server-side read-back and explicit
confirmation safeguards used by local retrieval.

## Remaining access checks

The read-only user-license listing was empty, so the signed-in ADC account's
Gemini Enterprise license assignment still needs confirmation. Project IAM
caller permissions were not fully testable because the Cloud Resource Manager
API is disabled; it was not enabled automatically. If a future live call is
denied, verify the account's license in **Google Cloud Console → Gemini
Enterprise → Manage users → global** and have an administrator grant only the
documented Discovery Engine assistant/search permissions needed by the app.

The subscription currently reports `autoRenew: true`. It was not changed.
Changing renewal settings requires an explicit owner decision because it
changes future billing behavior.

## Latency finding

The adapter now iterates the streaming response and records each boundary, but
its function-tool contract still returns only after the complete stream. The
second request confirms that useful answer text also arrived only after about
48 seconds, and no citation arrived earlier. The official API documents
incremental answer fragments and terminal stream state, but does not provide a
separate guaranteed early grounded-citation response. A direct
`servingConfigs.search` is the active direct-document retrieval contract for
the existing app/data store. StreamAssist remains separately documented and
was not substituted with fabricated citations.

## Direct Search API validation

Read-only inspection confirmed that the existing `plantpulse` engine and
`plantpulse-maintenance-knowledge` data store expose the same
`default_search` serving configuration. The data store reports schema ID
`default_schema`, search solution type, and `NO_CONTENT`; the app is connected
to the data store and no serving configuration was created.

One additional authorized bounded `SearchServiceClient.search()` request was
issued against the existing engine serving configuration using the corrected
raw-response capture and proto-plus parser.

- Provider: `GEMINI_ENTERPRISE_DISCOVERY_ENGINE_SEARCH`
- Serving config: `engines/plantpulse/servingConfigs/default_search`
- Raw result count: 5
- Parsed result count: 5
- Retrieval latency: 5,161.76 ms
- Raw response capture completed: 5,160.18 ms
- Parse errors: 0

Every returned result matched the original synthetic catalog exactly by
document ID, title, version, full content, and `synthetic://` source reference.
All five results were relevant to `COMP-L3-01` on `LINE-3`. The returned IDs
were:

- `SOP-COMP-001` v2.0 — Compressor Pressure-Drop Troubleshooting SOP
- `HIST-2026-014` v1.0 — Historical Line 3 Compressor Pressure-Drop Incident
- `PM-COMP-002` v1.1 — Compressor Preventive Maintenance Checklist
- `SOP-SAFETY-001` v1.4 — Compressor Safety and Escalation Procedure
- `HIST-2026-018` v1.0 — Historical Compressor Filter Restriction Record

Both returned safety documents matched their original safety text exactly.
The adapter now uses the supported proto-plus conversion path, preserves only
returned structured document fields, and is enabled as the primary runtime
provider. Local synthetic retrieval remains the explicitly labeled fallback
when Enterprise Search is unavailable.

The returned `content` fields were exact matches to the originals:

1. `SOP-COMP-001`: “Synthetic demonstration SOP. For a reported pressure drop,
   record the line, equipment identifier, displayed indication, active alarm,
   and time observed. Request a qualified maintenance inspection through the
   approved work-order process. Stop and escalate if the safety procedure
   applies, if the indication is unclear, or if the condition changes. This
   document does not authorize equipment intervention or provide operating
   thresholds.”
2. `HIST-2026-014`: “Synthetic demonstration maintenance record. A Line 3
   technician reported a pressure-drop indication during a shift change. The
   record shows that the team captured the alarm state and requested a
   qualified inspection. The historical record is supporting evidence only; it
   is not an instruction and does not establish a diagnosis for a new event.”
3. `PM-COMP-002`: “Synthetic demonstration checklist for scheduled compressor
   review. Record the equipment identifier, visible indicators, alarm history,
   and inspection outcome in the approved system. A preventive checklist does
   not replace the incident-specific safety procedure and does not authorize
   unscheduled intervention.”
4. `SOP-SAFETY-001`: “Synthetic demonstration safety procedure. Only qualified
   personnel may perform maintenance. Follow site isolation and permit controls
   before any physical inspection. Stop the task and contact the shift
   supervisor for an alarm, leak, unusual vibration, uncertainty, or conflicting
   instruction. Record observations in the maintenance system after the area is
   safe.”
5. `HIST-2026-018`: “Synthetic demonstration maintenance record. A prior Line
   3 compressor ticket involved a pressure-related complaint and a subsequent
   qualified inspection of the filtration path. The record must not be treated
   as proof that the current event has the same cause. Escalate when symptoms
   differ or information is incomplete.”
