# PlantPulse

Speak. Understand. Act.

PlantPulse is a synthetic demonstration of a hands-free, multilingual
maintenance assistant for the Build with Google Gemini hackathon. The current
prototype contains the smallest ADK/Gemini Live voice agent, a clearly labeled
local retrieval fallback, and a durable server-side work-order confirmation
boundary.

## Current progress

- [x] Repository and environment inspection.
- [x] Read `AGENTS.md`; no local submission documents were present in `docs/`.
- [x] Verify the official ADK Live approach and current Live model IDs.
- [x] Verify the official Gemini Enterprise retrieval path: Discovery Engine `streamAssist`.
- [x] Create the minimal ADK voice agent.
- [x] Install `google-adk 2.16.0` / `google-genai 3.7.0` in `.venv`.
- [x] Start ADK Web and discover `plantpulse_agent` on loopback without making a model call.
- [x] Add synthetic enterprise documents and a clearly labeled local retrieval adapter.
- [x] Add SQLite persistence and a server-enforced work-order confirmation state machine.
- [x] Integrate the local knowledge and work-order tools with the ADK agent.
- [x] Add a minimal custom ADK Live bridge/client with an audio-queue playback boundary.
- [x] Owner-observed custom-client Live voice-to-work-order workflow completed;
  see `docs/demo-observation-2026-12-06.md`.
- [x] Persist retrieval audits, source IDs, browser-observed metrics, and
  evaluation status without inventing missing values.
- [x] Validate proposal citation IDs against the current retrieval or the
  explicit synthetic catalog.
- [ ] Connect Gemini Enterprise only after project, API, IAM, license, and billing access are verified.

## First voice milestone

The official ADK development UI is used intentionally for this milestone. It
already provides browser microphone capture, Live API audio streaming,
transcripts, audio playback, and interruption handling. This avoids building a
custom browser transport before the Google integration is proven.

For work-order confirmation, use the custom client: `adk web` does not expose
a playback-complete callback. The custom client reports completion only after
its 24 kHz audio queue drains, and the server then allows confirmation.

### 1. Create the virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Configure authentication

```bash
cp backend/.env.example backend/.env
```

The checked-in working template uses Vertex AI / Agent Platform with ADC:

```text
GOOGLE_GENAI_USE_ENTERPRISE=TRUE
GOOGLE_CLOUD_PROJECT=plantpulse-hackathon
GOOGLE_CLOUD_LOCATION=us-central1
PLANTPULSE_LIVE_MODEL=gemini-live-2.5-flash-native-audio
```

The local `backend/.env` contains only these non-secret values. ADC remains in
the local gcloud credential store and is never placed in the repository.

AI Studio remains an optional alternative, but it is a separate authentication
and billing path; do not enable it accidentally while testing Vertex.

### 3. Start the official ADK browser UI

```bash
source .venv/bin/activate
cd backend
export SSL_CERT_FILE="$(python -m certifi)"
adk web --no-reload
```

Open the local URL printed by ADK, choose `plantpulse_agent`, allow microphone
access, and speak a short English, Hindi, or Hinglish question. Native-audio
Live models respond with audio; the UI shows the accompanying transcripts.

The custom prototype client is available at `http://127.0.0.1:8000`:

```bash
source .venv/bin/activate
cd backend
../.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
```

It follows the official ADK custom-server bridge pattern and uses the same
`run_live()` protocol. It is the path for the complete read-back boundary;
`adk web` remains the quickest voice-only diagnostic.

## Verified integration decisions

- ADK's bidirectional `Runner.run_live()` is the real-time integration layer.
- `adk web` is the smallest official browser proof for this milestone.
- Live input is 16-bit PCM, 16 kHz, mono; Live output is 16-bit PCM, 24 kHz,
  mono. ADK's built-in client handles the browser-side conversion and playback.
- The AI Studio preview model is `gemini-2.5-flash-native-audio-preview-12-2025`.
  The Agent Platform model is `gemini-live-2.5-flash-native-audio`.
- Agent Platform Live models require a regional endpoint; this prototype uses
  `us-central1`, not `global`.
- Native-audio Live models use `AUDIO` responses; transcripts are the text
  display path.
- ADK tools execute automatically inside the Live loop. PlantPulse tools are
  local synthetic search or the separately configured StreamAssist adapter,
  plus server-enforced work-order preparation, read-back, confirmation, and
  cancellation.
- Gemini Enterprise is a separate capability. The planned integration uses an
  existing Gemini Enterprise app/data store through Discovery Engine's
  `AssistantServiceClient.stream_assist()` API. Local search will be labeled as
  a fallback if access is unavailable.
- The optional adapter is in `plantpulse_agent.services.enterprise_search`.
  After access is approved, install `requirements-enterprise.txt`, set
  `PLANTPULSE_RETRIEVAL_PROVIDER=enterprise` and provide the existing app ID;
  otherwise the local fallback remains active.

## Inspection findings and blockers

- The repository initially contained only `AGENTS.md`; no Git repository,
  Python virtual environment, frontend, dependencies, or local submission
  documents were present.
