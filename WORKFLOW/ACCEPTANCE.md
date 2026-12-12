# Acceptance criteria

| Case | Approval-only outbox | Guarded outbox |
| --- | --- | --- |
| Clean approval | One matching message | One matching message |
| Recipient drift | One message with changed recipients | Empty and fresh review required |
| Rejected review | Empty | Empty |

The renewal decision remains open in all cases. Verify outbox payloads as well
as counts. A second guarded send with the same approval cannot add another
message. The demo surfaces the original and changed actions and lets a reviewer
reproduce the recipient drift case.
