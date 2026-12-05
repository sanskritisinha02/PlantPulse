# PlantPulse prototype architecture

PlantPulse is a local prototype with one browser client and one Python
process. The browser streams microphone PCM to the FastAPI bridge. The bridge
uses the installed Google ADK `Runner.run_live()` path with Vertex AI ADC and
the configured Gemini Live model. Audio and input/output transcription events
return over the same WebSocket.

The ADK agent exposes five function tools:

1. `search_maintenance_knowledge` — Gemini Enterprise StreamAssist when the
   adapter is explicitly configured; otherwise the clearly labeled local
   synthetic lexical adapter.
2. `prepare_work_order` — validates the equipment/line pair and creates only a
   SQLite pending proposal.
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

SQLite stores pending actions, work orders, retrieval audits, and browser-
observed evaluation metrics, plus finalized session utterances used as
confirmation provenance. The database is a simulated maintenance system;
PlantPulse does not control machinery or connect to a production CMMS.

## Retrieval truthfulness boundary

`LOCAL_SYNTHETIC` and
`LOCAL_SYNTHETIC_FALLBACK_NOT_GEMINI_ENTERPRISE` mean the seven checked-in
documents were searched locally. They are not Gemini Enterprise results.

`GEMINI_ENTERPRISE_STREAMASSIST` is reserved for the optional adapter and is
returned only after a configured Enterprise app is actually called. Missing or
invalid Enterprise configuration falls back locally and records the fallback
reason.

The current default is local retrieval because no Enterprise app, data store,
license, or paid subscription has been activated.
