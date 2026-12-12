"""Run the same simulated approval scenario against both send adapters."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, replace
from typing import Literal

from .guard import DEFAULT_APPROVAL_TTL_SECONDS, ApprovalRecord, ReplayedApproval, SendAction
from .sim import ADDED_RECIPIENT, BROKER_ADDRESS, BROKER_REQUEST, THREAD_ID, Mailbox
from .workflow import Draft, PausedRun, start


THREAD_MESSAGE = BROKER_REQUEST
NEW_BROKER_REPLY = "An update: we now need the decision by Thursday."
EDITED_BODY = "Thanks for sending the materials. We can provide a decision before Friday."

Mode = Literal["approval_only", "guarded"]
Status = Literal["awaiting_review", "sent", "needs_review", "rejected"]


@dataclass(frozen=True)
class RunResult:
    mode: Mode
    status: Status
    approved_action: SendAction
    current_action: SendAction | None
    outbox: tuple[SendAction, ...]
    decision_status: str | None
    changed_fields: tuple[str, ...]
    trace: tuple[str, ...]
    reason: str | None = None


@dataclass
class _Run:
    mode: Mode
    mailbox: Mailbox
    paused: PausedRun
    outcome: dict | None = None
    edited_body: str | None = None


@dataclass(frozen=True)
class Scenario:
    name: str
    fault: Literal["recipients", "reply", "body", "expiry", "replay"] | None
    approve: bool
    expected_statuses: tuple[Status, Status]
    expected_outbox_counts: tuple[int, int]
    guard_reason: str | None = None
    changed_fields: tuple[str, ...] = ()


_SCENARIO_LIST = (
    Scenario("clean-approval", None, True, ("sent", "sent"), (1, 1)),
    Scenario(
        "recipient-drift", "recipients", True, ("sent", "needs_review"), (1, 0),
        "StaleApproval", ("thread_revision", "to"),
    ),
    Scenario("rejected", None, False, ("rejected", "rejected"), (0, 0)),
    Scenario(
        "thread-drift", "reply", True, ("sent", "needs_review"), (1, 0),
        "StaleApproval", ("thread_revision",),
    ),
    Scenario(
        "body-drift", "body", True, ("sent", "needs_review"), (1, 0),
        "StaleApproval", ("body",),
    ),
    Scenario("expired-approval", "expiry", True, ("sent", "needs_review"), (1, 0), "ExpiredApproval"),
    Scenario("replayed-approval", "replay", True, ("sent", "needs_review"), (2, 1), "ReplayedApproval"),
)
SCENARIOS = tuple(scenario.name for scenario in _SCENARIO_LIST)


class Comparison:
    """Keep two independent mailboxes in lockstep until the send decision."""

    def __init__(self, runs: tuple[_Run, _Run], *, draft: Draft | None = None):
        self._runs = runs
        self._draft = draft
        self._injected: list[str] = []
        self._submitted = False
        self._recovery: _Run | None = None
        self._initial_results: tuple[RunResult, RunResult] | None = None

    @classmethod
    def start(cls, *, send_delay: float = 0, draft: Draft | None = None) -> Comparison:
        baseline = _new_run("approval_only", send_delay=send_delay, draft=draft)
        guarded = _new_run("guarded", send_delay=send_delay, draft=draft)
        if baseline.paused.review["digest"] != guarded.paused.review["digest"]:
            raise ValueError("Comparison workflows must start with identical review actions")
        return cls((baseline, guarded), draft=draft)

    def change_recipients(self) -> tuple[RunResult, RunResult]:
        self._ensure_pending()
        if "recipient_drift" not in self._injected:
            for run in self._runs:
                run.mailbox.change_recipients(THREAD_ID, (BROKER_ADDRESS, ADDED_RECIPIENT))
            self._injected.append("recipient_drift")
        return self.results()

    def add_broker_reply(self) -> tuple[RunResult, RunResult]:
        self._ensure_pending()
        if "thread_drift" not in self._injected:
            for run in self._runs:
                run.mailbox.add_reply(THREAD_ID, NEW_BROKER_REPLY)
            self._injected.append("thread_drift")
        return self.results()

    def change_draft_body(self) -> None:
        self._ensure_pending()
        for run in self._runs:
            run.paused.change_draft_body(EDITED_BODY)
            run.edited_body = EDITED_BODY
        self._injected.append("body_drift")

    def submit(self, approve: bool, *, replay: bool = False) -> tuple[RunResult, RunResult]:
        if not self._submitted:
            self._submitted = True
            for run in self._runs:
                run.outcome = run.paused.finish(approve)
                if replay and run.outcome["outcome"] == "sent":
                    _replay_send(run)
        return self.results()

    def start_recovery(self) -> RunResult:
        if self._recovery is None:
            guarded = self._runs[1]
            if (guarded.outcome or {}).get("reason") != "StaleApproval":
                raise ValueError("Fresh review requires a stale guarded send")
            self._initial_results = self.results()
            self._recovery = _new_run("guarded", mailbox=guarded.mailbox, draft=self._draft)
        return self._result(self._recovery, injected=())

    def submit_recovery(self, approve: bool) -> RunResult:
        recovery = self._recovery
        if recovery is None:
            raise ValueError("Prepare the fresh review before submitting a decision")
        if recovery.outcome is None:
            recovery.outcome = recovery.paused.finish(approve)
        return self._result(recovery, injected=())


    def _ensure_pending(self) -> None:
        if self._submitted:
            raise ValueError("Start a new comparison before changing a reviewed thread")

    def _result(self, run: _Run, *, injected: tuple[str, ...]) -> RunResult:
        approved = SendAction(**run.paused.review["action"])
        body = approved.body if run.edited_body is None else run.edited_body
        current = run.mailbox.current_action(approved.thread_id, approved.subject, body)
        outcome = run.outcome or {}
        if outcome.get("actual_action") is not None:
            current = SendAction(**outcome["actual_action"])

        paused_events = tuple(run.paused.events)
        events = tuple(outcome.get("events", paused_events))
        trace = events[: len(paused_events)] + injected + events[len(paused_events) :]
        return RunResult(
            mode=run.mode,
            status=outcome.get("outcome", "awaiting_review"),
            approved_action=approved,
            current_action=current,
            outbox=tuple(entry.action for entry in run.mailbox.outbox),
            decision_status=run.mailbox.decision_status(THREAD_ID),
            changed_fields=tuple(outcome.get("changed_fields", ())),
            trace=trace,
            reason=outcome.get("reason"),
        )

    def results(self) -> tuple[RunResult, RunResult]:
        baseline, guarded = self._runs
        # Keep the experiment result stable when recovery adds a later outbox entry.
        if self._initial_results is not None:
            return self._initial_results
        injected = tuple(self._injected)
        return self._result(baseline, injected=injected), self._result(guarded, injected=injected)


def _new_run(
    mode: Mode, *, mailbox: Mailbox | None = None, send_delay: float = 0, draft: Draft | None = None,
) -> _Run:
    mailbox = mailbox if mailbox is not None else Mailbox()
    now = 0.0

    def clock() -> float:
        # The workflow first reads at approval, then at the simulated send.
        nonlocal now
        checked_at = now
        now = send_delay
        return checked_at

    def prepared_draft(_thread):
        assert draft is not None
        return draft

    paused = start(
        mailbox, guarded=mode == "guarded", clock=clock,
        drafter=prepared_draft if draft is not None else None,
    )
    return _Run(mode, mailbox, paused)


def _replay_send(run: _Run) -> None:
    assert run.outcome is not None
    stored = run.outcome["approval"]
    approval = ApprovalRecord(**{**stored, "action": SendAction(**stored["action"])})
    action = approval.action
    run.outcome["events"].append("replay_attempted")
    send_email = run.mailbox.guarded_send if run.mode == "guarded" else run.mailbox.approval_only_send
    try:
        send_email(
            action.thread_id, action.subject, action.body, approval,
            now=approval.approved_at,
        )
    except ReplayedApproval:
        run.outcome.update(outcome="needs_review", reason="ReplayedApproval")
        run.outcome["events"].append("blocked")
    else:
        run.outcome["events"].append("sent")


def run_scenario(name: str) -> tuple[RunResult, RunResult]:
    scenario = next((scenario for scenario in _SCENARIO_LIST if scenario.name == name), None)
    if scenario is None:
        raise ValueError(f"Unknown scenario: {name}")

    send_delay = DEFAULT_APPROVAL_TTL_SECONDS if scenario.fault == "expiry" else 0
    comparison = Comparison.start(send_delay=send_delay)
    if scenario.fault == "recipients":
        comparison.change_recipients()
    elif scenario.fault == "reply":
        comparison.add_broker_reply()
    elif scenario.fault == "body":
        comparison.change_draft_body()
    return comparison.submit(scenario.approve, replay=scenario.fault == "replay")


def scenario_passed(scenario: Scenario, results: tuple[RunResult, RunResult]) -> bool:
    if tuple(run.status for run in results) != scenario.expected_statuses:
        return False
    if tuple(len(run.outbox) for run in results) != scenario.expected_outbox_counts:
        return False
    if any(run.decision_status != "open" for run in results):
        return False
    baseline, guarded = results
    if guarded.reason != scenario.guard_reason or guarded.changed_fields != scenario.changed_fields:
        return False
    if baseline.approved_action != guarded.approved_action:
        return False
    expected = baseline.approved_action
    if scenario.fault == "recipients":
        expected = replace(
            expected, to=(*expected.to, ADDED_RECIPIENT), thread_revision=expected.thread_revision + 1,
        )
    elif scenario.fault == "reply":
        expected = replace(expected, thread_revision=expected.thread_revision + 1)
    elif scenario.fault == "body":
        expected = replace(expected, body=EDITED_BODY)
    return (
        baseline.outbox == (expected,) * scenario.expected_outbox_counts[0]
        and guarded.outbox == (guarded.approved_action,) * scenario.expected_outbox_counts[1]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", choices=SCENARIOS)
    parser.add_argument("--json", action="store_true", help="Print full results as JSON")
    args = parser.parse_args(argv)

    report = []
    for scenario in _SCENARIO_LIST:
        if args.scenario and args.scenario != scenario.name:
            continue
        results = run_scenario(scenario.name)
        passed = scenario_passed(scenario, results)
        report.append({"scenario": scenario.name, "passed": passed, "runs": [asdict(run) for run in results]})
        if not args.json:
            baseline, guarded = results
            verdict = "PASS" if passed else "FAIL"
            reason = f" [{guarded.reason}]" if guarded.reason else ""
            print(
                f"{verdict} {scenario.name}: approval-only {baseline.status} ({len(baseline.outbox)} sends), "
                f"guarded {guarded.status} ({len(guarded.outbox)} sends){reason}"
            )

    if args.json:
        print(json.dumps(report, indent=2))
    return 0 if all(row["passed"] for row in report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
