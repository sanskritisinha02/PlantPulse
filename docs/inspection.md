# Phase 0 inspection

Initial inspection: 2026-12-05 (Asia/Kolkata). Host recheck: 2026-12-06.

## Local repository

The project initially contained only `AGENTS.md`. There was no `.git`
directory, `docs/` directory, Python virtual environment, frontend package, or
installed project dependency set. The requested local problem statement,
shortlisted presentation, and evaluator feedback files were therefore not
available to inspect. The project instructions supplied in `AGENTS.md` remain
the source of product context.

## Runtime checks

- Python: 3.11.9
- pip: 24.0
- Node.js: 26.10.0
- npm: 11.19.1
- Google Cloud SDK: 562.0.0 / core 2026.03.23
- `google-adk`, `google-genai`, FastAPI, Uvicorn, `python-dotenv`, and pytest
  were not installed in the system Python.

## Google Cloud checks

The initial sandbox check could not see the host gcloud account. A subsequent
read-only host check, with output redacted, verified:

- project: `plantpulse-hackathon`
- active gcloud account: present, not recorded here
- ADC token availability: present
- project billing: enabled
- enabled APIs: `aiplatform.googleapis.com`,
  `discoveryengine.googleapis.com`, and `storage.googleapis.com`

No service was enabled and no billable resource was created by this work. The
ADC quota project was not confidently verified from command output and should
be checked in the normal host shell if required.

The first read-only Discovery Engine REST request returned HTTP 403 with the
full service reason `SERVICE_DISABLED` and this message: local ADC requires a
quota project, but none was set by default. The response named
`discoveryengine.googleapis.com` and a consumer project number. This was an
ADC quota-project problem, not proof of missing Gemini Enterprise licensing.

I set `plantpulse-hackathon` as the local ADC quota project using the official
gcloud command. The same read-only list request with the quota-project header
now returns HTTP 200 and `{}`. The empty result means no engine/data-store
resource is currently discoverable through this identity; it does not prove
that a license or app exists. No resource was created or modified.

The supported StreamAssist prerequisites still require a Gemini Enterprise app
with an attached data store, an active license for the project/location, and
Discovery Engine/Gemini Enterprise IAM. Those remain unverified.

## Official integration findings

ADK's supported voice path is a bidirectional live agent driven by
`Runner.run_live()` and a per-session `LiveRequestQueue`. The official `adk web`
development UI is the fastest proof because it already implements microphone
capture, audio playback, transcripts, and barge-in. The local agent now uses
the Agent Platform model `gemini-live-2.5-flash-native-audio` with ADC and the
regional `us-central1` endpoint. The model/endpoint choice has not yet been
validated by a billable model request.

Gemini Enterprise is not the same service as Gemini Live. Current Google Cloud
documentation describes a Gemini Enterprise app connected to a data store and
programmatic retrieval through Discovery Engine's
`AssistantServiceClient.stream_assist()`. The approved provisioning created
the global `plantpulse` app and its connected
`plantpulse-maintenance-knowledge` data store, and read-only verification
found seven indexed documents. The ADC account's user-license assignment and
some caller IAM checks remain to be confirmed. Local lexical search is still
explicitly labeled as a synthetic fallback because both live responses
returned answer text without usable source citations.

## Current local implementation

- `knowledge/synthetic_documents.json`: seven synthetic, metadata-rich
  compressor documents; no document is presented as a real industrial manual.
- `plantpulse_agent.tools.knowledge`: deterministic local citation adapter,
  labeled `LOCAL_SYNTHETIC_FALLBACK_NOT_GEMINI_ENTERPRISE`.
- `plantpulse_agent.services.work_orders`: SQLite-backed proposal/read-back/
  confirmation/execution state machine with session binding, expiry, proposal
  invalidation, and idempotent repeated confirmation.
- `plantpulse_agent.tools.agent_tools`: ADK function tools for local search and
  the pending-action workflow. Confirmation remains blocked until the custom
  browser reports that its audio queue has drained.
- `backend/main.py` and `frontend/live.html`: minimal custom ADK Live bridge
  and browser client for the playback-completion boundary.
- `backend/tests`: non-billable unit tests for retrieval metadata and action
  safety.

## Billing and licensing blockers

Gemini Live on Agent Platform is usage-billed. The official pricing page lists
Gemini 2.5 Flash Live audio input at `$3.00 / 1M tokens` and audio output at
`$12.00 / 1M tokens`; Live audio conversion is approximately 25 tokens per
second. A one-minute input plus one-minute output estimate is therefore about
`$0.0225` before context reprocessing and other charges. This is an estimate,
not a measurement. Two owner-approved Live observations are recorded in
`docs/demo-observation-2026-12-06.md`; no additional Live call was initiated
for the corrective milestone.

Gemini Enterprise retrieval also has separate edition/license and usage
requirements. No subscription, app, data store, ingestion job, or other
billable resource was created.

## Manual console path when approval is available

Inspection-only steps:

1. Google Cloud Console → Gemini Enterprise → Plans & billing: check whether
   an existing subscription is distributed to `plantpulse-hackathon` and the
   intended location. Do not choose Create Subscription.
2. Google Cloud Console → Gemini Enterprise → Manage users: verify the signed-in
   developer has an assigned license in that same project/location.
3. Google Cloud Console → Gemini Enterprise → Apps: record an existing app ID
   and location. Open its connected data store; do not create a new app or
   import data yet.
4. IAM & Admin → IAM: check the current user/workload identity for
   `roles/discoveryengine.agentspaceUser` or `roles/discoveryengine.user`.
   A narrow custom role must include `discoveryengine.assistants.assist` and,
   for attached data-store search, `discoveryengine.servingConfigs.search`.
5. Current provisioning result: the approved global data store
   `plantpulse-maintenance-knowledge` and application `plantpulse` now exist,
   and the seven prepared synthetic documents imported successfully. The
   adapter reached the app once, but that first response exposed a citation
   schema mismatch; the parser is corrected locally and remains pending a
   future approved live validation. Keep the runtime provider local until that
   validation is complete. See `docs/gemini-enterprise-integration.md` for the
   evidence record and exact limitation.
