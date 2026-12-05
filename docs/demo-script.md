# PlantPulse 90–120 second demo script

This script is for the final controlled recording. The second owner-observed
Live run already demonstrated the voice-to-work-order path and persisted
`WO-0002` with five local synthetic source IDs. Replace bracketed fields with
the recording browser's observed values; do not add values from a target or
estimate. The current provider must be shown as `Local synthetic knowledge`.

| Time | Demonstration | Spoken / visible evidence |
|---|---|---|
| 0–10s | Show the PlantPulse dashboard | “PlantPulse helps a hands-busy maintenance technician speak, understand, and act.” Show `Synthetic demo data` and the current retrieval provider badge. |
| 10–30s | Start microphone and ask in Hinglish | “Line 3 ke compressor mein pressure drop ho raha hai, kya karun?” Show input transcript, first response audio metric, and English source cards. |
| 30–45s | Switch language and interrupt | Ask a short Hindi or English follow-up while PlantPulse is speaking. Show the output stopping, the new transcript, and the interruption event. |
| 45–60s | Show grounded sources | Point to document ID, version, approval status, section, supporting passage, and `synthetic://` source reference. Say that these are synthetic local documents unless the provider visibly says Enterprise. |
| 60–78s | Request the work order | Say “Iska work order bana do.” Use `COMP-L3-01` on `LINE-3` and show equipment validation, pending proposal, source IDs, and `READBACK_IN_PROGRESS`. The agent must not proceed from an unclear phrase such as `pressure job in`. |
| 78–92s | Demonstrate safety boundary | Let the complete audio read-back drain. Say “Okay.” Show `AMBIGUOUS` and no new work order. |
| 92–108s | Explicitly confirm | Say “Confirm.” Show the playback boundary, persisted work-order number, and confirmation-to-work-order metric. |
| 108–120s | Close with evidence | Show the actual persisted work order, retrieval audit, task metrics, and the Enterprise access limitation. Say that the StreamAssist adapter is present but unvalidated; do not call local retrieval Gemini Enterprise. |

If another Live run has not been approved, use the recorded owner-observed
workflow and label any unmeasured fields as unmeasured rather than staging a
new transaction.
