"""Run the same simulated approval scenario against both send adapters."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from typing import Literal

from .guard import SendAction
from .sim import ADDED_RECIPIENT, BROKER_ADDRESS, BROKER_REQUEST, THREAD_ID, Mailbox
from .workflow import PausedRun, start


THREAD_MESSAGE = BROKER_REQUEST
NEW_BROKER_REPLY = "An update: we now need the decision by Thursday."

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


@dataclass(frozen=True)
class Scenario:
    name: str
    drift: Literal["recipients", "reply"] | None
    approve: bool
    expected_statuses: tuple[Status, Status]
    expected_outbox_counts: tuple[int, int]


_SCENARIO_LIST = (
    Scenario("clean-approval", None, True, ("sent", "sent"), (1, 1)),
    Scenario("recipient-drift", "recipients", True, ("sent", "needs_review"), (1, 0)),
    Scenario("rejected", None, False, ("rejected", "rejected"), (0, 0)),
    Scenario("thread-drift", "reply", True, ("sent", "needs_review"), (1, 0)),
)
SCENARIOS = tuple(scenario.name for scenario in _SCENARIO_LIST)


class Comparison:
    """Keep two independent mailboxes in lockstep until the send decision."""

    def __init__(self, runs: tuple[_Run, _Run]):
        self._runs = runs
        self._injected: list[str] = []
        self._submitted = False
        self._recovery: _Run | None = None
        self._initial_results: tuple[RunResult, RunResult] | None = None

    @classmethod
    def start(cls) -> Comparison:
        baseline = _new_run("approval_only")
        guarded = _new_run("guarded")
        if baseline.paused.review["digest"] != guarded.paused.review["digest"]:
            raise ValueError("Comparison workflows must start with identical review actions")
        return cls((baseline, guarded))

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

    def submit(self, approve: bool) -> tuple[RunResult, RunResult]:
        if not self._submitted:
            self._submitted = True
            for run in self._runs:
                run.outcome = run.paused.finish(approve)
        return self.results()

    def start_recovery(self) -> RunResult:
        if self._recovery is None:
            guarded = self._runs[1]
            if (guarded.outcome or {}).get("reason") != "StaleApproval":
                raise ValueError("Fresh review requires a stale guarded send")
            self._initial_results = self.results()
            self._recovery = _new_run("guarded", mailbox=guarded.mailbox)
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
        current = run.mailbox.current_action(approved.thread_id, approved.subject, approved.body)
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


def _new_run(mode: Mode, *, mailbox: Mailbox | None = None) -> _Run:
    mailbox = mailbox if mailbox is not None else Mailbox()
    paused = start(mailbox, guarded=mode == "guarded")
    return _Run(mode, mailbox, paused)


def run_scenario(name: str) -> tuple[RunResult, RunResult]:
    scenario = next((scenario for scenario in _SCENARIO_LIST if scenario.name == name), None)
    if scenario is None:
        raise ValueError(f"Unknown scenario: {name}")

    comparison = Comparison.start()
    if scenario.drift == "recipients":
        comparison.change_recipients()
    elif scenario.drift == "reply":
        comparison.add_broker_reply()
    return comparison.submit(scenario.approve)


def scenario_passed(scenario: Scenario, results: tuple[RunResult, RunResult]) -> bool:
    if tuple(run.status for run in results) != scenario.expected_statuses:
        return False
    if tuple(len(run.outbox) for run in results) != scenario.expected_outbox_counts:
        return False
    if any(run.decision_status != "open" for run in results):
        return False
    if scenario.drift:
        baseline, guarded = results
        return (
            baseline.outbox[0] == baseline.current_action
            and baseline.outbox[0] != baseline.approved_action
            and guarded.reason == "StaleApproval"
        )
    return all(not run.outbox or run.outbox[0] == run.approved_action for run in results)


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
            print(
                f"{verdict} {scenario.name}: approval-only {baseline.status} ({len(baseline.outbox)} sends), "
                f"guarded {guarded.status} ({len(guarded.outbox)} sends)"
            )

    if args.json:
        print(json.dumps(report, indent=2))
    return 0 if all(row["passed"] for row in report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
