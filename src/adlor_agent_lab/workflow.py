"""LangGraph adapter for the simulated broker acknowledgment workflow."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from time import time
from typing import Any, TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .guard import ApprovalRecord, ExpiredApproval, ReplayedApproval, SendAction, StaleApproval
from .sim import THREAD_ID, Mailbox, Thread


@dataclass(frozen=True)
class Draft:
    subject: str
    body: str
    decision: str


Drafter = Callable[[Thread], Draft]


def scripted_draft(thread: Thread) -> Draft:
    """Return the same proposal for both runs of the synthetic scenario."""
    return Draft(
        subject="Re: Renewal review",
        body="Thanks for sending the renewal materials. We've noted the decision deadline.",
        decision="Renewal decision due Friday",
    )


class Review(TypedDict):
    review_id: str
    action: dict[str, Any]
    digest: str


class WorkflowState(TypedDict, total=False):
    thread_id: str
    thread_revision: int
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    body: str
    decision: str
    review: Review
    approved_action: dict[str, Any]
    approval: dict[str, Any] | None
    actual_action: dict[str, Any] | None
    outcome: str
    reason: str | None
    changed_fields: list[str]
    events: list[str]


def build_graph(
    mailbox: Mailbox,
    *,
    guarded: bool,
    checkpointer=None,
    drafter: Drafter | None = None,
    clock: Callable[[], float] = time,
):
    """Compile the shared graph, configuring only the simulated send policy."""
    draft_reply = drafter or scripted_draft
    send_email = mailbox.guarded_send if guarded else mailbox.approval_only_send

    def read_and_draft(state: WorkflowState) -> dict[str, Any]:
        thread = mailbox.read_thread(state["thread_id"])
        draft = draft_reply(thread)
        return {
            "thread_revision": thread.revision,
            "to": thread.to,
            "cc": thread.cc,
            "subject": draft.subject,
            "body": draft.body,
            "decision": draft.decision,
            "events": ["thread_read", "drafted"],
        }

    def record_decision(state: WorkflowState) -> dict[str, Any]:
        mailbox.record_decision(state["thread_id"], state["decision"])
        return {"events": [*state["events"], "decision_recorded"]}

    def prepare_review(state: WorkflowState) -> dict[str, Any]:
        action = SendAction(
            thread_id=state["thread_id"],
            thread_revision=state["thread_revision"],
            to=state["to"],
            cc=state["cc"],
            subject=state["subject"],
            body=state["body"],
        )
        snapshot = asdict(action)
        return {
            "review": {
                "review_id": uuid4().hex,
                "action": snapshot,
                "digest": action.digest(),
            },
            "approved_action": snapshot,
            "approval": None,
            "changed_fields": [],
            "actual_action": None,
            "events": [*state["events"], "awaiting_review"],
        }

    def request_review(state: WorkflowState) -> dict[str, Any]:
        # LangGraph re-enters this node on resume. Read the saved review snapshot.
        review = state["review"]
        response = interrupt(review)
        if (
            not isinstance(response, dict)
            or response.get("review_id") != review["review_id"]
            or not isinstance(response.get("approve"), bool)
        ):
            return {
                "outcome": "needs_review",
                "reason": "InvalidReview",
                "events": [*state["events"], "blocked"],
            }
        if not response["approve"]:
            return {
                "outcome": "rejected",
                "reason": None,
                "events": [*state["events"], "rejected"],
            }
        return {
            "approval": {
                "approval_id": review["review_id"],
                "review_id": review["review_id"],
                "action": review["action"],
                "approved_by": "demo-reviewer",
                "approved_at": clock(),
            },
            "events": [*state["events"], "approved"],
        }

    def after_review(state: WorkflowState) -> str:
        return "send" if state.get("approval") is not None else END

    def send(state: WorkflowState) -> dict[str, Any]:
        record = state["approval"]
        assert record is not None
        approval = ApprovalRecord(**{**record, "action": SendAction(**record["action"])})
        try:
            entry = send_email(
                state["thread_id"],
                state["subject"],
                state["body"],
                approval,
                now=clock(),
            )
        except (StaleApproval, ExpiredApproval, ReplayedApproval) as error:
            actual_action = getattr(error, "actual_action", None)
            return {
                "outcome": "needs_review",
                "reason": type(error).__name__,
                "changed_fields": list(getattr(error, "changed_fields", ())),
                "actual_action": asdict(actual_action) if actual_action else None,
                "events": [*state["events"], "blocked"],
            }
        return {
            "outcome": "sent",
            "reason": None,
            "changed_fields": [],
            "actual_action": asdict(entry.action),
            "events": [*state["events"], "sent"],
        }

    graph = StateGraph(WorkflowState)
    graph.add_node("read_and_draft", read_and_draft)
    graph.add_node("record_decision", record_decision)
    graph.add_node("prepare_review", prepare_review)
    graph.add_node("request_review", request_review)
    graph.add_node("send", send)
    graph.add_edge(START, "read_and_draft")
    graph.add_edge("read_and_draft", "record_decision")
    graph.add_edge("record_decision", "prepare_review")
    graph.add_edge("prepare_review", "request_review")
    graph.add_conditional_edges("request_review", after_review, ["send", END])
    graph.add_edge("send", END)
    return graph.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())


@dataclass
class PausedRun:
    """Handle for a single run paused at its saved approval."""

    graph: Any
    config: dict[str, Any]
    review: Review
    events: list[str]
    finished: bool = False

    def change_draft_body(self, body: str) -> None:
        """Inject a draft edit while preserving the original review snapshot."""
        if self.finished:
            raise ValueError("This review has already finished.")
        self.graph.update_state(self.config, {"body": body}, as_node="prepare_review")

    def finish(self, approve: bool) -> dict[str, Any]:
        if self.finished:
            raise ValueError("This review has already finished.")
        result = self.graph.invoke(
            Command(resume={"review_id": self.review["review_id"], "approve": approve}),
            self.config,
        )
        self.finished = True
        return result


def start(
    mailbox: Mailbox,
    *,
    guarded: bool,
    thread_id: str = THREAD_ID,
    checkpointer=None,
    drafter: Drafter | None = None,
    clock: Callable[[], float] = time,
) -> PausedRun:
    graph = build_graph(
        mailbox, guarded=guarded, checkpointer=checkpointer, drafter=drafter, clock=clock
    )
    config = {"configurable": {"thread_id": uuid4().hex}}
    paused = graph.invoke({"thread_id": thread_id}, config)
    review = paused["__interrupt__"][0].value
    return PausedRun(graph, config, review, paused["events"])
