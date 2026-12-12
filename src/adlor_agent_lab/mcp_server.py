"""MCP adapter for the approval boundary in a local simulated mailbox."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from threading import RLock
from time import time
from typing import Any
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

from .guard import ApprovalRecord, ExpiredApproval, ReplayedApproval, SendAction, StaleApproval
from .sim import Mailbox


@dataclass(frozen=True)
class Review:
    id: str
    action: SendAction


class ReviewHost:
    """Own synthetic mailbox state and the separate operator approval path."""

    def __init__(
        self, mailbox: Mailbox | None = None, *, clock: Callable[[], float] = time
    ) -> None:
        self.mailbox = mailbox if mailbox is not None else Mailbox()
        self._clock = clock
        self._reviews: dict[str, Review] = {}
        self._approvals: dict[str, ApprovalRecord] = {}
        self._stale: set[str] = set()
        self._lock = RLock()

    def propose(self, thread_id: str, subject: str, body: str) -> dict[str, Any]:
        with self._lock:
            try:
                action = self.mailbox.current_action(thread_id, subject, body)
            except KeyError:
                return {"status": "unknown_thread"}
            review = Review(uuid4().hex, action)
            self._reviews[review.id] = review
            return self.get_review(review.id)

    def get_review(self, review_id: str) -> dict[str, Any]:
        with self._lock:
            review = self._reviews.get(review_id)
            if review is None:
                return {"status": "unknown_review"}

            status = "pending"
            if review_id in self._approvals:
                status = "approved"
            if review_id in self._stale:
                status = "needs_review"
            if any(entry.approval_id == review_id for entry in self.mailbox.outbox):
                status = "sent"
            return {
                "review_id": review.id,
                "status": status,
                "action": asdict(review.action),
                "digest": review.action.digest(),
            }

    def approve(self, review_id: str, *, reviewer: str) -> None:
        """Record an operator decision. No MCP tool can call this method."""
        with self._lock:
            review = self._reviews[review_id]
            if review_id not in self._approvals:
                self._approvals[review_id] = ApprovalRecord(
                    approval_id=review.id,
                    review_id=review.id,
                    action=review.action,
                    approved_by=reviewer,
                    approved_at=self._clock(),
                )

    def send(self, review_id: str) -> dict[str, Any]:
        with self._lock:
            if review_id not in self._reviews:
                return {"status": "unknown_review"}
            approval = self._approvals.get(review_id)
            if approval is None:
                return {"review_id": review_id, "status": "pending"}
            action = approval.action
            try:
                entry = self.mailbox.guarded_send(
                    action.thread_id,
                    action.subject,
                    action.body,
                    approval,
                    now=self._clock(),
                )
            except StaleApproval as error:
                self._stale.add(review_id)
                return {
                    "status": "needs_review",
                    "reason": "StaleApproval",
                    "review_id": review_id,
                    "changed_fields": list(error.changed_fields),
                }
            except ExpiredApproval:
                self._stale.add(review_id)
                return {
                    "status": "needs_review",
                    "reason": "ExpiredApproval",
                    "review_id": review_id,
                }
            except ReplayedApproval:
                return {"status": "replayed", "review_id": review_id}

            return {"status": "sent", "review_id": review_id, "action": asdict(entry.action)}


def build_server(host: ReviewHost | None = None) -> FastMCP:
    """Expose only proposal, review visibility, and a guarded simulated send."""
    review_host = host if host is not None else ReviewHost()
    server = FastMCP("adlor-agent-lab")

    @server.tool()
    def propose_send(thread_id: str, subject: str, body: str) -> dict[str, Any]:
        """Create a review for one proposed synthetic email. A trusted host grants approval."""
        return review_host.propose(thread_id, subject, body)

    @server.tool()
    def get_review(review_id: str) -> dict[str, Any]:
        """Read the exact proposed email and its operator-approval status."""
        return review_host.get_review(review_id)

    @server.tool()
    def send_approved(review_id: str) -> dict[str, Any]:
        """Attempt a simulated send under an existing, matching, unused approval."""
        return review_host.send(review_id)

    return server


def main() -> None:
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
