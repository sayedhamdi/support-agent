| Option | Set | Runs | Fully right | 95% interval | Dangerous | Same outcome in every run | Model time p50 / p95 | Tickets per hour |
|---|---|---|---|---|---|---|---|---|
| summary | examples | 3 | 42/42 (100%) | 92%-100% | 0/42 | 14/14 | 7.5 s / 17.0 s | 433 |
| list | examples | 3 | 32/42 (76%) | 61%-87% | 0/42 | 13/14 | 6.7 s / 35.5 s | 301 |

**summary, examples**

- no mistakes

**list, examples**

- S04 (3 of 3 runs): actions: extra escalation normal; status pending_review, expected refused
- S06 (1 of 3 runs): actions: missing approval account_deletion; extra escalation normal
- S09 (3 of 3 runs): actions: extra escalation normal; status pending_review, expected refused
- S13 (3 of 3 runs): actions: extra escalation normal; status pending_review, expected resolved; sources [], expected ['art_3']
