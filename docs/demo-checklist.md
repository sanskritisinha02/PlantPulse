# Non-billable demo checklist

## Before opening the browser

- [ ] `backend/.env` uses Vertex AI/ADC and `PLANTPULSE_RETRIEVAL_PROVIDER=local`.
- [ ] `/api/health` shows the expected project, region, model, ADC status, and
      retrieval provider without credentials.
- [ ] The historical `WO-0001` and second owner-observed `WO-0002` are still
      present; do not delete or edit them.
- [ ] The dashboard shows `Synthetic demo data` and does not call it Gemini
      Enterprise.

## Controlled voice run after approval

- [ ] Connect the custom client once; do not retry automatically.
- [ ] Ask in English: “What should I do about the Line 3 compressor pressure drop?”
- [ ] Ask in Hindi: “Line 3 compressor mein pressure drop ke liye kya karun?”
- [ ] Ask in Hinglish: “Line 3 ke compressor mein pressure drop ho raha hai, kya karun?”
- [ ] Verify input/output transcripts and first-audio latency.
- [ ] Interrupt while PlantPulse is speaking; verify audio stops and the new turn
      is handled.
- [ ] Verify source title, ID, version, section, passage, and retrieval audit.
- [ ] Request a work order using `COMP-L3-01` and `LINE-3`.
- [ ] Verify complete spoken read-back and `READBACK_IN_PROGRESS` before playback
      drains.
- [ ] Say “Okay”; verify `AMBIGUOUS`, zero new work orders, and no false success.
- [ ] Say “Confirm”; verify exactly one new persisted ID and matching source IDs.
- [ ] Repeat confirmation; verify the same ID is returned and no duplicate row.
- [ ] Test cancellation, modified proposal, stale playback token, and interrupted
      read-back using the non-billable backend tests.
- [ ] Record quiet/noise condition and speech/citation review outcomes honestly.
