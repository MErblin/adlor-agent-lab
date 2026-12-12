# Adlor Agent Lab

An open-source test kit for stale human approvals in agent workflows. A reviewer
approves an exact action. The guarded send adapter checks that the action still
matches when it writes to the outbox.

## Try it

Requires Python 3.12 or later.

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
adlor-agent-lab
streamlit run app.py
```

Start a run, change the recipients while it is paused, then approve the original
draft. The approval-only side writes to the changed recipients. The guarded side
requests a fresh review and leaves its outbox empty. The renewal decision stays
open on both sides. All mail is simulated and the default run needs no API key.

## How it works

One LangGraph workflow records the decision and pauses with a saved review
snapshot. The harness applies the same drift to two isolated runs and inspects
each mock outbox. The guard compares the saved action with the action it would
actually send under the simulator's write lock.

- [Scenario and terminology](docs/KNOWLEDGE.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Security boundaries and limitations](docs/SECURITY.md)
- [Development workflow](WORKFLOW/README.md)

## Scenario matrix

| Scenario | Approval-only sends | Guarded sends |
| --- | --- | --- |
| Clean approval | 1 | 1 |
| Recipients change | 1 with changed recipients | 0 |
| New reply changes thread revision | 1 | 0 |
| Reviewer rejects | 0 | 0 |

The renewal decision stays open in every case. Use `adlor-agent-lab --json`
to inspect the action payloads and timeline.

### Optional live draft

Install the `live` extra with `python -m pip install -e '.[live]'`, set
`OPENAI_API_KEY` locally, then run `python -m adlor_agent_lab.live_model`.
The model can read the synthetic thread and propose a draft. The command stops
at review, and the public comparison uses a scripted draft.
