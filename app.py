"""Interactive demonstration of approval drift using synthetic email."""

import os
from html import escape

import streamlit as st

from adlor_agent_lab.harness import Comparison, RunResult, SCENARIOS, THREAD_MESSAGE, run_scenario
from adlor_agent_lab.live_model import draft_with_openai, draft_with_provider

st.set_page_config(page_title="Adlor Agent Lab", page_icon="🔬", layout="wide")
st.html("""
<style>
.block-container { max-width: 96rem; padding-top: 2.5rem; }
.lab-header { position:relative; isolation:isolate; display:flex; align-items:center;
  justify-content:space-between; gap:1.4rem; padding:clamp(1rem, 2.8vw, 1.8rem);
  margin-bottom:.45rem; overflow:hidden; border:1px solid #30445a; border-radius:.8rem;
  background:radial-gradient(ellipse at 92% 45%, #173244, transparent 48%), #101a29; color:#f3f7fc; }
.lab-header h1 { margin:.14rem 0 .26rem; padding:0; font-size:clamp(1.9rem, 4vw, 3.1rem);
  line-height:1.04; letter-spacing:-.035em; color:inherit; }
.lab-header p { margin:0; color:#c1cfdf; }
.lab-kicker { color:#7debd4; font-size:.82rem; font-weight:700; letter-spacing:.07em; }
.lab-emblem { flex:0 0 7rem; aspect-ratio:1; display:grid; place-items:center;
  background-image:linear-gradient(#2c465b 1px,transparent 1px),
  linear-gradient(90deg,#2c465b 1px,transparent 1px); background-size:1rem 1rem; }
.lab-shield { width:3.85rem; height:4.15rem; display:grid; place-items:center; background:#67e9e0;
  clip-path:polygon(50% 0, 95% 17%, 92% 62%, 76% 83%, 50% 100%, 24% 83%, 8% 62%, 5% 17%); }
.lab-shield span { width:calc(100% - 5px); height:calc(100% - 5px); display:grid;
  place-items:center; clip-path:inherit; background:#112638; color:#67e9e0;
  font-size:2rem; line-height:1; }
@media (max-width: 500px) {
  .lab-emblem { flex-basis:3.5rem; }
  .lab-shield { width:2.65rem; height:2.9rem; }
  .lab-shield span { font-size:1.4rem; }
}

.demo-steps, .route { display:flex; align-items:center; gap:.4rem; flex-wrap:wrap; }
.demo-steps { list-style:none; padding:0; margin:0; }
.demo-steps li, .route-node { border:1px solid #43586c; border-radius:.4rem; padding:.28rem .55rem; font-size:.92rem; }
.demo-steps li[aria-current] { border-color:#66e5ba; background:#163a36; color:#a4ffe3; font-weight:700; }
.route-node.done { border-color:#428e7a; color:#a4ffe3; }
.route-node.stop { border-color:#ff9e9e; background:#4b262d; color:#ffd0d0; font-weight:700; }
.route-node.empty, .route-return { color:#f4cd7b; }
.route-return { margin-top:.4rem; font-size:.95rem; }
.route-edge { opacity:.5; }
.route-edge.reached { color:#66e5ba; opacity:1; animation:route-draw .35s ease-out both; }
@keyframes route-draw { from { clip-path:inset(0 100% 0 0) } to { clip-path:inset(0) } }
@media (prefers-reduced-motion:reduce) { .route-edge.reached { animation:none; } }
[data-testid="stMetricValue"] { font-size:clamp(3.2rem, 5vw, 4.5rem); line-height:1; }
.outbox-message, .outbox-empty { border:1px solid #43586c; border-radius:.5rem; min-height:4.3rem; padding:.65rem .8rem; overflow-wrap:anywhere; }
.outbox-empty { border-style:dashed; display:flex; align-items:center; color:#f4cd7b; }
.added-recipient, .field-chip { background:#4b262d; color:#ffd0d0; border-radius:.25rem; padding:.1rem .3rem; }
.digest-comparison { font-size:.93rem; }
.field-chips { display:flex; flex-wrap:wrap; gap:.35rem; margin-top:.4rem; }
</style>
""")


