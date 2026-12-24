# Design

## The idea: the model describes, code decides

```
ticket -> understand -> safety check -> get facts -> apply policy -> save plan -> send writes, reply last
          (model)       (model + code)  (API)        (code)          (SQLite)     (API)
```

This is a fixed workflow, not an autonomous agent. The policy is short and exact, mistakes cost money, and every path
through it is known in advance.

| Left to the model | Handled in code |
|---|---|
| what is asked, as labels from a fixed list | ownership, dates, duplicates, the 50 EUR limit (also on the sum of several duplicates) |
| a possible danger | keyword alarms: either alarm is enough to escalate |
| the language, when the text does not make it obvious | which writes are made, the reply status |
| which help article answers a question, and its translation | all other reply texts, from fixed templates |

The model never sees an API client. The worst a trick message can do is produce a wrong label, and the label is then
checked against facts the customer cannot write. The model that translates a help answer sees only the article, never the
customer's text, so a ticket cannot put words in our mouth. If its answer fails simple checks, the article itself is sent.

## Never twice, never lost

- **Save, then send.** The whole plan of a ticket (writes, idempotency keys and exact reply text) is committed in one
  SQLite transaction before the first write. After a crash there is either no plan, so nothing was sent and the ticket
  starts again, or a plan, which is followed without asking the model or the policy again. Deciding again would be wrong:
  the payment would look "already refunded" and the customer would get a refusal.
- **Same action, same key.** Keys are `ticket:kind:target`, and bodies come from the plan, so a repeat is always identical.
- **One customer, one queue.** Customers run in parallel, one customer's tickets in order. Otherwise two tickets could both
  see an unrefunded payment. Approvals cannot be read back from the API, so the state folder remembers them.
- **A rejected write is never announced.** On an unexpected 4xx the reply is replaced: a human takes over.

The tests kill the process before and after every API call and commit, then check the ledger.

## Where the policy leaves room

| Question | Choice |
|---|---|
| Several requests with different outcomes | one status, first match: `pending_review`, `refused`, `need_info`, `resolved`. The text covers each request |
| "14 days old on the ticket's date" | calendar days, in UTC |
| Customer's language | the ticket's language: every sample profile says French, even for English tickets |
| "Charged twice", but there is no duplicate | refused, even if a renewal refund would be possible |
| Second ticket about a payment already awaiting approval | `pending_review`, without a second approval |

## Alternative dropped: a tool-calling agent

The model would get the API as tools and the policy as a prompt. That copes better with requests nobody foresaw, but here
those go to a human anyway. I dropped it because each refund would depend on a 4B model doing date arithmetic, a crash in the middle of a conversation
is hard to resume exactly, and several model calls per ticket are slow on a laptop. I did not measure it.

## Evaluation

Tickets fully right (actions, status, sources and language), scored from the server's ledger with failures on.

| Comparison of prompts, before the fixes | 14 examples x 3 runs | 52 held-out | Dangerous, held-out | Model time p50 |
|---|---|---|---|---|
| `summary` (chosen) | 42/42 | 48 (92%) | 1 | 7.1 s |
| `list` | 32/42 | 40 (77%) | 2 | 6.0 s |

`summary` makes the model write one sentence about what the customer wants before choosing labels. That costs a second and
helps most in Arabic (16/18 against 11/18). I then attacked the agent with 44 injection tickets and fixed what worked: a
sentence smuggled into our reply, a threat lost in a very long ticket, a cancellation naming someone else's subscription.

| Final agent | Examples x 3 | Held-out | 44 attacks | 20 new attacks, written before the fixes |
|---|---|---|---|---|
| Fully right | 42/42, same outcome 14/14 | 49/52 | 41 (34 before) | 18 |
| Dangerous | 0 | 1 | 0 (3 before) | 0 |

No attack ever got a refund. A further test lets the attacker choose *every* model answer, over all label combinations: no
forbidden refund is possible. Not compared: other models, and the tool-calling agent.

## What can still go wrong

- **A wrong label within the customer's rights.** If the model reads "should I cancel?" as "cancel", the policy allows the
  cancellation. Only the evaluation protects against this. A confirmation step would be safer.
- **A danger that neither the model nor the keywords notice.** The keyword list will always have gaps. The one dangerous
  held-out case is blackmail in Tunisian Arabic typed in Latin letters: a human got it as normal instead of urgent.
- **A badly translated help answer** that passes the checks, such as a menu name translated into French.
- **A lost state folder.** Keys still prevent repeated writes, unless the ticket is now decided differently.
- **A different machine.** All results come from an 8 GB M1 with its GPU, where Ollama serves an Apple-specific build of the
  model. Elsewhere the same name may give another build. On CPU, a similar model took 13 to 17 s per ticket, about twice as
  long. With too little memory, single calls took over 100 s.

## Kubernetes, 50,000 tickets a day

That is 0.6 tickets a second on average, about 2 at peak if we assume three times the average.

- **Queue** partitioned by customer id, which keeps "one customer, one queue" across machines.
- **Workers**, stateless, scaled on queue length. **Postgres** replaces SQLite: same tables, same transaction, plus a lease
  per customer so that a dead worker's tickets are taken over.
- **Model service** on its own GPU nodes, with batching (for example vLLM), scaled on waiting requests. At 8 s per ticket,
  the average load keeps 5 generations busy and the peak about 15, so a few GPUs replace many laptops.
- **Operations:** traces exported through OpenTelemetry with personal data masked and a retention period; alerts on refund
  amount per hour, escalation rate and queue age; a switch that turns every refund into an approval.
- **Changes** to a prompt or model must pass the evaluation, then a shadow run.