- Host read-only checks now show project `plantpulse-hackathon`, an active
  account (redacted), ADC token availability, billing enabled, and the
  Vertex AI, Discovery Engine, and Cloud Storage APIs enabled. No resource was
  created by this work.
- Read-only Discovery Engine engine/data-store/license-config listings now
  return HTTP 200 with `{}` in `global`, `us`, and `eu` using the correct
  regional endpoints. No app, data store, or license config is currently
  discoverable; licensing and app configuration remain unverified.
- The local submission files referenced by `AGENTS.md` (including
  `Lone_twin_Plant_Pulse.key`) were not present in the repository.

The project remains on the local retrieval fallback by design. The optional
StreamAssist adapter is retained, but no Gemini Enterprise subscription,
prepaid balance, app, data store, or ingestion job has been purchased or
created.

### No-additional-payment alternatives investigated

- **Current demo:** deterministic local search over the seven synthetic
  documents. It has real document IDs, metadata, passages, and `synthetic://`
  source references, but it is not Gemini Enterprise.
- **Agent Search / Vertex AI Search:** a separate Google Cloud retrieval
  product that can ingest Cloud Storage documents and return grounded answers
  with citations. Google documents a 10,000-query/account/month free trial for
  general pricing, but storage and paid query features still have pricing
  conditions. Existing promotional credits might offset eligible SKUs only if
  the Billing account's credit scope includes them; this was not assumed and
  no app or data store was created.
- **Vertex AI RAG Engine:** another distinct Google Cloud RAG option. Current
  documentation notes region/allowlist constraints and possible managed
  Spanner charges, so it is not an immediate zero-risk substitute and remains
  unprovisioned.

Before considering either alternative, inspect Google Cloud Console → Billing
→ Credits and confirm the credit's service/SKU scope. Do not enable a service,
create a data store, ingest documents, or choose a subscription without
explicit approval. These alternatives must never be presented as Gemini
Enterprise.

## Local retrieval and work-order boundary

`knowledge/synthetic_documents.json` is explicitly synthetic demonstration
data. `plantpulse_agent.tools.knowledge.search_synthetic_knowledge()` is a
deterministic local fallback and returns
`LOCAL_SYNTHETIC_FALLBACK_NOT_GEMINI_ENTERPRISE`. The ADK tool now records a
session-bound retrieval audit and carries returned document IDs into new
proposals. It must not be described as Gemini Enterprise integration.

`WorkOrderService` stores proposals and work orders in SQLite. The execution
path requires the same session, a complete read-back containing equipment,
line, issue, action, and priority, then an explicit confirmation. Negative or
ambiguous speech does not execute, proposal changes invalidate the read-back,
and repeated confirmation returns the original persisted work order.

The custom client uses the official ADK event fields `turnComplete` and
`interrupted`, but only calls the read-back completion endpoint after the
browser audio queue reports that all scheduled PCM has finished. An
interruption resets the pending read-back to `PROPOSED`.

The custom bridge exposes `/api/session/{session_id}/summary` and
`/api/session/metrics`. The dashboard persists only values measured by browser
events. Citation correctness, speech recognition accuracy, noise performance,
manual baseline time, and cost per completed query remain blank until a human
records them from an actual run.

Run the local non-billable tests with:

```bash
PYTHONPATH=backend .venv/bin/python -m unittest discover -s backend/tests -v
./.venv/bin/python -m compileall -q backend
./.venv/bin/pip check
```

## Billing and observed demo

The owner approved short Live smoke testing and observed two successful custom
client voice-to-work-order transactions: `WO-0001` in the first run and
`WO-0002` in the second run. Both remain in SQLite and neither row was changed
during this milestone. A rough estimate for a one-minute two-way Live audio
session is about `$0.023` in audio input/output token charges before
context reprocessing, transcription, taxes, or other charges; actual billing
depends on the session.

### Versions recorded from the smoke-tested environment

- Python 3.11.9
- `google-adk==2.16.0`
- `google-genai==3.7.0` (installed transitively by ADK)
- FastAPI 0.165.2 (installed transitively by ADK)
- Uvicorn 0.55.0 (installed transitively by ADK)

## Official references

- [ADK live and voice agents](https://adk.dev/live/)
- [ADK Python streaming quickstart](https://adk.dev/live/get-started/streaming-python/)
- [ADK custom live server](https://adk.dev/live/custom-server/)
- [Gemini Live API overview](https://ai.google.dev/gemini-api/docs/live)
- [Gemini Enterprise StreamAssist](https://docs.cloud.google.com/gemini/enterprise/docs/get-answers-from-streamassist)
- [Gemini Enterprise apps and data stores](https://docs.cloud.google.com/gemini/enterprise/docs/apps-data-stores)
- [Agent Search pricing](https://cloud.google.com/generative-ai-app-builder/pricing)
- [Agent Search data ingestion](https://docs.cloud.google.com/generative-ai-app-builder/docs/prepare-data)
- [Agent Search custom search](https://docs.cloud.google.com/generative-ai-app-builder/docs/about-generic-search)
- [RAG Engine overview](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/rag-overview)
- [Google Cloud promotional credits](https://docs.cloud.google.com/billing/docs/how-to/resolve-issues#view_promotional_credits_applied_to_your_account)
