# Security boundaries

Only synthetic inbox and outbox data enter the demo. The model has read-only
access to context. A code-controlled send operation owns the outbox write.

Approval binds to the review snapshot, including recipients, subject, body,
thread identity, and revision. The guarded adapter checks the exact send
during the simulated write and rejects a reused approval. The SHA-256 digest
compares action content. Reviewer identity and authorization are application
responsibilities. The demo assumes a trusted local reviewer.

The in-memory simulator is a single-process example. Production delivery needs a
durable approval store, transaction or reservation semantics, provider idempotency
where available, and reconciliation when delivery is uncertain. Revision binding
can require another review even for an unrelated message. This protection applies
to the simulated mail write.