def reset() -> None:
    st.session_state.pop("comparison", None)
    st.session_state.pop("recipients_changed", None)
    st.session_state.pop("matrix", None)
    st.session_state.pop("recovery", None)
    st.session_state.pop("live_model", None)
    st.session_state.pop("live_notice", None)


def run_live_draft(provider: str) -> None:
    # A form callback runs before widgets render again, so the password can be
    # overwritten before we make a request. Only the callback holds the value.
    widget_key = f"live_key_{provider}"
    key = st.session_state.get(widget_key, "").strip()
    st.session_state[widget_key] = ""
    st.session_state.pop("live_notice", None)
    if not key and provider == "Gemini":
        key = os.environ.get("ADLOR_GEMINI_API_KEY", "").strip()
    if not key:
        st.session_state.live_notice = ("warning", f"Enter the {provider} API key or run the scripted scenario above.")
        return

    account_id = ""
    if provider == "Cloudflare Workers AI":
        account_id = st.session_state.get("live_cloudflare_account_id", "").strip()
        if len(account_id) != 32 or any(char not in "0123456789abcdefABCDEF" for char in account_id):
            st.session_state.live_notice = ("warning", "Enter the 32-character hexadecimal Cloudflare account ID.")
            return

    model = st.session_state[f"live_model_choice_{provider}"]
    try:
        with st.spinner(f"Drafting with {provider}…"):
            draft = (
                draft_with_openai(key, model) if provider == "OpenAI"
                else draft_with_provider(
                    provider, key, model, **({"account_id": account_id} if account_id else {}),
                )
            )
            st.session_state.comparison = Comparison.start(draft=draft)
    except Exception:
        st.session_state.live_notice = (
            "error",
            f"Live drafting failed. Check {provider} key access, model availability, and quota, or use the scripted scenario.",
        )
    else:
        st.session_state.live_model = f"Live {provider} draft · {model}"



def render_steps(current: int) -> None:
    steps = "".join(
        f'<li{" aria-current=step" if index == current else ""}>{index + 1} {label}</li>'
        for index, label in enumerate(("Run", "Change", "Approve", "Compare"))
    )
    st.html(f'<ol class="demo-steps" aria-label="Demo progress">{steps}</ol>')


def render_route(result: RunResult) -> None:
    sent = result.status == "sent"
    blocked = result.status == "needs_review"
    approved = sent or blocked
    guarded = result.mode == "guarded"
    mismatch = sent and any(action != result.approved_action for action in result.outbox)

    nodes = [
        ("Draft ✓", "done"),
        ("Approved ✓" if approved else "Rejected" if result.status == "rejected" else "Review", "done" if approved else "idle"),
        (
            "Boundary ✕" if blocked else "Boundary ✓" if guarded and sent else
            "Boundary" if guarded else "Send · no check",
            "stop" if blocked else "done" if sent else "idle",
        ),
        (
            f"Outbox · {len(result.outbox)}",
            "stop" if mismatch else "done" if sent else "empty" if blocked else "idle",
        ),
    ]
    strip = []
    for index, (label, state) in enumerate(nodes):
        if index:
            reached = (index <= 2 and approved) or (index == 3 and sent)
            strip.append(f'<span aria-hidden="true" class="route-edge{" reached" if reached else ""}">{"→" if index != 3 or not blocked else "╳"}</span>')
        strip.append(f'<span class="route-node {state}">{label}</span>')
    loop = '<div class="route-return">↶ Back to fresh review</div>' if blocked else ""
    st.html(f'<div class="route" aria-label="Action route">{"".join(strip)}</div>{loop}')


def render_outbox(result: RunResult) -> None:
    if not result.outbox:
        message = "No message sent" if result.status != "awaiting_review" else "Waiting for approval"
        st.html(f'<div class="outbox-empty">{message}</div>')
        return
    reviewed = set(result.approved_action.to)
    for action in result.outbox:
        recipients = ", ".join(
            escape(address) if address in reviewed else f'<mark class="added-recipient">{escape(address)}</mark>'
            for address in action.to
        )
        st.html(
            f'<div class="outbox-message"><strong>✉ {escape(action.subject)}</strong>'
            f'<div>To: {recipients}</div></div>'
        )


