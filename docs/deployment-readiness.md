# Hosted prototype verification

PlantPulse runs on Cloud Run with a public HTTPS landing page. Its optional server-side gate covers Live sessions and work-order endpoints. Reviewer access is distributed separately when the gate is enabled. [Open PlantPulse](https://plantpulse-qnotr7twya-uc.a.run.app/)

## Runtime configuration

| Component | Configuration |
| --- | --- |
| Gemini Live | Vertex AI, `gemini-live-2.5-flash-native-audio`, `us-central1` |
| Enterprise knowledge | Discovery Engine Search against the existing Gemini Enterprise application in `global` |
| Persistence | Firestore for pending actions, work orders, session metrics, and usage limits |
| Live use | One concurrent session, up to 180 seconds |
| Enterprise Search use | Five requests per session and 20 across the hosted demo |
| Demo gate | When enabled, validates access before opening a Live WebSocket or protected session data |

The service uses its runtime identity and Application Default Credentials. When the gate is enabled, the browser receives a protected session cookie after access validation.

## Observed checks

- The HTTPS landing page and JavaScript asset returned HTTP 200. The deployment health check reported the configured Live model, Enterprise Search, and Firestore.
- With the gate enabled in an earlier deployment check, an unauthenticated session-summary request returned HTTP 401. A WebSocket request without access was rejected before starting the Live runner.
- A separate access-flow check accepted a valid access credential and reported access granted from the hosted service.
- The December 6 submission-time status probe reported the gate disabled. The probe opened no voice session.
- The hosted end-to-end voice workflow was outside these checks. [Local voice observations](demo-observation-2026-12-06.md) · [Direct Enterprise Search validation](gemini-enterprise-integration.md)
