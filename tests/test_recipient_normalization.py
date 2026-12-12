import pytest

from adlor_agent_lab.guard import ApprovalRecord, StaleApproval
from adlor_agent_lab.sim import BROKER_ADDRESS, THREAD_ID, Mailbox


@pytest.mark.parametrize(
    ("to", "cc"),
    [
        ((" finance@example.COM ", "broker@EXAMPLE.com"), (" team@EXAMPLE.COM ",)),
        (("finance@example.com", "broker@example.com"), ("team@example.com",)),
    ],
)
def test_equivalent_recipient_change_preserves_approval(to, cc):
    mailbox = Mailbox()
    mailbox.change_recipients(
        THREAD_ID, (BROKER_ADDRESS, "finance@example.com"), ("team@example.com",)
    )
    approved = mailbox.current_action(THREAD_ID, "Renewal", "Acknowledged.")
    approval = ApprovalRecord("a1", "r1", approved, "reviewer", 0)

    thread = mailbox.change_recipients(THREAD_ID, to, cc)
    entry = mailbox.guarded_send(THREAD_ID, "Renewal", "Acknowledged.", approval, now=1)

    assert thread.revision == approved.thread_revision
    assert entry.action == approved
    assert mailbox.outbox == (entry,)


def test_local_part_case_change_requires_fresh_review():
    mailbox = Mailbox()
    approved = mailbox.current_action(THREAD_ID, "Renewal", "Acknowledged.")
    approval = ApprovalRecord("a1", "r1", approved, "reviewer", 0)

    mailbox.change_recipients(THREAD_ID, ("Broker@example.com",))
    with pytest.raises(StaleApproval) as rejected:
        mailbox.guarded_send(THREAD_ID, "Renewal", "Acknowledged.", approval, now=1)

    assert set(rejected.value.changed_fields) == {"to", "thread_revision"}
    assert not mailbox.outbox
