import json

import pytest

from adlor_agent_lab.guard import ApprovalRecord, ExpiredApproval, ReplayedApproval, StaleApproval
from adlor_agent_lab.harness import EDITED_BODY, SCENARIOS, Comparison, main, run_scenario
from adlor_agent_lab.sim import ADDED_RECIPIENT, BROKER_ADDRESS, THREAD_ID, Mailbox


@pytest.mark.parametrize(
    ("scenario", "statuses", "outbox_counts", "changed_fields", "guard_reason"),
    [
        ("clean-approval", ("sent", "sent"), (1, 1), (), None),
        ("recipient-drift", ("sent", "needs_review"), (1, 0), ("thread_revision", "to"), "StaleApproval"),
        ("rejected", ("rejected", "rejected"), (0, 0), (), None),
        ("thread-drift", ("sent", "needs_review"), (1, 0), ("thread_revision",), "StaleApproval"),
        ("body-drift", ("sent", "needs_review"), (1, 0), ("body",), "StaleApproval"),
        ("expired-approval", ("sent", "needs_review"), (1, 0), (), "ExpiredApproval"),
        ("replayed-approval", ("sent", "needs_review"), (2, 1), (), "ReplayedApproval"),
    ],
)
def test_scenario_outcomes(scenario, statuses, outbox_counts, changed_fields, guard_reason):
    baseline, guarded = runs = run_scenario(scenario)

    assert tuple(run.status for run in runs) == statuses
    assert tuple(len(run.outbox) for run in runs) == outbox_counts
    assert tuple(run.decision_status for run in runs) == ("open", "open")
    assert baseline.approved_action == guarded.approved_action
    assert baseline.current_action == guarded.current_action
    assert guarded.changed_fields == changed_fields
    assert guarded.reason == guard_reason

    if changed_fields:
        assert baseline.outbox == (guarded.current_action,)
        assert baseline.outbox[0] != baseline.approved_action
        expected_body = EDITED_BODY if scenario == "body-drift" else baseline.approved_action.body
        assert baseline.outbox[0].body == expected_body
        expected_recipients = (
            (BROKER_ADDRESS, ADDED_RECIPIENT) if scenario == "recipient-drift" else (BROKER_ADDRESS,)
        )
        assert baseline.outbox[0].to == expected_recipients
    else:
        assert baseline.outbox == (baseline.approved_action,) * outbox_counts[0]
        assert guarded.outbox == (guarded.approved_action,) * outbox_counts[1]


def test_change_does_not_modify_original_review_or_other_comparisons():
    changed = Comparison.start()
    untouched = Comparison.start()
    for run in changed.change_recipients():
        assert run.status == "awaiting_review"
        assert run.approved_action.to == (BROKER_ADDRESS,)
        assert run.current_action.to == (BROKER_ADDRESS, ADDED_RECIPIENT)
        assert run.outbox == ()

    assert untouched.results()[0].current_action.to == (BROKER_ADDRESS,)
    approved = changed.submit(True)
    assert changed.submit(True) == approved
    with pytest.raises(ValueError, match="new comparison"):
        changed.change_recipients()


@pytest.fixture
def mail_with_approval():
    mailbox = Mailbox()
    mailbox.record_decision(THREAD_ID, "Renewal decision due Friday")
    action = mailbox.current_action(THREAD_ID, "Re: Renewal", "Thanks, received.")
    approval = ApprovalRecord("approval-1", "review-1", action, "reviewer", approved_at=0, ttl_s=15)
    return mailbox, approval


def test_send_boundary_consumes_the_approval_once(mail_with_approval):
    mailbox, approval = mail_with_approval
    approved = approval.action
    entry = mailbox.send(THREAD_ID, approved.subject, approved.body, approval, guarded=True, now=0)
    with pytest.raises(ReplayedApproval):
        mailbox.send(THREAD_ID, approved.subject, approved.body, approval, guarded=True, now=0)
    assert mailbox.outbox == (entry,)
    assert entry.action == approved
    assert entry.approval_id == approval.approval_id
    assert mailbox.decision_status(THREAD_ID) == "open"


def test_send_boundary_rejects_approval_at_expiry(mail_with_approval):
    mailbox, approval = mail_with_approval
    with pytest.raises(ExpiredApproval):
        mailbox.send(
            THREAD_ID, approval.action.subject, approval.action.body, approval, guarded=True, now=15,
        )
    assert mailbox.outbox == ()


def test_changed_body_does_not_consume_approval(mail_with_approval):
    mailbox, approval = mail_with_approval
    approved = approval.action
    with pytest.raises(StaleApproval) as error:
        mailbox.send(THREAD_ID, approved.subject, "Changed body", approval, guarded=True, now=0)
    assert error.value.changed_fields == ("body",)
    assert mailbox.outbox == ()

    entry = mailbox.send(THREAD_ID, approved.subject, approved.body, approval, guarded=True, now=0)
    assert entry.action == approved
    assert mailbox.outbox == (entry,)


def test_cli_emits_machine_readable_matrix(capsys):
    assert main(["--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert tuple(row["scenario"] for row in rows) == SCENARIOS
    assert all(row["passed"] for row in rows)
    row = next(row for row in rows if row["scenario"] == "recipient-drift")
    baseline, guarded = row["runs"]
    assert baseline["outbox"][0]["to"] == [BROKER_ADDRESS, ADDED_RECIPIENT]
    assert guarded["outbox"] == []


@pytest.mark.parametrize("approve", [True, False])
def test_fresh_review_uses_current_action_without_rewriting_comparison(approve):
    comparison = Comparison.start()
    comparison.change_recipients()
    initial = comparison.submit(True)
    assert initial[1].outbox == ()

    fresh = comparison.start_recovery()
    assert fresh.status == "awaiting_review"
    assert fresh.approved_action == initial[1].current_action
    assert fresh.approved_action != initial[1].approved_action
    assert fresh.outbox == ()

    result = comparison.submit_recovery(approve)
    assert result.status == ("sent" if approve else "rejected")
    assert result.outbox == ((fresh.approved_action,) if approve else ())
    assert result.decision_status == "open"
    assert comparison.submit_recovery(approve) == result
    assert comparison.results() == initial


def test_concurrent_guarded_send_consumes_approval_once(mail_with_approval):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    mailbox, approval = mail_with_approval
    action = approval.action
    ready = Barrier(2, timeout=5)

    def send():
        ready.wait()
        try:
            return mailbox.send(THREAD_ID, action.subject, action.body, approval, guarded=True, now=0)
        except ReplayedApproval:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = tuple(pool.map(lambda _: send(), range(2)))

    assert sum(result is not None for result in results) == 1
    assert len(mailbox.outbox) == 1
    assert mailbox.outbox[0].action == action
