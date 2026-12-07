# "To handle", "Since your last visit" and the ledger line of `journey/1`

Three keys of the `journey` read (`hypotrail journey --study DIR --json`, ADR 0010), computed at read from the Study's records and
never stored (T19d, chadlis/hypotrail#452). The code is `src/hypotrail/ml/tabular/handle.py`; the end-to-end tests are
`tests/test_journey_todo.py`. Each key ports a piece of the pinned old engine (`4ef4925`), named below. The panel draws them with its
own copy (`media/copy/page.ts`, the old English strings); the `text` of an item is the old engine's sentence for the person and the
chat, never reworded.

## `todo`: "To handle"

A list, empty when nothing blocks; the panel draws no block then. It is in every part of the read, the chat's `--part pause`
included: the guide stops on it (its rule 10). Whether a writer is alive is read only when an Attempt is recorded running, with
the probe `status` uses (a shared lock taken and dropped at once), taken before the Attempts are read again; a read of a Study with
no running Attempt probes nothing. The probe covers the whole Study: while any writer is alive, no running Attempt is listed. The
items come in this order, at most one per kind:

| `kind` | `anchor` | When | Fields |
|---|---|---|---|
| `execution` | `todo:execution` | an Attempt is recorded `running` and no live writer holds the Study (the old `suspected_interrupted`), or `recover` recorded it `interrupted` and no later Attempt has run the same Configuration on the same Partition or named it `retry_of` (the old `interrupted`, kept until a new run) | `runs`: one per such Attempt, oldest first |
| `deliverables` | `todo:deliverables` | an entry of `journey.deliverables` reads `stale` or `failed` (T19e records them; until then never) | `artifacts`: `[{name, status, write_sequence, message}]` |
| `reopened` | `todo:reopened` | a Decision that came back (ADR 0010, decision 2): the latest Decision of a journey step no longer applies, or `steps.list` flags the step `reopened` | `decisions`: one per such step, in step order |

- A run, `runs[]`: `execution_id` (the Attempt id), `activity` (the old activity: `fit.baseline`, `fit.linear`, `fit.variant`,
  `final_test.evaluation`, or `other`), `step` (the journey step that runs it, or null), `state` (`suspected` or `interrupted`, the
  old states the panel draws as "Interrupted run"), `recoverable` (true while `recover` can record it) and `text`: the old
  `guide_status.outcome_unknown` sentence for `suspected`, `acknowledge_interruption` for `interrupted`.
- A Decision that came back, `decisions[]`: `step`, `n`, `name`, and `text`: `guide_status.reconfirm` ("Your answer on {decision}
  must be confirmed again: …"), or `guide_status.conclusion_outdated` for the conclusion. The old panel had no such item (it showed
  the step in "Now"); spec v2 section 5.1 adds it.
- Not derived yet, because no record of this Track holds them: the old `sources` (changed sources), `integrity` (a result that failed
  its integrity check) and `checks` (the deliverables' checks) items.

## `since`: "Since your last visit"

A list of the writes that ended after the Write sequence given with `--since N` (the entries `status --since N` lists), oldest
first, at most the 50 newest (the old digest's bound). It is filled for `--part path` and `--part all` only, and is `[]` without
`--since`. One item per `end` entry of the write journal (a writer killed before its `end` entry adds none):

| Key | Value |
|---|---|
| `write_sequence` | the position of the write's `end` entry |
| `request_id` | the write's request ID, as the journal records it (null for a command without one) |
| `kind` | the old digest kind: `confirmed` (a Decision), `result_added`, `result_replaced` (the same analysis, Configuration, Assessment or Comparison computed again), `run_interrupted` (`recover`), `run_failed`, `other` (`init`, a refused write, another command) |
| `step` | the journey step a Decision answers, else null |
| `activity`, `column` | the old activity and its column for a computed result, else null. An exploration's analysis and column are read from the record's bounded metadata (`explorations.read_header`, which stops before its values; the guard of `tests/test_explore.py` checks that no value is read). The data card, which the old digest did not list, and an exploration whose metadata cannot be verified read "An analysis was computed.", the old words for an activity the digest does not name. An Attempt validated on the final test (`bounds.validation` `final_test`) is `final_test.evaluation`, and so are the Assessments and the Comparison that record an Exposure |
| `from_panel` | true when the Decision's words came from the panel (its level is `panel`) |
| `text` | the old digest sentence for the person (`junior_templates`, else `templates`), with its effect: "{Decisions} needs confirmation again: {cause}." when the write sent Decisions back |
| `engine_text` | the old digest sentence written for the agent (`templates`, with `activity_fallback` for an activity the digest does not name), with the agent's effect |

Limits of the port. The old effect sentences `refit`, `stale` and `nothing_refitted` read the old per-revision invalidation
records, which this Study does not keep; only `reconfirm_*` is given. It is derived from the current records (the Decisions that no
longer apply because of what the write recorded, or the steps now reopened that depend on the step a Decision answered), so an
item's effect sentence disappears once the Decision is confirmed again. A run started from the panel is not marked (`from_panel`
reads the Decisions' level only), and the old `confirmed_delegated` and `confirmed_automatic` sentences have no case yet.

The reference records proposals; this Study records none (a pause is read, not stored), so "Since your last visit" counts fewer
changes than the reference's digest at the same state. The panel's count is its own: the number of items.

## `ledger.lines`: the ledger line of the path

`ledger.target_looks` (T14) is unchanged: the explorations that read the target. `ledger.lines` holds the counts of the old ledger
line (`panel_digest.ledger`), in its order, for `--part path` and `--part all` (`[]` in the chat's `--part pause`, which keeps its bound):

| `id` | Fields |
|---|---|
| `final_test` | `openings`: each Decision `journey:final_test` followed by an Attempt validated on the final test before the next such Decision (0 before the first); `max` (1); absent when the Workload seals no final test |
| `target_looks` | `eda`: each exploration that read the target, the step-1 sample apart, plus one development diagnostics look for each of the Models and Model choice steps once it holds results (`governance.ledger` counted each `diag.regression` run); `sample`: the data card's explorations (`explore --analysis=data_card`, its eight sampled rows), read from their bounded metadata; `total`. The diagnostics looks are a rule, not a record: this Track computes the development diagnostics at read and records no look for them; the rule counts the two runs of `diag.regression` the old engine made. |
| `configurations` | `tried`: the Configurations fitted on `dev` besides `mean_baseline`, the final test's Attempts apart; `reference`: whether `mean_baseline` was fitted |

At the 18 kept states every count equals the twin's but `sample`: the journey's step-1 pause plans no command (its `then.commands`
is empty), so no `explore --analysis=data_card` is recorded and `sample` is 0 where the reference shows 1 ("one of them the
preview"). Recording that look means planning the data card's exploration at step 1 (the step wiring of T19 and the data card of
T14b), which moves the Write sequence of every later kept state; `tests/test_explore.py` shows the count once it is recorded.

## `--part audit`: what was done so far

`journey --study DIR --part audit --json` reads the write journal and the Decisions, and nothing else: one line per write, in write order
(`src/hypotrail/core/audit.py` gives the keys; the end-to-end tests are `tests/test_journey_audit.py`). It is not a port of the old
engine: the old digest had no such list. Each entry of the write journal carries `recorded_at`, the time its writer declared, outside the
identity of the records; a line's time is that of its `end` entry, and null for an entry written before entries carried one. A Decision's
`automation_review` reads the automation review queue: `waiting` for a journey default until a later human Decision of its step both cites
it and carries the person's words, `reviewed` once one does, and `superseded` once a later Decision of its step took its place without reviewing it (a redone default, or the person's own answer that does not cite it). `step_applies` is false for a journey Decision the steps no longer hold (a later Decision of its step, or of a step it depends on, took its place), true while they hold it, and null outside the journey's steps or when the steps cannot be read. The read takes no lock, so a write with no `end` entry yet (`end_sequence` and
`outcome` null) is either still running or was killed before its last write. The read also gives `automation_mode`, the mode the Study
recorded at its creation (`init --automation`), or null when it recorded none; the decision authority of each Decision is not recorded yet.
The chat relays these lines when asked what was done so far (the guide's rule in section 3).
