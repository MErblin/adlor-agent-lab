# Architecture

```mermaid
flowchart TD
    A["Harness starts two isolated runs"] --> B["Read thread and draft acknowledgment"]
    B --> C["Record open decision"]
    C --> D["Save action snapshot and pause"]
    D --> E["Reviewer approves or rejects"]
    E -->|Reject| X["Finish with empty outbox"]
    E -->|Approve| F["Send through configured mailbox policy"]
    F -->|Approval only| G["Record current send"]
    F -->|Guarded and matching| G
    F -->|Guarded and stale| H["Show changed fields and require fresh review"]
    H -->|Reviewer requests another proposal| B
```

The paired harness uses two mailboxes and distinct checkpoint threads. Both runs
start with the same reviewed action. The harness can change recipients or add a
reply while both are paused. Only the send policy differs.

| Component | Responsibility |
| --- | --- |
| `workflow.py` | Compile the shared LangGraph, draft, record the decision, persist the snapshot, and resume using the review ID and choice. |
| `guard.py` | Canonicalize actions, calculate digests, evaluate validity and replay, and report changed fields. It has no LangGraph dependency. |
| `sim.py` | Store immutable thread snapshots and outbox entries. Apply changes and validate and write under the same lock. |
| `harness.py` | Run paired scenarios, inspect actual outboxes, and start a separate guarded recovery run against the same mailbox after a stale block. |
| `app.py` | Hold a comparison per Streamlit session and render initial outcomes and fresh review independently. |
| `live_model.py` | Optionally draft with OpenAI and a read-only tool, then stop at review. |

## Feedback loop

A stale approval can be recovered by reading the current thread and preparing a
new review snapshot. This creates a new graph invocation and review ID, while
retaining the guarded mailbox and its decision ledger. The first comparison is
preserved for inspection. The current demo exposes one follow-up review per
comparison. The human still owns the decision about whether to send.

For engineering feedback, use the scenario CLI and CI to reproduce undesired
outcomes. Add a fixture for each distinct failure that changes the contract.
Model-quality evaluation is separate from the deterministic guard experiment.
