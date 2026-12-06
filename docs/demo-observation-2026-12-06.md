# Local Live demo observations

On December 6, 2026, the owner tested the Line 3 compressor pressure-drop workflow in the local browser prototype using Gemini Live and SQLite. These observations describe historical local runs with synthetic retrieval. The separate [Gemini Enterprise smoke test](gemini-enterprise-integration.md) establishes the cloud retrieval result.

## Observed workflow

- The owner observed English, Hindi, and Hinglish voice interaction, English maintenance citations, and follow-up questions about historical incidents.
- A later run rejected the ambiguous response “Okay,” then accepted explicit confirmation after a spoken read-back. SQLite contained exactly one new work-order row for that proposal.
- That work order was `WO-0005` for `COMP-L3-01` on `LINE-3`. The issue was pressure drop, the action was qualified maintenance inspection, the priority was medium, and the status was `OPEN`.
- The same work order retained the supporting document IDs `SOP-COMP-001`, `MAN-COMP-003`, `SHIFT-L3-001`, and `HIST-2026-014`.

## Recorded values

| Measurement | Observation |
| --- | --- |
| Total workflow time | 93,648.8 ms in persisted session metrics |
| Local synthetic retrieval | 0.48 ms in the last recorded retrieval audit |
| Spoken read-back playback | 12,583.4 ms in persisted session metrics |
| Valid confirmation to SQLite persistence | About 1.32 s from backend timestamps |
| First response audio | 1,388 ms shown by the browser, with no persisted first-audio value |

The browser displayed 12,052 ms for confirmation to work order because its timing window began with the ambiguous attempt. The 1.32 s value uses the final valid confirmation and the persisted row. Earlier runs included missing or invalid first-audio values and are excluded from the table.

The owner observed occasional equipment and language transcription errors. The runs did not record a controlled industrial-noise condition, citation-accuracy score, or manual task baseline. There is no durable browser trace to confirm the audible outcome of earlier interruption events. The automated suite covers the playback and interruption logic separately. [Evaluation plan](evaluation-plan.md)
