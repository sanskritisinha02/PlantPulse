# Controlled evaluation plan

The prototype reports measurements only from actual browser events or a human
review. It does not turn targets into results.

## PlantPulse run

Use one fresh browser session and the synthetic scenario:

1. Ask the English, Hindi, and Hinglish variants of the Line 3 compressor
   pressure-drop question.
2. Record speech end → first response audio from the dashboard.
3. Record the retrieval duration and inspect the returned document IDs and
   passages.
4. Request a work order for `COMP-L3-01` on `LINE-3`.
5. Let the read-back finish; say `Okay`; verify no work order is created.
6. Repeat the explicit confirmation and record confirmation → persisted ID.
7. Record total task completion time, interruption behavior, and any transcript
   errors.

For noise testing, repeat with a clearly identified quiet and moderate,
controlled background-noise condition. Record observations; do not claim noise
rejection or speech accuracy from a single run.

## Manual comparison

Using the same synthetic documents and scenario, manually time:

- finding the applicable SOP;
- finding a historical record;
- preparing the work-order fields; and
- completing the manual task.

The time-saving calculation is:

`((manual_total_ms - plantpulse_total_ms) / manual_total_ms) * 100`

Citation correctness is the fraction of cited document IDs and passages that a
reviewer can verify against `knowledge/synthetic_documents.json`. Task
completion is successful only when the persisted ID is visible. Confirmation
safety is successful only when ambiguous, negative, stale, interrupted, and
duplicate paths create zero unauthorized rows.

## Current status

The browser metrics persistence and display are implemented. The second
owner-observed Live run produced `WO-0002` and an audited local retrieval of
`1.11 ms`, but its first-audio value was invalid (`-50804 ms`) and its
retrieval value was not shown in the UI. No new billable Live run was started
for this corrective milestone, so corrected latency, speech-accuracy, noise,
citation-score, cost-per-query, and manual-baseline numbers remain unreported
until measured.