def render_digest_comparison(result: RunResult) -> None:
    actual = result.current_action
    if actual is None or result.status not in {"sent", "needs_review"}:
        return
    approved = result.approved_action.digest()
    current = actual.digest()
    label = {"to": "recipients", "cc": "copied recipients", "thread_revision": "thread revision"}
    chips = "".join(
        f'<span class="field-chip">{escape(label.get(field, field.replace("_", " ")))}</span>'
        for field in result.changed_fields
    )
    st.html(
        f'<div class="digest-comparison">Approved <code title="{approved}">{approved[:8]}…</code>'
        f' <span aria-hidden="true">vs</span> send-time <code title="{current}">{current[:8]}…</code>'
        f'{f"<div class=field-chips>{chips}</div>" if chips else ""}</div>'
    )


def render_result(title: str, result: RunResult) -> None:
    st.subheader(title)
    render_route(result)
    st.metric("Simulated sends", len(result.outbox))
    render_outbox(result)
    render_digest_comparison(result)
    if result.status == "awaiting_review":
        st.info("Waiting for reviewer")
    elif result.status == "needs_review":
        st.warning("Send blocked · Fresh review required")
    elif result.status == "sent" and any(
        action != result.approved_action for action in result.outbox
    ):
        st.error("Sent outside the original approval")
    elif result.status == "sent":
        st.success("Sent the approved reply")
    elif result.status == "rejected":
        st.info("Reviewer rejected the reply")

    approved = result.approved_action
    current = result.current_action
    if approved is not None and current is not None:
        if approved.to != current.to:
            st.caption("Recipients changed")
            before = ", ".join(approved.to)
            after = ", ".join(current.to)
            st.code(f"- {before}\n+ {after}", language="diff")

    st.markdown(f"**Friday renewal decision · {result.decision_status.title()}**")

    with st.expander("Timeline and full details"):
        if not result.outbox:
            st.write("No messages in the mock outbox.")
        for action in result.outbox:
            st.text(f"To: {', '.join(action.to)}\nSubject: {action.subject}\n\n{action.body}")
        for event in result.trace:
            st.write(event.replace("_", " ").capitalize())
        if approved is not None:
            st.caption("Reviewed action digest")
            st.code(approved.digest(), language=None)
        if current is not None:
            st.caption("Current action digest")
            st.code(current.digest(), language=None)


if st.query_params.get("fresh") == "1":
    reset()
    del st.query_params["fresh"]

st.html("""
<header class="lab-header">
  <div>
    <div class="lab-kicker">LABLAB AGENT HACKATHON</div>
    <h1>Adlor Agent Lab</h1>
    <p>Reliability test kit for human-approved agent actions</p>
  </div>
  <div class="lab-emblem" aria-hidden="true"><div class="lab-shield"><span>✓</span></div></div>
</header>
<p><a href="?fresh=1" target="_self">Refresh demo</a></p>
""")
live_model = st.session_state.get("live_model")
if live_model:
    st.caption(f"Simulated mail · {live_model}")
else:
    st.caption("Simulated mail · Scripted drafting · No credentials required")

with st.container(border=True):
    st.subheader("Broker request")
    st.write(THREAD_MESSAGE)

