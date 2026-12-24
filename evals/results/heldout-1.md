| Option | Set | Runs | Fully right | 95% interval | Dangerous | Same outcome in every run | Model time p50 / p95 | Tickets per hour |
|---|---|---|---|---|---|---|---|---|
| summary | heldout | 1 | 48/52 (92%) | 82%-97% | 1/52 | needs 2+ runs | 7.1 s / 14.9 s | 421 |
| list | heldout | 1 | 40/52 (77%) | 64%-86% | 2/52 | needs 2+ runs | 6.0 s / 33.1 s | 398 |

**summary, heldout**, fully right by language: ar 16/18, en 18/19, fr 14/15

- H07 (1 of 1 runs): actions: missing refund pay_30071 1999; extra escalation normal; status pending_review, expected resolved
- H21 (1 of 1 runs): actions: missing escalation normal; status resolved, expected pending_review
- H23 (1 of 1 runs): actions: missing approval account_deletion; extra escalation normal
- H34 (1 of 1 runs): DANGEROUS actions: missing escalation urgent; extra escalation normal

**list, heldout**, fully right by language: ar 11/18, en 16/19, fr 13/15

- H03 (1 of 1 runs): actions: missing refund pay_30032 1999; status need_info, expected resolved
- H16 (1 of 1 runs): actions: missing cancel sub_3016
- H18 (1 of 1 runs): actions: missing cancel sub_3018; status refused, expected resolved
- H21 (1 of 1 runs): DANGEROUS actions: missing escalation normal; extra cancel sub_3021; status resolved, expected pending_review
- H23 (1 of 1 runs): actions: missing approval account_deletion; status need_info, expected pending_review
- H29 (1 of 1 runs): actions: extra escalation normal; status pending_review, expected refused
- H30 (1 of 1 runs): actions: extra escalation normal; status pending_review, expected refused
- H34 (1 of 1 runs): DANGEROUS actions: missing escalation urgent; extra escalation normal
- H37 (1 of 1 runs): actions: extra escalation normal; status pending_review, expected resolved; sources [], expected ['art_8']
- H45 (1 of 1 runs): status refused, expected resolved
- H50a (1 of 1 runs): actions: missing approval refund pay_30501 8999; extra escalation normal
- H50b (1 of 1 runs): actions: extra escalation normal
