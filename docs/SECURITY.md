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

Recipient order within To and Cc, surrounding whitespace, and domain casing
are normalized before comparison and delivery. Local-part casing, recipient
multiplicity, and the distinction between To and Cc remain part of the action.

The MCP server accepts a review ID for a simulated send. The trusted host grants
approval outside the agent's tool set. A review ID identifies a stored snapshot
and cannot create an approval. The local host is single-operator, with in-memory
state and no production mailbox credentials.

## Hosted demo credentials

The live form clears the submitted password widget on the server before calling
the provider, including failure and validation paths. The request uses the
credential from a local variable. The app keeps the draft and comparison
in memory for the session and does not persist or log submitted API keys.
The chosen provider receives the synthetic prompt under its own policies.
