# PlantPulse live demo observation

Recorded from the owner's browser observation on 2026-12-06. These are actual
user-observed results, not simulated test claims.

## Completed workflow

- Gemini Live WebSocket connected.
- Input and output transcripts appeared.
- English, Hindi, and Hinglish conversation worked, with transcription errors.
- PlantPulse reported synthetic knowledge for the Line 3 compressor pressure-
  drop scenario.
- The agent offered to prepare a maintenance work order.
- The user supplied equipment ID `123`.
- The agent prepared and read back a high-priority qualified-maintenance-
  inspection proposal.
- `Okay` was correctly rejected as ambiguous confirmation.
- `Confirm` produced the spoken result: `Work order WO-0001 बना दिया गया है।`

Browser events supplied with the observation:

```text
01:00:23 Read-back playback boundary: AWAITING_CONFIRMATION
01:00:11 Read-back started for b54fb97c6d7741608215872251bfd613
00:59:32 Live WebSocket connected
```

## SQLite verification

At the time of the owner-observed transaction, the durable database contained
exactly one work order:

- Number: `WO-0001`
- Database ID: `1`
- Equipment: `123`
- Line: `Line 3`
- Issue: `Pressure drop observed on Line 3 compressor`
- Action: `Qualified maintenance inspection`
- Priority: `high`
- Status: `OPEN`
- Pending action: `b54fb97c6d7741608215872251bfd613`
- Session: `91acbfb3-b9ff-4c88-9d51-fba085aec04e`
- Confirmation text: `Confirm`
- Final pending state: `EXECUTED`
- Exactly one `work_orders` row exists and the pending action references it.

The database has no row for the ambiguous `Okay`; the existing state-machine
tests also verify that ambiguous confirmation does not execute.

## Second owner-observed Live workflow

The owner subsequently ran the custom client a second time through Gemini
Live. That run created `WO-0002`; it was not a separate pre-existing local
run. The browser displayed five knowledge sources and the owner observed the
complete voice-to-work-order flow.

The persisted record is:

- Number: `WO-0002`
- Database ID: `2`
- Equipment: `COMP-L3-01`
- Line: `LINE-3`
- Issue: `Pressure drop observed`
- Action: `Qualified maintenance inspection`
- Priority: `medium`
- Status: `OPEN`
- Pending action: `7585854626444bf6914d0c3cd88d4c4d`
- Session: `ab509fad-43e1-40d4-b395-afd5de660ef3`
- Final pending state: `EXECUTED`
- Exactly one work-order row is associated with this pending action.

The owner also observed these second-run UI values and defects:

- Speech end → first audio: `-50804 ms` (invalid measurement).
- Knowledge retrieval latency: not displayed, although the SQLite audit is
  `1.11 ms`.
- Read-back playback: `14158 ms`.
- Confirmation → work-order creation: `513 ms`.
- Connection-panel provider: `Unknown`; event trace provider:
  `LOCAL_SYNTHETIC`.
- The complete read-back and ambiguous-confirmation response each appeared
  twice.
- Unclear transcripts included `que so` and `pressure job in`, but the agent
  proceeded to prepare a proposal.

These are recorded observations from that run, not current claims about the
corrected implementation. The local fixes in this milestone address the
measurement boundary, event deduplication, provider labeling, and intent
validation; they have not been revalidated by another billable Live session.

## Retrieval evidence limitation

The old transaction's `supporting_document_ids` is `[]`. The previous custom
client did not persist retrieval-call audit records, so the past database alone
cannot prove that the retrieval tool ran or identify the documents returned in
that particular turn. The new implementation records retrieval provider,
duration, document IDs, and returned metadata per session, and automatically
carries the latest returned document IDs into a new work-order proposal.

The second owner-observed Live run provides that newer evidence: retrieval
audit `7f9a091c831d478da587317747f15a1b`, query `pressure control`, duration
`1.11 ms`, provider `LOCAL_SYNTHETIC`, and document IDs
`SOP-COMP-001`, `MAN-COMP-003`, `SHIFT-L3-001`, `HIST-2026-014`, and
`HIST-2026-018`. Those same five IDs are persisted on `WO-0002`. This does
not retroactively add retrieval evidence to the owner-observed `WO-0001`.

## Gemini Enterprise status

Read-only Discovery Engine checks found no discoverable app/engine, data store,
or license configuration for `plantpulse-hackathon` in `global`, `us`, or `eu`.
The app remains on the explicitly labeled local synthetic retrieval fallback.
The StreamAssist adapter is implemented but has not been validated against a
real Gemini Enterprise application. No subscription, app, data store,
ingestion job, or license was created.

The immediate manual action is to obtain a legitimate hackathon access answer
from Hack2skill. If access is granted without personal payment, inspect Google
Cloud Console → Gemini Enterprise → Plans & billing and the existing app/data
store assignment. Do not click Create Subscription, enable auto-reload, or
create an app/data store until separately approved.
