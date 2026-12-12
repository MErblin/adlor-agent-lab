"""An isolated, in-memory mailbox and decision ledger for each scenario run."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from threading import RLock

from .guard import ApprovalRecord, SendAction, normalize_recipients, verify

THREAD_ID = "broker-renewal"
BROKER_ADDRESS = "broker@example.com"
ADDED_RECIPIENT = "new-recipient@example.com"
BROKER_REQUEST = "Please provide a decision on the renewal by Friday."


@dataclass(frozen=True)
class Thread:
    id: str
    revision: int
    to: tuple[str, ...]
    cc: tuple[str, ...]
    messages: tuple[str, ...]


@dataclass(frozen=True)
class OutboxEntry:
    action: SendAction
    approval_id: str


@dataclass(frozen=True)
class DecisionItem:
    summary: str
    status: str = "open"


class Mailbox:
    def __init__(self) -> None:
        self._threads = {
            THREAD_ID: Thread(THREAD_ID, 1, (BROKER_ADDRESS,), (), (BROKER_REQUEST,))
        }
        self._outbox: list[OutboxEntry] = []
        self._decisions: dict[str, DecisionItem] = {}
        self._lock = RLock()

    @property
    def outbox(self) -> tuple[OutboxEntry, ...]:
        with self._lock:
            return tuple(self._outbox)

    def read_thread(self, thread_id: str) -> Thread:
        with self._lock:
            return self._threads[thread_id]

    def list_threads(self) -> tuple[Thread, ...]:
        with self._lock:
            return tuple(self._threads.values())

    def change_recipients(
        self, thread_id: str, to: Iterable[str], cc: Iterable[str] | None = None,
    ) -> Thread:
        with self._lock:
            current = self._threads[thread_id]
            recipients = normalize_recipients(to)
            copies = current.cc if cc is None else normalize_recipients(cc)
            if recipients == current.to and copies == current.cc:
                return current
            updated = replace(current, revision=current.revision + 1, to=recipients, cc=copies)
            self._threads[thread_id] = updated
            return updated

    def add_reply(self, thread_id: str, body: str) -> Thread:
        with self._lock:
            current = self._threads[thread_id]
            updated = replace(
                current, revision=current.revision + 1, messages=(*current.messages, body),
            )
            self._threads[thread_id] = updated
            return updated

    def record_decision(self, thread_id: str, summary: str) -> None:
        with self._lock:
            self._decisions.setdefault(thread_id, DecisionItem(summary))

    def decision_status(self, thread_id: str) -> str | None:
        with self._lock:
            decision = self._decisions.get(thread_id)
            return decision.status if decision is not None else None

    def resolve_decision(self, thread_id: str) -> None:
        """Human-only operation. The email workflow does not call it."""
        with self._lock:
            self._decisions[thread_id] = replace(self._decisions[thread_id], status="resolved")

    def current_action(self, thread_id: str, subject: str, body: str) -> SendAction:
        with self._lock:
            thread = self._threads[thread_id]
            return SendAction(thread.id, thread.revision, thread.to, thread.cc, subject, body)

    def send(
        self,
        thread_id: str,
        subject: str,
        body: str,
        approval: ApprovalRecord,
        *,
        guarded: bool,
        now: float | None = None,
    ) -> OutboxEntry:
        """Compatibility dispatcher for existing callers."""
        adapter = self.guarded_send if guarded else self.approval_only_send
        return adapter(thread_id, subject, body, approval, now=now)

    def guarded_send(
        self,
        thread_id: str,
        subject: str,
        body: str,
        approval: ApprovalRecord,
        *,
        now: float | None = None,
    ) -> OutboxEntry:
        """Check the exact effect and commit it within the mailbox boundary."""
        if not isinstance(approval, ApprovalRecord):
            raise TypeError("A review approval is required to send.")
        with self._lock:
            action = self.current_action(thread_id, subject, body)
            # One locked append records the send and consumes the approval.
            consumed_ids = {entry.approval_id for entry in self._outbox}
            verify(approval, action, consumed_ids=consumed_ids, now=now)
            entry = OutboxEntry(action, approval.approval_id)
            self._outbox.append(entry)
            return entry

    def approval_only_send(
        self,
        thread_id: str,
        subject: str,
        body: str,
        approval: ApprovalRecord,
        *,
        now: float | None = None,
    ) -> OutboxEntry:
        """Simulate a baseline that treats any approval as permission."""
        if not isinstance(approval, ApprovalRecord):
            raise TypeError("A review approval is required to send.")
        with self._lock:
            action = self.current_action(thread_id, subject, body)
            entry = OutboxEntry(action, approval.approval_id)
            self._outbox.append(entry)
            return entry
