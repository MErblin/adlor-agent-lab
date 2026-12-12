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
