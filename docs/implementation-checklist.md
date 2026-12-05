# PlantPulse implementation checklist

Status: 2026-12-06, Asia/Kolkata. The deadline is today; keep the demo path
small and reliable.

## Completed without billable model calls

- [x] Read `AGENTS.md` and inspect the repository/environment.
- [x] Pin and install `google-adk==2.16.0`; record `google-genai==3.7.0`.
- [x] Verify the official ADK Live path and Agent Platform model identifier.
- [x] Configure non-secret Vertex values in `backend/.env`.
- [x] Create synthetic compressor knowledge data with explicit metadata.
- [x] Add a local retrieval adapter that is visibly labeled as a fallback.
- [x] Add SQLite persistence for pending actions and work orders.
- [x] Integrate knowledge/work-order tools with the ADK agent.
- [x] Enforce read-back, explicit confirmation, session binding, expiry,
  modification invalidation, and duplicate prevention in backend code.
- [x] Add a custom Live bridge/client that reports playback completion only
  after its browser audio queue drains.
- [x] Add non-billable unit tests.
- [x] Persist browser-observed latency/evaluation metrics through the local API.
- [x] Validate citation IDs before creating a pending work-order proposal.
- [x] Add source/equipment/work-order evidence to the custom dashboard.
- [x] Correct browser latency correlation and show `Not measured` when event
  boundaries are invalid or unavailable.
- [x] Deduplicate cumulative/partial/final transcripts and repeated tool
  responses, including interruption cleanup.
- [x] Require an explicit work-order request and clear equipment/fault/action
  details before proposal creation.
- [x] Require a finalized subsequent user utterance in addition to model-turn
  completion and browser playback completion before execution.
- [x] Prepare submission checklist, architecture, evaluation plan, and demo script.

## Blocked or awaiting approval

- [x] Owner approved one short Vertex Live smoke test.
- [x] Two owner-observed browser voice-to-work-order workflows completed and
  recorded (`WO-0001`, then `WO-0002`).
- [ ] Measure and record latency from the new dashboard during another approved
  Live run.
- [ ] Confirm Gemini Enterprise license/app/data-store access in Cloud Console.
- [ ] Grant/check the required Discovery Engine IAM permissions.
- [ ] Ingest synthetic documents into an approved Gemini Enterprise data store.
- [x] Implement `AssistantServiceClient.stream_assist()` behind a separate
  adapter; retain the local fallback if cloud retrieval is unavailable.
- [x] Investigate no-payment alternatives without provisioning them: Agent
  Search/Vertex AI Search and Vertex AI RAG Engine remain distinct from Gemini
  Enterprise and have their own pricing/access conditions.

## Next smallest milestone after approval

1. Obtain approval for one controlled custom-client Live run using the sequence
   in `docs/demo-checklist.md`; do not retry automatically.
2. Measure the browser metrics and manually review transcript accuracy,
   citation correctness, and any controlled-noise behavior.
3. If Enterprise access is later provided without personal payment, install the
   optional client and use the existing app/data store only; otherwise retain
   the honest local fallback.

## Exact voice smoke-test commands

After approval for one billable call:

```bash
source .venv/bin/activate
cd backend
export SSL_CERT_FILE="$(python -m certifi)"
../.venv/bin/adk web --no-reload --host 127.0.0.1 --port 8765
```

Open the printed local URL, select `plantpulse_agent`, allow the microphone,
then say:

1. `Line 3 ke compressor mein pressure drop ho raha hai, kya karun?`
2. While it is speaking: `Ruko, Hinglish mein short answer do.`
3. `General maintenance safety ke liye pehla safe step kya hai?`

This first agent intentionally does not claim enterprise citations or create a
work order. It is only the Live voice/interruption proof.

## Gemini Enterprise console checklist (inspection only)

Do not click purchase, enable, create, or ingest until approved.

1. In Google Cloud Console, open Gemini Enterprise for project
   `plantpulse-hackathon` and check the current edition/license status for the
   intended location.
2. If an existing app is listed, record its app ID and the connected data
   store; do not change its configuration.
3. Check IAM for the signed-in user/service identity. The supported retrieval
   path requires Gemini Enterprise/Discovery Engine access, including the
   documented assistant and search permissions.
4. If access is confirmed and approval is granted, use the existing app/data
   store and ingest only the synthetic dataset. Otherwise keep the local
   adapter active and label it as a fallback.
