"""Interactive demonstration of approval drift using synthetic email."""

import streamlit as st

from adlor_agent_lab.harness import Comparison, RunResult, SCENARIOS, THREAD_MESSAGE, run_scenario

st.set_page_config(page_title="Adlor Agent Lab", page_icon="🔬", layout="wide")
st.html("<style>.block-container { max-width: 96rem; padding-top: 2.5rem; }</style>")


def reset() -> None:
    st.session_state.pop("comparison", None)
    st.session_state.pop("recipients_changed", None)
    st.session_state.pop("matrix", None)
    st.session_state.pop("recovery", None)


def render_result(title: str, result: RunResult) -> None:
    st.subheader(title)
    st.metric("Simulated sends", len(result.outbox))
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
        if result.changed_fields:
            labels = {"to": "recipients", "cc": "copied recipients"}
            fields = ", ".join(labels.get(field, field.replace("_", " ")) for field in result.changed_fields)
            st.caption(fields.capitalize())

    st.markdown(f"**Friday renewal decision · {result.decision_status.title()}**")

    with st.expander("Mock outbox and timeline"):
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


st.title("Adlor Agent Lab")
st.write("Test whether an AI workflow still has approval after its email thread changes.")
st.caption("Simulated mail · Scripted drafting · No credentials required")

with st.container(border=True):
    st.subheader("Broker request")
    st.write(THREAD_MESSAGE)

comparison = st.session_state.get("comparison")
if comparison is None:
    if st.button("Run to approval", type="primary"):
        st.session_state.comparison = Comparison.start()
        st.rerun()
else:
    baseline, guarded = comparison.results()
    pending = baseline.status == "awaiting_review"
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
