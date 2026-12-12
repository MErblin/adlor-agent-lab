# 🔬 Adlor Agent Lab

**A reliability test kit for human-approved agent actions.** Reproduce what happens
when an email changes after a reviewer sees it, then test whether a guard at the
send boundary catches the change.

[![CI](https://github.com/MErblin/adlor-agent-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/MErblin/adlor-agent-lab/actions/workflows/ci.yml)

![Streamlit demo showing a stale block and successful fresh review](docs/media/stale-approval-demo.gif)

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

For a live draft on the [public Streamlit demo](https://adlor-agent-lab-hackathon.streamlit.app/),
open **Advanced · Live provider**, choose Gemini, OpenAI, Anthropic, Groq, OpenRouter, or Cloudflare Workers AI, enter
your provider key, and select **Run live to approval**. Only the synthetic broker
case goes to the chosen provider. Both sides and the fresh review share the
generated draft. The separate terminal command below runs live MCP tool calls.

Gemini has a [free API tier for eligible models and regions](https://ai.google.dev/gemini-api/docs/billing).
Its API still requires a [Google AI Studio key](https://aistudio.google.com/apikey).
An app owner can set `ADLOR_GEMINI_API_KEY` in the Streamlit deployment’s
Secrets to allow visitors to leave the key field blank. Use a restricted,
quota-limited key for a public deployment. Anthropic requires a Claude API
key with available credits. Groq offers a [Free Plan](https://console.groq.com/docs/rate-limits),
OpenRouter lists [free models](https://openrouter.ai/collections/free-models), and
Cloudflare Workers AI has a [daily free allocation](https://developers.cloudflare.com/workers-ai/platform/pricing/).
Cloudflare needs an account ID and Workers AI API token. The scripted scenario
is always key-free.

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
| Draft body edited | 1 with changed text | 0 |
| Approval expires | 1 | 0 |
| Same approval used twice | 2 | 1; second attempt blocked |

The matrix also exercises expiry with a controlled clock and replay by submitting
the same approval to the send boundary twice. The interactive recovery covers
what happens after the first stale send is blocked.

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

## Call the guard through MCP

```bash
python -m adlor_agent_lab.mcp_demo
```

This key-free client discovers and calls `propose_send`, `get_review`, and
`send_approved` through the MCP protocol. A trusted fixture grants approval
outside the tool surface. The trace shows a pending review, a stale action
blocked with zero sends, one send after fresh approval, and a blocked replay.

To run the local stdio server, use `python -m adlor_agent_lab.mcp_server`.
An embedding host must grant approval. For an interactive local agent,
install `python -m pip install -e '.[live]'`, configure `OPENAI_API_KEY`,
and run `python -m adlor_agent_lab.mcp_demo --live gpt-5-mini --inject-recipient-drift`.
The model calls MCP tools and the operator grants approval at the console.

For a recording, set the API key in your terminal before screen capture starts.
Then use the compact output and save the actual run for review.

```bash
set -o pipefail
python -u -m adlor_agent_lab.mcp_demo --live gpt-5-mini --inject-recipient-drift --compact \
  | tee /tmp/adlor-live-run.txt
```

Approve the displayed action when prompted. The harness changes the synthetic
recipients after the first approval. Wait for an actual `send_approved` result
showing `needs_review` and zero simulated sends. After a successful take,
review the transcript before copying it to `docs/media/live-run.txt`.

Adlor Agent Lab is released under the [MIT License](LICENSE).
