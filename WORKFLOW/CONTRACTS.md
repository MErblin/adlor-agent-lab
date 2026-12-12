# Component contracts

- The action is immutable and contains tool name, thread ID and revision,
  recipient lists, subject, and body.
- The review snapshot captures the action before pausing and provides a review ID.
  The resume input provides the review ID and decision. Approval is derived from
  the saved action.
- The mailbox builds the current send under its write lock. The guarded path
  verifies, records delivery, and consumes approval within that operation.
- The harness starts paired runs, applies the same scenario update, and submits
  the same review choice. Its results expose outbox and decision state to the UI.

## Fresh review

After the guarded run returns `StaleApproval`, `start_recovery()` starts a
new guarded checkpoint thread against the same mailbox. It returns the fresh
proposal before any send. `submit_recovery(approve)` confirms or rejects the
new review and returns the recovery result. A repeated submission returns the
existing result. `results()` continues to return the initial paired experiment.
