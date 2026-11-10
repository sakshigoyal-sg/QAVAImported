# Stage C — evidence index

> **NOT YET POPULATED.** One row per captured artifact. **Redact** all credentials, tokens, session cookies,
> personal data and customer data before an artifact is saved or referenced here. Evidence files live under
> `security-assessment/stage-c-live/evidence/` (create when execution begins).

## Handling rules
- No passwords, bearer tokens, cookies or session ids in any file, screenshot or filename.
- Synthetic data only; redact anything that is not.
- Name files `SC-<area>-<id>-<short>.<ext>` and reference the matching `stage-c-test-coverage.csv` Test ID.

## Index (fill)

| Evidence ref | Test ID | Type | Captured (UTC) | Redaction confirmed | Description |
|---|---|---|---|---|---|
| _pending_ | | request/response · screenshot · HAR · DOM · CSV | | yes/no | |

## Chain of custody
Record who executed each test, the account **alias** used (never the credential), the tool, and the demo build
verdict in force at capture time (from `stage-c-deployment-verification.md`).
