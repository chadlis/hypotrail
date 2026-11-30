# "To handle", "Since your last visit" and the ledger line of `journey/1`

Three keys of the `journey` read (`hypotrail journey --study DIR --json`, ADR 0010), computed at read from the Study's records and
never stored (T19d, chadlis/hypotrail#452). The code is `src/hypotrail/ml/tabular/handle.py`; the end-to-end tests are
`tests/test_journey_todo.py`. Each key ports a piece of the pinned old engine (`4ef4925`), named below. The panel draws them with its
own copy (`media/copy/page.ts`, the old English strings); the `text` of an item is the old engine's sentence for the person and the
chat, never reworded.

## `todo`: "To handle"

A list, empty when nothing blocks; the panel draws no block then. It is in every part of the read, the chat's `--part pause`
included: the guide stops on it (its rule 10). Whether a writer is alive is read only when an Attempt is recorded running, with the probe `status` uses (a shared lock taken and dropped at once); a read of a Study with no running Attempt probes nothing. The items come in this order, at most one per kind:

| `kind` | `anchor` | When | Fields |
|---|---|---|---|
| `execution` | `todo:execution` | an Attempt is recorded `running` and no live writer holds the Study (the old `suspected_interrupted`); it leaves the list once `recover` records it as interrupted | `runs`: one per such Attempt |
| `deliverables` | `todo:deliverables` | an entry of `journey.deliverables` reads `stale` or `failed` (T19e records them; until then never) | `artifacts`: `[{name, status, write_sequence, message}]` |
| `reopened` | `todo:reopened` | a step of `steps.list` is `reopened`: a Decision that came back | `decisions`: one per reopened step, in step order |

- A run, `runs[]`: `execution_id` (the Attempt id), `activity` (the old activity: `fit.baseline`, `fit.linear`, `fit.variant`,
  `final_test.evaluation`, or `other`), `step` (the journey step that runs it, or null), `state` (`suspected`, the old state the
  panel draws as "Interrupted run"), `recoverable` (always true here) and `text`, the old `guide_status.outcome_unknown` sentence.
- A Decision that came back, `decisions[]`: `step`, `n`, `name`, and `text`: `guide_status.reconfirm` ("Your answer on {decision}
  must be confirmed again: …"), or `guide_status.conclusion_outdated` for the conclusion.
- Not derived yet, because no record of this Track holds them: the old `sources` (changed sources), `integrity` (a result that failed
  its integrity check) and `checks` (the deliverables' checks) items.

## `since`: "Since your last visit"

A list of the writes that ended after the Write sequence given with `--since N` (the entries `status --since N` lists), oldest
first, at most the 50 newest (the old digest's bound). It is filled for `--part path` and `--part all` only, and is `[]` without
`--since`. One item per `end` entry of the write journal (a writer killed before its `end` entry adds none):

| Key | Value |
|---|---|
| `write_sequence` | the position of the write's `end` entry |
| `kind` | the old digest kind: `confirmed` (a Decision), `result_added`, `result_replaced` (the same analysis, Configuration, Assessment or Comparison computed again), `run_interrupted` (`recover`), `run_failed`, `other` (`init`, a refused write, another command) |
| `step` | the journey step a Decision answers, else null |
| `activity`, `column` | the old activity and its column for a computed result, else null |
| `from_panel` | true when the Decision's words came from the panel (its level is `panel`) |
| `text` | the old digest sentence for the person (`junior_templates`, else `templates`), with its effect: "{Decisions} needs confirmation again: {cause}." when the write sent Decisions back |
| `engine_text` | the old digest sentence written for the agent (`templates`), with the same effect |

The reference records proposals; this Study records none (a pause is read, not stored), so "Since your last visit" counts fewer
changes than the reference's digest at the same state. The panel's count is its own: the number of items.

## `ledger.lines`: the ledger line of the path

`ledger.target_looks` (T14) is unchanged: the explorations that read the target. `ledger.lines` holds the counts of the old ledger
line (`panel_digest.ledger`), in its order, for `--part path` and `--part all` (`[]` in the chat's `--part pause`, which keeps its bound):

| `id` | Fields |
|---|---|
| `final_test` | `openings` (1 once the final-test pill reads opened or changed, else 0) and `max` (1); absent when the Workload seals no final test |
| `target_looks` | `eda`: each exploration that read the target, the step-1 sample apart, plus one development diagnostics look for each of the Models and Model choice steps once it holds results (`governance.ledger` counted each `diag.regression` run); `sample`: the data card's sampled rows (`explore --analysis=data_card`); `total` |
| `configurations` | `tried`: the Configurations fitted on `dev` besides `mean_baseline`; `reference`: whether `mean_baseline` was fitted |

At the 18 kept states every count equals the twin's but `sample`: the walk's step 1 runs no `data_card` exploration, so `sample`
is 0 where the reference shows 1 ("one of them the preview").
