# 🔬 Adlor Agent Lab

**A reliability test kit for human-approved agent actions.** Reproduce what happens
when an email changes after a reviewer sees it, then test whether a guard at the
send boundary catches the change.

[![CI](https://github.com/MErblin/adlor-agent-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/MErblin/adlor-agent-lab/actions/workflows/ci.yml)

## Try the experiment

Requires Python 3.12 or later. The demo uses a scripted draft and a synthetic inbox.

```bash
python -m pip install -e '.[dev]'
streamlit run app.py
```

1. **Run to approval** to see the broker acknowledgment and its original recipients.
2. **Change recipients**, then **Approve original draft**. The approval-only
   workflow writes to the changed recipients. The guarded workflow blocks the
   write and shows why the approval no longer applies.
3. **Prepare fresh review** to see a draft from the current thread. Approve it
   to produce one guarded send, or reject it to keep the guarded outbox empty.

The Friday renewal decision stays open. Sending an acknowledgment leaves the
business decision with the reviewer. All mail is simulated.

## Reproduce the results in the terminal

```bash
adlor-agent-lab
adlor-agent-lab recipient-drift --json
python -m pytest -q
```

| Scenario | Approval-only sends | Guarded sends |
| --- | ---: | ---: |
| Clean approval | 1 | 1 |
| Recipients change | 1 to changed recipients | 0 |
| New reply changes the thread revision | 1 | 0 |
| Reviewer rejects | 0 | 0 |

The CLI matrix captures the first decision. The interactive recovery and automated
tests cover what happens after a stale send is blocked.

## How it works

LangGraph checkpoints the exact draft, recipients, and thread revision before
pausing for human input. The harness injects the same change into two isolated
mailboxes. Inside its write lock, the guarded adapter compares the current action
to the reviewed snapshot and consumes the approval by recording the send.

A stale result starts a human feedback loop. The reviewer sees an updated proposal
and can approve or reject it. Every fresh approval has its own review ID.

- [Architecture and component boundaries](docs/ARCHITECTURE.md)
- [Security and production limits](docs/SECURITY.md)
- [Scenario and terminology](docs/KNOWLEDGE.md)
- [Development workflow](WORKFLOW/README.md)
- [Interface contracts](WORKFLOW/CONTRACTS.md)
- [Test matrix and acceptance criteria](WORKFLOW/ACCEPTANCE.md)

### Optional live draft

Install `python -m pip install -e '.[live]'`, set `OPENAI_API_KEY` locally, then
run `python -m adlor_agent_lab.live_model`. The model can read the synthetic
thread and propose a draft. The command stops at review. Run the scripted
comparison when evaluating the guard, so both workflows receive the same draft.

Adlor Agent Lab is released under the [MIT License](LICENSE).