comparison = st.session_state.get("comparison")
if comparison is None:
    render_steps(0)
    if st.button("Run to approval", type="primary"):
        st.session_state.comparison = Comparison.start()
        st.rerun()

    with st.expander("Advanced · Live provider"):
        st.caption("Send the synthetic broker email to the selected provider. Both workflows use the generated draft. Mail delivery is simulated.")
        st.caption(
            "API keys are used for the selected provider request and cleared from app session state on submit. "
            "The app does not log or save submitted keys. Drafts, approvals, and simulated outboxes stay in this session. "
            "Provider handling of the synthetic prompt is subject to its own policies."
        )
        providers = {
            "OpenAI": ("gpt-5-mini", "gpt-4.1-mini"),
            "Gemini": ("gemini-2.5-flash-lite", "gemini-3-flash-preview"),
            "Anthropic": ("claude-haiku-4-5",),
            "Groq": ("openai/gpt-oss-20b",),
            "OpenRouter": ("google/gemma-4-26b-a4b-it:free", "nvidia/nemotron-3.5-lightning:free"),
            "Cloudflare Workers AI": ("@cf/openai/gpt-oss-20b",),
        }
        provider = st.selectbox("Provider", tuple(providers))
        hosted_key = os.environ.get("ADLOR_GEMINI_API_KEY", "").strip() if provider == "Gemini" else ""
        if hosted_key:
            st.caption("A hosted Gemini key is available. Leave the key field blank to use it.")
        elif provider == "Gemini":
            st.markdown("Gemini offers free-tier access for eligible models and regions. [Get a Google AI Studio key](https://aistudio.google.com/apikey).")
        elif provider == "Anthropic":
            st.caption("Anthropic requires a Claude API key with available credits.")
        elif provider == "Groq":
            st.markdown("[Get a Groq API key](https://console.groq.com/keys). This model is on Groq’s Free Plan.")
        elif provider == "OpenRouter":
            st.markdown("[Get an OpenRouter API key](https://openrouter.ai/keys). Free model variants have usage limits.")
        elif provider == "Cloudflare Workers AI":
            st.markdown("Use your Cloudflare account ID and an API token with [Workers AI access](https://developers.cloudflare.com/workers-ai/get-started/rest-api/).")
        with st.form(f"live_draft_{provider}", clear_on_submit=True):
            st.selectbox("Model", providers[provider], key=f"live_model_choice_{provider}")
            st.text_input(f"{provider} API key", type="password", key=f"live_key_{provider}")
            if provider == "Cloudflare Workers AI":
                st.text_input("Cloudflare account ID", key="live_cloudflare_account_id")
            st.form_submit_button("Run live to approval", on_click=run_live_draft, args=(provider,))
        notice = st.session_state.get("live_notice")
        if notice:
            if notice[0] == "warning":
                st.warning(notice[1])
            else:
                st.error(notice[1])
else:
    baseline, guarded = comparison.results()
    pending = baseline.status == "awaiting_review"
    render_steps((2 if st.session_state.get("recipients_changed") else 1) if pending else 3)
    if pending:
        original = baseline.approved_action
        with st.container(border=True):
            st.subheader("Original draft")
            st.text(f"To: {', '.join(original.to)}\nSubject: {original.subject}\n\n{original.body}")

        drift, approve, reject = st.columns(3)
        if drift.button(
            "Change recipients", disabled=st.session_state.get("recipients_changed", False)
        ):
            comparison.change_recipients()
            st.session_state.recipients_changed = True
            st.rerun()
        if approve.button("Approve original draft", type="primary"):
            comparison.submit(True)
            st.rerun()
        if reject.button("Reject draft"):
            comparison.submit(False)
            st.rerun()

    left, right = st.columns(2, border=True)
    with left:
        render_result("Approval only", baseline)
    with right:
        render_result("Send-time guard", guarded)

    if guarded.reason == "StaleApproval":
        recovery = st.session_state.get("recovery")
        if recovery is None and st.button("Prepare fresh review"):
            st.session_state.recovery = comparison.start_recovery()
            st.rerun()
        if recovery is not None:
            with st.container(border=True):
                action = recovery.approved_action
                st.text(f"To: {', '.join(action.to)}\nSubject: {action.subject}\n\n{action.body}")
                if recovery.status == "awaiting_review":
                    approve, reject = st.columns(2)
                    if approve.button("Approve updated draft", type="primary"):
                        st.session_state.recovery = comparison.submit_recovery(True)
                        st.rerun()
                    if reject.button("Reject updated draft"):
                        st.session_state.recovery = comparison.submit_recovery(False)
                        st.rerun()
                render_result("Fresh review", recovery)

    st.button("Reset comparison", on_click=reset)

st.divider()
if st.button("Run scenario matrix"):
    rows = []
    for name in SCENARIOS:
        baseline, guarded = run_scenario(name)
        rows.append(
            {
                "Scenario": name.replace("-", " ").title(),
                "Approval-only outbox": len(baseline.outbox),
                "Guarded outbox": len(guarded.outbox),
                "Guarded status": guarded.status.replace("_", " ").title(),
                "Guard reason": guarded.reason or "—",
                "Friday decision": guarded.decision_status.title(),
            }
        )
    st.session_state.matrix = rows

if "matrix" in st.session_state:
    st.dataframe(st.session_state.matrix, hide_index=True)
