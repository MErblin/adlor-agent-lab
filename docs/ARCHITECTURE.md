# Architecture

The scenario harness drives two isolated copies of one LangGraph workflow.
Each reads a synthetic thread, drafts a reply, records the decision, saves a
review snapshot, and pauses. The harness can mutate the simulated mailbox
before resuming with the original review decision.

The approval-only adapter checks that a review was approved. The guarded
adapter validates the current send against the saved action within the mailbox
write operation. The harness reads each outbox and decision ledger. Streamlit
renders the same results the scenario runner inspects.

The guard and simulator are independent of LangGraph. Graph checkpoints and
simulated mail state are scoped to the run. The public demo uses scripted drafts.
