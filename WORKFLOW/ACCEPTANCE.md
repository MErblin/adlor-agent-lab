# Verification and acceptance

Run `python -m pytest -q` and `adlor-agent-lab` before merging.

| Layer | Cases | Evidence |
| --- | --- | --- |
| Send boundary | Body changed, expired approval, sequential and concurrent replay | Actual outbox payload and count, changed fields, and whether an approval can still be used |
| LangGraph | Invalid review ID and client-supplied action override | Resume accepts only the matching review decision and uses checkpointed action data |
| Paired harness | Clean, recipients changed, new reply, and rejected | Exact outbox payload, send counts, and an open renewal decision |
| Fresh review | Approve, reject, and repeated submission | A new proposal is visible before the send, follows the latest thread, and leaves the original comparison intact |
| Streamlit | Start, inject recipient drift, approve, recover, isolate sessions, and reset | AppTest exercises the controls and checks rendered outcomes |
| CLI | JSON report | The machine-readable report agrees with the actual paired outcome |

Automated tests use synthetic data and scripted drafting. The optional OpenAI
adapter needs a provider key for a real end-to-end model run. The in-memory
simulator cannot establish production durability or provider delivery behavior.

The extended scenario matrix runs edited-body, expired-approval, and replay
cases against both policies. Equivalent recipient formatting preserves a review.
A meaningful recipient change increments the revision and requires fresh review.
MCP protocol tests exercise the guarded operation through a client, including
pending review, stale drift, fresh approval, and a second send attempt.
