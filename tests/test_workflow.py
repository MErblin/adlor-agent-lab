from langgraph.types import Command

from adlor_agent_lab.sim import THREAD_ID, Mailbox
from adlor_agent_lab.workflow import build_graph, start


def test_invalid_review_id_blocks_send():
    mailbox = Mailbox()
    graph = build_graph(mailbox, guarded=True)
    config = {"configurable": {"thread_id": "invalid-review"}}
    graph.invoke({"thread_id": THREAD_ID}, config)

    result = graph.invoke(
        Command(resume={"review_id": "different-review", "approve": True}),
        config,
    )

    assert result["outcome"] == "needs_review"
    assert result["reason"] == "InvalidReview"
    assert not mailbox.outbox


def test_resume_ignores_client_supplied_action_and_approval():
    mailbox = Mailbox()
    run = start(mailbox, guarded=True)

    result = run.graph.invoke(
        Command(
            resume={
                "review_id": run.review["review_id"],
                "approve": True,
                "action": {"to": ["unexpected@example.com"]},
                "approval": {"approved_by": "different-reviewer"},
            }
        ),
        run.config,
    )

    assert result["outcome"] == "sent"
    assert len(mailbox.outbox) == 1
    assert mailbox.outbox[0].action.digest() == run.review["digest"]
    assert result["approval"]["approved_by"] == "demo-reviewer"
