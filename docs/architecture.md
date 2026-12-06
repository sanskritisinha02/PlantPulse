# PlantPulse prototype architecture

PlantPulse is a local prototype with one browser client and one Python
process. The browser streams microphone PCM to the FastAPI bridge. The bridge
uses the installed Google ADK `Runner.run_live()` path with Vertex AI ADC and
the configured Gemini Live model. Audio and input/output transcription events
return over the same WebSocket.

The ADK agent exposes five function tools:

1. `search_maintenance_knowledge` — validated direct Gemini Enterprise Search
   through the existing app and `default_search` serving configuration when
   configured; otherwise the clearly labeled local synthetic lexical adapter.
2. `prepare_work_order` — validates the equipment/line pair and creates only a
   pending proposal in the configured storage provider.
3. `begin_work_order_readback` — moves the proposal into read-back state and
   returns the exact text to speak.
4. `confirm_work_order` — executes only after the backend has recorded a
   session-bound, complete read-back, browser playback completion, and a
   finalized subsequent user utterance that is itself explicitly affirmative.
5. `cancel_work_order` — cancels a pending proposal without creating a work
   order.

The custom client is intentional. ADK Web is useful for development, but the
prototype needs a trusted browser signal after the Web Audio queue drains. The
browser requests a server-issued playback token and the backend accepts the
read-back boundary only with that token. A Live interruption resets the action
to `PROPOSED`.

SQLite stores all local pending actions, work orders, retrieval audits, and
browser-observed evaluation metrics, plus finalized session utterances used as
confirmation provenance. For Cloud Run, `PLANTPULSE_STORAGE_PROVIDER=firestore`
selects the equivalent Firestore stores. The Firestore execution transaction
includes the pending state check, subsequent utterance check, work-order
counter, work-order write, and `EXECUTED` transition, so refreshes and instance
restarts cannot bypass confirmation or create a duplicate logical work order.
The database is a simulated maintenance system; PlantPulse does not control
machinery or connect to a production CMMS.

## Retrieval truthfulness boundary

`LOCAL_SYNTHETIC` and
`LOCAL_SYNTHETIC_FALLBACK_NOT_GEMINI_ENTERPRISE` mean the seven checked-in
documents were searched locally. They are not Gemini Enterprise results.

`GEMINI_ENTERPRISE_STREAMASSIST` is returned only after the configured
Enterprise app is actually called. Missing or invalid Enterprise
configuration falls back locally and records the fallback reason. The global
`plantpulse` app and `plantpulse-maintenance-knowledge` data store are now
provisioned with seven indexed synthetic documents. Two approved StreamAssist
calls returned answer text without usable source rows; the validated direct
Search API is now the runtime retrieval path.

The current default is the validated direct Discovery Engine Search provider.
StreamAssist remains experimental because two calls returned answer text but
zero usable citations. Local synthetic retrieval remains the explicit fallback
when direct Enterprise Search is unavailable.

`GEMINI_ENTERPRISE_DISCOVERY_ENGINE_SEARCH` is the primary direct document
retrieval provider. It uses the existing app's `default_search` serving config
and preserves returned structured JSON fields; it does not claim StreamAssist
citations or silently substitute local results after an Enterprise response.
