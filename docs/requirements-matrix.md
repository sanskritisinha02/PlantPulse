# PS01 implementation matrix

| Requirement / judging signal | Prototype status | Evidence or limitation |
|---|---|---|
| ADK agent | Implemented | `backend/plantpulse_agent/agent.py`, ADK tool tests |
| Gemini Live voice | Implemented and owner-observed | Custom WebSocket bridge; two owner-observed browser transactions, including `WO-0002` |
| English/Hindi/Hinglish | Owner-observed | English, Hindi, and Hinglish conversation worked in the recorded runs; transcription errors were observed |
| Interruptions | Implemented and owner-observed | Browser stops queued PCM; backend resets read-back |
| Enterprise retrieval | Implemented and validated via Discovery Engine Search | `default_search` returned five documents in 5,161.76 ms; IDs, titles, versions, full content, source references, equipment relevance, and two safety documents matched the seven-document synthetic catalog. StreamAssist remains experimental and unvalidated for citations |
| Local grounded retrieval | Implemented | Seven synthetic documents, metadata, excerpts, source references |
| Visible citations | Implemented for local results | UI and retrieval audit display actual returned fields |
| Equipment awareness | Implemented | `COMP-L3-01`/`LINE-3` validation and conflict clarification |
| Work-order action | Implemented | SQLite persistence and actual historical `WO-0001` |
| Spoken read-back | Implemented | Browser queue-drain token is required |
| Explicit confirmation | Implemented | Ambiguous/negative/stale/duplicate paths are guarded |
| Latency visibility | Implemented, corrected after observed defect | Monotonic browser correlation, retrieval duration fallback, and `Not measured` for unavailable boundaries; corrected values await another approved run |
| Manual-vs-agent baseline | Instrumented, not measured | Controlled procedure is in `docs/evaluation-plan.md` |
| Background-noise evaluation | Procedure ready, not measured here | No unsupported robustness claim |
| Safety boundary | Implemented | PlantPulse gives guidance only; it never controls machinery |

The local retrieval fallback is useful for a reliable demonstration but does
not satisfy the separate Gemini Enterprise criterion.
