# PlantPulse

**Speak. Understand. Act.**

**Team Lone twin** · Sanskriti Sinha · Build with Google Gemini (Hack2skill)

**PS01 — Voice-Powered Enterprise Knowledge & Decision Agent**

[Open the working PlantPulse prototype](https://plantpulse-qnotr7twya-uc.a.run.app/). The landing page is publicly reachable. If the reviewer gate is enabled, use the reviewer access supplied through the submission.

## Problem and solution

Plant maintenance technicians often have their hands occupied, work near noisy equipment, and need to search English manuals and maintenance records while speaking Hindi or Hinglish. PlantPulse lets a technician ask about a Line 3 compressor pressure drop, hear a short answer grounded in English-language documents, follow up about historical incidents, and create a simulated maintenance work order after a spoken read-back and explicit confirmation.

## Key features

- Live microphone input, spoken responses, transcripts, and voice interruption in one browser session.
- English, Hindi, and Hinglish interaction with English maintenance documents, visible source IDs, and supporting excerpts.
- Structured work-order proposals with equipment, issue, inspection, priority, and supporting document IDs.
- A spoken read-back and server-enforced confirmation, followed by an actual persisted work-order ID.
- A dashboard for citations, confirmation state, and measured latency. The UI identifies the retrieval provider used for each result.

## Architecture and Google integrations

```mermaid
flowchart LR
    Browser[Browser microphone and dashboard] <-->|WebSocket: audio and events| API[FastAPI Live bridge]
    API <-->|ADK Runner.run_live| Live[Gemini Live on Vertex AI]
    Live --> Tools[ADK function tools]
    Tools --> Search[Gemini Enterprise Search]
    Tools --> Fallback[Labeled local synthetic search]
    Tools --> Confirmation[Work-order confirmation service]
    Browser -->|Playback completion or interruption| API
    API --> Confirmation
    Confirmation --> Storage[SQLite locally or Firestore on Cloud Run]
```

- **Gemini Live.** Google ADK streams 16 kHz microphone PCM to Gemini Live and 24 kHz response PCM to the browser. The prototype uses `gemini-live-2.5-flash-native-audio` through the regional Vertex AI endpoint with Application Default Credentials. The browser clears active and queued audio on interruption. [ADK Live documentation](https://adk.dev/live/) · [Gemini Live API](https://ai.google.dev/gemini-api/docs/live)
- **Gemini Enterprise.** An ADK retrieval tool uses the Discovery Engine Search API against the existing enterprise app’s `default_search` serving configuration and returns source metadata and excerpts. A direct cloud smoke test validated returned documents against the synthetic catalog. The local fallback is labeled in the UI. StreamAssist remains experimental because the observed calls yielded no usable citations. [Integration evidence](docs/gemini-enterprise-integration.md) · [Gemini Enterprise app and data store documentation](https://docs.cloud.google.com/gemini/enterprise/docs/apps-data-stores)

The stack is Python 3.11, Google ADK, Google Gen AI SDK, FastAPI, Uvicorn, browser JavaScript and Web Audio, SQLite for local persistence, and Firestore and Cloud Run for the hosted prototype.

## Project structure

```text
backend/
  main.py                     FastAPI routes and ADK Live WebSocket bridge
  plantpulse_agent/            Agent, retrieval, confirmation, and storage
  tests/                       Backend tests
frontend/
  live.html                    Browser dashboard
  live-runtime.js              Audio and turn handling
  transcript-store.js          Transcript assembly
  tests/                       Browser-logic regression tests
knowledge/
  synthetic_documents.json     Seven synthetic English maintenance records
  gemini_enterprise/           Structured NDJSON import manifest
scripts/                       Import manifest generator
  prepare_gemini_enterprise_manifest.py
docs/                          Architecture, demo and validation evidence
Dockerfile                     Container definition
requirements.txt              Pinned Python dependencies
```

## Run locally

Use Python 3.11, a current browser with microphone access, and Google Cloud CLI credentials for a project with access to the documented Vertex AI Live model. Node.js is needed for the frontend tests. Live and Enterprise requests are subject to your project’s access and billing.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp backend/.env.example backend/.env
gcloud auth application-default login
```

In `backend/.env`, set `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION` for your Live model. With an existing Gemini Enterprise app and indexed knowledge source, set `PLANTPULSE_RETRIEVAL_PROVIDER=enterprise_search`, `PLANTPULSE_ENTERPRISE_PROJECT`, `PLANTPULSE_ENTERPRISE_LOCATION`, and `PLANTPULSE_ENTERPRISE_APP_ID` to your values. To run with local synthetic retrieval, set `PLANTPULSE_RETRIEVAL_PROVIDER=local`. Leave `PLANTPULSE_STORAGE_PROVIDER=sqlite` for local storage and keep authentication material outside the checkout.

```bash
cd backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`, start a voice session, and ask “Line 3 ke compressor mein pressure drop ho raha hai, kya karun?” Ask about a previous incident, then request a work order. Wait for the complete spoken read-back before saying “Haan, confirm karo.”

## Validation and performance

| Check | Observed result | Scope |
| --- | --- | --- |
| Direct Gemini Enterprise Search | 5.162 s, with 5 of 5 returned documents matched their source ID, title, version, content, and reference | One cloud query against the indexed synthetic catalog |
| Local Live task completion | 93.65 s total, 12.58 s read-back, and about 1.32 s from the final valid confirmation to SQLite persistence | One owner-observed workflow using local synthetic retrieval |
| First response audio | 1.388 s displayed by the browser | Same historical run. The backend did not persist this field. |
| Local synthetic retrieval | 0.48 ms recorded | Historical run with the local search adapter |

The local voice run and the direct Enterprise query were separate measurements. The hosted landing page was reachable. The hosted voice workflow was outside the submission smoke check. A controlled manual benchmark and industrial-noise evaluation remain pending, so the prototype has no measured time-saving or industrial speech-accuracy claim. [Voice workflow observations](docs/demo-observation-2026-12-06.md) · [Enterprise retrieval evidence](docs/gemini-enterprise-integration.md) · [Evaluation plan](docs/evaluation-plan.md)

## Tests and safety

From the repository root with the virtual environment active:

```bash
PYTHONPATH=backend python -m unittest discover -s backend/tests -v
node --test frontend/tests/*.test.cjs
python -m pip check
```

The submission check passed 40 backend tests and both frontend test files. The backend binds each proposal to its session and requires completed playback plus a subsequent explicit confirmation. Negative or ambiguous speech cannot create a work order. An interruption or proposal edit invalidates the read-back, and duplicate confirmation returns the original persisted order. Citation provenance is checked against actual retrieval results. The hosted configuration supports a server-side access gate, concurrency limits, and usage budgets. [Architecture](docs/architecture.md) · [Hosted verification](docs/deployment-readiness.md)

## Limitations and next steps

The dataset is synthetic and scoped to one industrial maintenance scenario. Work orders are persisted in a simulated maintenance system. The prototype does not operate equipment or connect to a production CMMS. Local trials showed occasional speech-recognition errors. Next steps are a controlled plant-noise and manual-baseline study, broader multilingual testing, and verification with an approved maintenance-system integration.
