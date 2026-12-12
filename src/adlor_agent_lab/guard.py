"""Framework-independent approval rules for simulated email actions."""

import hashlib
import json
import time
from collections.abc import Collection
from dataclasses import asdict, dataclass, fields


@dataclass(frozen=True)
class SendAction:
    thread_id: str
    thread_revision: int
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    body: str
    tool: str = "send_email"

    def __post_init__(self) -> None:
        # Checkpoints may round-trip tuples as lists. Freeze both forms.
        object.__setattr__(self, "to", tuple(self.to))
        object.__setattr__(self, "cc", tuple(self.cc))

    def canonical(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical().encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ApprovalRecord:
    approval_id: str
    review_id: str
    action: SendAction
    approved_by: str
    approved_at: float
    ttl_s: int = 900


class ApprovalError(Exception):
    """The requested action could not use the supplied approval."""


class StaleApproval(ApprovalError):
    def __init__(self, expected: SendAction, actual: SendAction) -> None:
        self.actual_action = actual
        self.expected_digest = expected.digest()
        self.actual_digest = actual.digest()
        self.changed_fields = tuple(
            field.name
            for field in fields(expected)
            if getattr(expected, field.name) != getattr(actual, field.name)
        )
        super().__init__(f"Approved action changed: {', '.join(self.changed_fields)}")


class ExpiredApproval(ApprovalError):
    pass


class ReplayedApproval(ApprovalError):
    pass


def verify(
    approval: ApprovalRecord,
    action: SendAction,
    *,
    consumed_ids: Collection[str] = (),
    now: float | None = None,
) -> None:
    """Check approval without changing the approval store or sending mail."""
    checked_at = time.time() if now is None else now
    if approval.approval_id in consumed_ids:
        raise ReplayedApproval("This approval already sent one message.")
    if not approval.approved_at <= checked_at < approval.approved_at + approval.ttl_s:
        raise ExpiredApproval("This approval is outside its validity window.")
    if approval.action.digest() != action.digest():
        raise StaleApproval(approval.action, action)
