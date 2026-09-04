# Portal receiver contract

The Oracle portal remains the system of record. The Recorder Agent temporarily
captures a flow and then synchronizes it back to the project that created the
pairing session.

## Required portal endpoints

1. `POST /api/copilot/projects/{project_id}/recorder-sessions`
   Creates a short-lived, single-project, single-user exchange token. The portal
   derives project authorization from the authenticated user; project identity
   is never accepted from the Recorder Agent alone.
2. `GET /api/recorder/sessions/{session_id}/context`
   Returns the project, environment, optional existing test case, allowed Fusion
   hosts, and supported contract versions.
3. `POST /api/recorder/sessions/{session_id}/drafts`
   Validates token, expiry, session ownership, project binding, schema, content
   hash, agent signature, size limits and `(agent_id, delivery_id)` uniqueness.
   In one transaction it creates or updates a DRAFT test case, creates a DRAFT
   automation flow version, records immutable recording lineage, and marks the
   delivery processed.

## Required behaviour

- Completing a recording automatically pushes it to the portal.
- Network failure leaves an encrypted local outbox item and retries with the
  same delivery ID.
- An identical retry returns `IDEMPOTENT_REPLAY` with the same portal IDs.
- A changed payload using an existing delivery ID is rejected.
- Imports can never create APPROVED, ACTIVE, or executable definitions.
- Portal users can pull an existing test case into the agent to add or replace
  its automation draft, but the existing approved version remains unchanged.
- Raw credentials, cookies and browser storage are never synchronized.
- The local copy is deleted after acknowledged import and configured retention.

The receiver should be integrated only after Claude's active portal changes are
complete. Until then, this specification and `portal_sync.py` are the stable
conflict-free integration seam.

