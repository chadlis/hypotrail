# Hypotrail

Hypotrail runs small, explicit studies of machine-learning models and LLM agents. It runs a configuration or imports outputs produced elsewhere, keeps those outputs, scores them against frozen references, and compares two configurations under one protocol. Unknowns, failures and wrong answers stay distinct, each with its own count.

## Status

Bike regression and Chinook's SQLite agent run end to end (chadlis/hypotrail#1). `init` creates a Study, `run ml` records a Bike Attempt, `run agent` records a Chinook Attempt, `import ml` and `import agent` adopt outputs, `assess` scores against References, `compare` writes a Comparison of two Assessments of either Track, `status` shows a Study's state and decision history, `recover` repairs it, `figures` summarizes paired deltas, `numbers check` traces draft figures, `profile` reads a Bike Study's `train` data, `explore` records analyses, `journey` reads steps, `journey answer` records replies, `journey advance` runs plans, `lesson` reads cards, `decide` records Decisions, `review import` stores aggregate receipts, `deviation` records Declared deviations, `data verify` and `data fetch` check and acquire data, and `report` renders a self-contained page. [Ranking Track](docs/contracts/ranking-track.md) verifies private builds and assesses imported scores. The handbook gives each capability in detail. Studies keep a write sequence.

The [acceptance grid](docs/handbook/handbook.html#acceptance-grid) tracks T01–T24. `OFFLINE_ACCEPTED` reached. `LIVE_ACCEPTED` conditional: References E01–E10 reviewed by proxy, owner review pending. The 2026-11-21 Campaign (T20 holds) did not alternate its Configurations, against AG-12 of the L1 specification (`SPEC-LOT-1.md`, linked from chadlis/hypotrail#1; chapter 16). `USABILITY_REVIEW_PENDING` open: only an agent walked the README path; third-party review is pending. L2 was demonstrated on 2026-11-25 (D-132 on chadlis/hypotrail#75).

## Install

Needs [uv](https://docs.astral.sh/uv/) and Python 3.13. The `ml` extra includes the pinned `interpret-core==0.7.3` estimator for the tabular Track.

The supported install is a checkout with `uv sync`: the commands below find the Workloads in its `examples/`. No Workload is packaged in the wheel, so any other install passes `--examples-dir` with the directory (a checkout's `examples/` or a copy); without it, such an install is refused before anything is written. A checkout already holds the verified Bike and Chinook data. A copy that lacks a data file acquires it with `data fetch` (below): the file comes from its lock's URL, is checked against the lock, and a file that is already there is left or refused, never replaced (to acquire it again, remove it first).

```
uv sync --locked --all-extras                 # the core (Python plus jsonschema) needs no extra: uv sync --locked
uv run --locked --all-extras pytest           # offline: no network, no model call; CI's exact commands: .github/workflows/tests.yml
uv run python -m hypotrail data verify        # check the default datasets
uv run python -m hypotrail data fetch --lock examples/bike_day/data-sources.lock.json --dest examples/bike_day    # acquire a missing data file from the lock's URL, checked against the lock
uv run python -m hypotrail init --workload bike_day --study runs/bike
uv run python -m hypotrail run ml --study runs/bike --config seasonal_7 --partition dev --request-id ml-dev-a
uv run python -m hypotrail assess --study runs/bike --observations OBSERVATION_SET_ID --scorer regression_mae_v1 --references REFERENCES_ID
uv run python -m hypotrail import ml --study runs/bike --source predictions.csv --mapping mapping.json --population population.json --request-id import-a
uv run python -m hypotrail init --workload chinook --study runs/chinook
uv run python -m hypotrail run agent --study runs/chinook --mode scripted_fixture --config plain --request-id fixture-a    # the scenarios: mock model, no key
uv run python -m hypotrail run agent --study runs/chinook --mode llm_live --config plain --partition dev --cases D03 --cases D05 --repeats 1 --model anthropic/<model> --request-id live-a    # opt-in, paid, needs the key
uv run python -m hypotrail import agent --study runs/chinook --source docs/handbook/traces/run-agent-live-plain/inspect/2026-11-20T21-46-56-00-00_chinook-plain_e5SoHDfMBV3vBUjsjaQWVu.eval --population population.json --request-id import-b   # the kept Inspect log; or --source answers.jsonl, agent answers
uv run python -m hypotrail assess --study runs/chinook --observations OBSERVATION_SET_ID --scorer chinook_contract_v1 --references REFERENCES_ID    # a chinook_prose Study takes --scorer text_facts_v1
uv run python -m hypotrail compare --study runs/bike --control ASSESSMENT_ID --candidate ASSESSMENT_ID
uv run python -m hypotrail report --study runs/bike --out runs/bike-report.html    # one HTML page, outside the Study
uv run python -m hypotrail report --study runs/chinook --out runs/chinook-report.html    # the same page for a Chinook Study
uv run python -m hypotrail init --study runs/chinook --new-revision    # after a corrected References file or a changed Cases file in the Workload
uv run python -m hypotrail status --study runs/bike --json                 # the freeze record, the Exposure journal, the check_informed marks, the write sequence, and the decisions with whether each still applies
```

`assess` takes two ids that the commands before it print: `OBSERVATION_SET_ID` is the Observation set ID that `run ml`, `import ml`, `run agent` and `import agent` print at the end of their line, after `Observation set`, and under `observation_set_id` with `--json`; `REFERENCES_ID` is the References ID that, for Bike and Chinook, `init` and `init --new-revision` print at the end of theirs, after `references_id`, and under `references_id` with `--json`.

The same `compare` command compares two tabular Assessments on development folds. A tabular Study's final test opens once, after a human Decision `journey:final_test`: then `run ml`, `assess` and `compare` take `public_check` for the chosen Configuration and the reference, from a separate pinned export (`HYPOTRAIL_TABULAR_FINAL_FILE`). An explicit success criterion revision after opening keeps the original evaluation and makes the conclusion exploratory. [Tabular regression Track](docs/handbook/handbook.html#tabular-regression-track)

Every command that writes to an existing Study takes `--read-sequence N`, the write sequence its author read (`write_sequence` of `status --json`). A new write made on an older sequence is refused with `STUDY_CHANGED`. `decide`, `review import` and `explore` require the flag. `init` that creates a Study takes none. An ordinary `report` checks it when the page records an Exposure. The evaluator and the guarded run tool also check it. The `--lesson` and `--handoff` delivery options require the current Write sequence. `status --study runs/bike --since N --json` gives the same object as `status --json` plus `writes_since`, the write-journal entries after write sequence N. A value above the Study's is refused with `WRITE_SEQUENCE_AHEAD`. The contract between a client and the CLI is [ADR 0004](docs/adr/0004-panel-cli-contract.md).

Use `uv run python -m hypotrail review import --study DIR --receipt FILE --read-sequence N --json` to keep the evaluator's aggregate receipt in an ordinary ranking Study. Each evaluator Decision has one immutable receipt in the Study. The owner can then use "Record" in the panel to confirm the displayed proxy verdict in their own words.

`decide` records one decision in a Study and requires `--read-sequence`: `decide --study runs/bike --question TEXT --option TEXT --author human --artifact ASSESSMENT_ID --request-id decide-a --read-sequence N` (`--author human|proxy`, `--artifact` repeatable, `--source TEXT` optional; `--question-id` and `--option-id` name the pending decision answered, and `--words-file FILE` or `--words TEXT`, with `--channel` and `--by`, record a human's own words whole on the Decision). It is not part of the path above: that path is the one walked for T24.

A Comparison carries an interval on its delta, resampled over the unit its Workload declares: Cases for Chinook, days in circular blocks of 7 for Bike, whole groups of paraphrased Cases for `chinook_prose` ("over N groups"); a Study made before that declaration gets none until `init --new-revision`. An agent Comparison of Imports also lists each setting the two sides declare as `equal`, `different` or `unknown`, without changing its comparability.

An [Auto MPG Study](docs/handbook/handbook.html#tabular-regression-track) starts with a private memberships file outside Git. Keep the Study outside Git as well. Read its first journey pause with `python -m hypotrail journey --study DIR --part=pause --json`. Review choice proposals with `--part=pause --step ID` as described in the handbook. Use `journey answer` to record the data-card reply using the current pause's ID, option and Write sequence. The next read shows the prediction moment. Use `journey advance` to run the Study's planned work between pauses. After the split Decision, it can record the fold counts and year ranges from the pinned development export. After the success criterion it runs the quality check and horsepower distribution. After adopting Preparation, it runs or resumes the Development exploration and stops for reading before Models. After that Continue, it runs the models, the adopted variants, their comparison with the reference and, once a human Decision opens it, the final test; the journey then stops at the conclusion and reads finished once it is recorded.

On a new tabular Study, add `--automation until_final_test` to `init` to run the default Journey with an authorized Development export. The automatic Decisions are recorded as proxy Decisions. Review each default in your own words before opening the final test.

In the protected development proof, `run ml` records out-of-fold predictions for the mean baseline and linear Configurations. `assess` reports MAE, RMSE and mean residual in the target unit.

`explore --analysis target_summary` records a look at the development target. `journey --json` reports the recorded look count and the ledger line, lists what is to handle (an Attempt whose writer is gone, a Decision that came back), and with `--since N` the changes after that write ([contract](docs/contracts/journey-todo.md)).

For an accompanied Journey, `report --study DIR --lesson --out lesson.html --read-sequence N` writes an HTML lesson. `report --study DIR --handoff --out NEW_DIR --read-sequence N` publishes Markdown and JSON together in a new directory. Keep both outputs outside the Study. Each successful delivery records a receipt. [Study report](docs/handbook/handbook.html#report)

The ranking Track compares two development Assessments of the same Items. A declared evaluator job can also assess and compare the held-out Partition and export its aggregate report. Both paths use the same recall difference, paired entity interval, and counts of usable draws and date omissions.

Chinook `compare` (`compare --study runs/chinook --control ASSESSMENT_ID --candidate ASSESSMENT_ID [--factor model]`) needs two agent Assessments over the same Cases; the path above makes none, so it is not part of it.

A `chinook_prose` Study takes prose answers with `usage`, `metadata` and `settings` on each line, then `assess --scorer text_facts_v1`; it is not part of the path above: `import agent --study runs/chinook-prose --source examples/chinook_prose/fixtures/answers-concise.jsonl --population population.json --request-id import-prose`, after `init --workload chinook_prose --study runs/chinook-prose`.

Check a lesson pack without a Study with `python -m hypotrail lesson check PACK_DIR --kept clients/vscode/test/cli`.

`spike live` is opt-in and paid, never part of the tests, and records nothing in a Study (it writes under `--out`): `python -m hypotrail spike live --config plain|verify --model anthropic/<model> --out DIR [--examples-dir DIR]`, with the key in `HYPOTRAIL_ANTHROPIC_API_KEY` (see the handbook). The live Episodes kept in `docs/handbook/traces/` (`live-l12-*` of 2026-11-06 and `live-l12b-*` of 2026-11-07: Cases D03 and D05, one Repeat each, per Configuration, on `anthropic/claude-sonnet-5-5`) come from it and are not scored against References. The owner reviewed the References of D07, D08, E11 and E12 on 2026-11-06, before them (chadlis/hypotrail#8).

The one paid `run agent` Attempt (2026-11-20, `plain`, D03 and D05) is kept whole in `docs/handbook/traces/run-agent-live-plain/`. The live Campaign (2026-11-21, 72 Episodes on `public_check`: `plain` and `verify`, their Assessments, the Comparison and the report) is kept whole in `docs/handbook/traces/campaign-public-check/`.

A third Workload, `examples/chinook_prose`, is a data assistant that answers in prose about the same Chinook bytes, which it declares by a data manifest of digests (`data-manifest.json`) and never opens: it is evaluated only through `import agent`, and `run agent` refuses it.

The Chinook Workload holds 100 `dev` Cases, the 8 of the kit and 92 whose References two writers wrote apart (the review record is `examples/chinook/references/chinook-references-2.review.jsonl`), and 12 `public_check` Cases. The live Campaign on `dev` (2026-11-26, `plain` and `verify`, one Repeat each, its plan, ceiling, captures, estimated spend and report) is kept whole in `docs/handbook/traces/campaign-chinook-dev/`, its Study in `docs/handbook/traces/campaign-chinook-dev/study/`. The demonstration, in `docs/demo/`, compares and decides again on a copy of that Study, offline, then gives the copy a new revision whose Workload declares its resampling and compares with an interval over Cases. The handbook's chapter on the larger Chinook Workload gives the detail.

## Use the VS Code panel

The panel is frozen in phase 1: it gets no new work until the owner brings it back ([ADR 0012](docs/adr/0012-chat-first-the-panel-frozen.md)).

The legacy panel shows a Study on one page: a band with the Write sequence and the number of writes since its last read, then "Now", which says what waits, from the core's `next_step`: the first pending decision, whole, with its evidence, including figures of its Comparison's paired deltas, and each other pending decision under "Waiting", folded to its question. "The Study so far" follows, in moments ("Frame", "Produce", "Assess and compare", "Decide and follow") with one line per step, which folds open to its review form, then its chart, then its limitation; on a Bike Study its first step is "Data profile", the `profile` read of the `train` data drawn as figures; then "Tools". Between "Waiting" and "The Study so far" stand the lesson cards the Study's Track serves (`lesson --json`), each a closed fold that explains a kind of step shown and, while open, outlines where the panel shows the values it speaks of. It records a Decision through the CLI. A control beside each output path it shows, and beside the path of each record's own file, opens that file in the editor, read-only. From a checkout:

1. `uv sync --locked --all-extras` at the checkout root.
2. `npm ci && npm run compile` in `clients/vscode/`.
3. In VS Code, `Developer: Install Extension from Location...` and pick `clients/vscode/`.

Then open the checkout, or a Study's folder, and run the command "Hypotrail: Open the Study panel". The command opens the journey panel for Tracks that serve a journey and the legacy panel for other Tracks. The journey header shows progress, the final-test status and defensibility. The final-test hover shows the recorded first opening time and later Study changes when the opening event exists. The CLI exposes the same history with `journey --study DIR --part=all --opening-history --json`. The page shows "To handle" for items the Study needs you to address, "Since your last visit" for changes since an earlier panel read, and "Now" for the current step: what the chat waits for, its question and the answers offered, with a button that copies the question. "The path" lists every step under its moment; a done step opens to its review form, with the history of your recorded answers: the value, your words, how they were recorded, and a note that they are not an authenticated signature. "Tools" holds "My notions", the glossary terms met so far and the concept card of the step that waits, whose term shows its definition on hover. Before a chart of the current step, "Now" may ask an optional "Predict before you look" question; your answer stays in VS Code's local storage and is never written to the Study. The setting `hypotrail.learningLayer` turns off these learning aids, "My notions", the glossary hovers and "Predict before you look"; no evidence, warning or limitation depends on it. From the model choice, "Tools" also holds "What if?", which replays the saved out-of-fold development predictions of the assessed models; it records nothing, and changing the model starts no process. "Tools" also holds "The data", the data card after step 1, and "Deliverables", the state of each generated file. Once the Study is finished, "Now" shows "What the study can claim": the recorded conclusion, the development and final-test figures of each model side by side, and "And after". See the handbook's client chapter.

Use "Hypotrail: Open the Study in Reviewer Mode" for a read-only journey panel. The header's More menu also lets you switch Studies or open "How this panel works". A link `vscode://hypotrail-local.hypotrail/study?study={path}#{anchor}` opens the journey panel at an anchor (`now`, `todo:<kind>`, `path:<step>` or `tools:<drawer>`). [`clients/vscode/MANUAL-TEST.md`](clients/vscode/MANUAL-TEST.md) lists the checks made by hand in a real VS Code; none is checked yet.

The extension also gives Copilot chat in VS Code seven tools: `hypotrail_read_study` reads one part of the Study, starting with the journey pause, or lists the stations of a selected Track before a Study exists, and `hypotrail_decide` records a Decision through `decide` once you confirm it in VS Code (unless you chose "Always Allow" for the tool). Given your own messages as `words`, it records them whole on the Decision as relayed by Copilot (`chat_relayed`), and its confirmation shows them.
`hypotrail_run` can run `run`, `assess`, `compare`, `profile`, `report`, `explore` and `recover` on the Study once you confirm it. It refuses other commands, the paid Mode `llm_live` and reads of `public_check` Items. The CLI checks the Partition again under the Study's lock before opening the payloads of a guarded Assessment, Comparison or report. See `clients/vscode/run-tool.contract.md` for the command and refusal lists.

`hypotrail_advance` confirms the journey’s planned work and relays its progress up to the next pause.

The `recover` command of `hypotrail_run` records a stopped Development fit as interrupted and keeps your messages unchanged after you confirm. When you resume the same chat on a later day, the guide can show the Study recap and the engine’s changes since its earlier read in that conversation.

`hypotrail_check_text` checks a draft for figures the Study or the person's words do not support. It needs no confirmation.

`hypotrail_answer` records your answer to the current accompanied journey pause through `journey answer`. The extension asks for separate confirmation before opening the final test.

`hypotrail_deliver` writes, at any step of the journey, the lesson page (HTML), the Study notebook or the workbench (a playground on the recorded development predictions), the last two as Marimo files, in a folder beside the Study. Once written, the chat writes them again after each step, so a notebook opened with `--watch` fills in as the journey goes, until the final test is opened: the notebook reads each reached step's recorded data with pandas and draws it with Altair. Hypotrail does not install Marimo: open them with `uvx marimo edit --sandbox --watch FILE`. The CLI writes them with `report --lesson`, `--notebook` or `--workbench`.

## Give Claude Code the Study at every prompt

`clients/claude-code/` holds a template of a Claude Code `UserPromptSubmit` hook: at every prompt it reads one Study with `status --since 0 --json` and adds, as context, its write sequence, its pending decisions and its decisions (each with the channel of its words, never the words), with the rule for an agent (pass the write sequence read as `--read-sequence`; record a rule-based answer with `decide --author proxy` and a `--source`; when the person states the choice, record their own words with `--words-file` and the pending decision's `--question-id` and `--option-id`). On a checkout installed with `uv sync`, copy `clients/claude-code/settings-fragment.json` into `.claude/settings.local.json` and set its `--study` to the Study's folder, one entry per Study. It writes and keeps nothing; this repository's `.claude/settings.json` does not register it. The handbook's chapter on the client gives the detail.

## Give Copilot the rule for a Study

`clients/vscode/copilot-instructions.md` is a template of Copilot's instructions file. It tells Copilot chat to read the Study with `hypotrail_read_study` at the start of each turn, to pass the `write_sequence` it read as `read_sequence` on every write, to record a Decision only through `hypotrail_decide`, to record an answer chosen by a stated rule with `author` `proxy` and a `source` that names the rule, and, when the user states the choice, to pass the user's own messages as `words` with `question_id` and `option_id`. Copy it to `.github/copilot-instructions.md` in the workspace that holds the Study; this repository's own `.github/` holds none. The handbook's chapter on the client gives the detail.

To load method lessons, set `HYPOTRAIL_LESSON_PACKS` to the installed pack directories, separated by your platform's path separator, before starting VS Code. In a Study, open **Stations and lessons** after the Track cards. Before creating a Study, use **Hypotrail: Show stations** and pick a Track. Find packs in [hypotrail-lessons](https://github.com/chadlis/hypotrail-lessons).

For guided use, copy [the Hypotrail Guide agent](clients/vscode/hypotrail-guide.agent.md) into the workspace's `.github/agents/` and select **Hypotrail Guide** in Copilot Chat. On a journey it relays each pause, offers its answers in a picker and records the one you pick or type with `hypotrail_answer`; on other Studies it uses the lesson cards and leaves your Decision to Record in the panel.

## Where to look

- [`docs/handbook/`](docs/handbook/): the English handbook, built into [`handbook.html`](docs/handbook/handbook.html) with `python docs/handbook/build.py`.
- [`docs/handbook/handbook.html#acceptance-grid`](docs/handbook/handbook.html#acceptance-grid): the acceptance grid T01–T24, with the three statuses and the account of the live Campaign (T20).
- [`docs/handbook/walk-t24.html`](docs/handbook/walk-t24.html): the record of the clean-install walk of the README's path (T24).
- [`docs/product/l2-acceptance.md`](docs/product/l2-acceptance.md): the L2 acceptance grid: each criterion with its tests, its owner checks and its engineer checks.
- [`docs/demo/demonstration.py`](docs/demo/demonstration.py): the frozen demonstration, a first Bike Study, a second on a Workload copy that records, outdates and refuses Decisions, then Chinook, then a copy of the kept Chinook Campaign, with no live model call and no network: `uv run python docs/demo/demonstration.py --work DIR`, DIR a new folder outside the checkout; the end-to-end tests run its steps (the handbook's chapter on the demonstration).
- [`scripts/parity/live_chat_demo.py`](scripts/parity/live_chat_demo.py): the guided chat end to end with live models, opt-in and paid, never in CI: a guide on the agent file and the extension's tools, a simulated person and a judge, within a budget in USD (`--live --budget-usd 20 --spec SPEC --out DIR`, the key in `HYPOTRAIL_ANTHROPIC_API_KEY`, Node and the compiled client).
- [`scripts/parity/fresh_review.py`](scripts/parity/fresh_review.py): layer 3 of the parity review, a fresh-context review of a pull request at a given head by two live models, opt-in and paid, never in CI: a spec axis (the spec and the parity table) and a standards axis (`AGENTS.md` and `docs/agents/domain.md`), each with a read-only tool on the head tree that refuses the held-out files, and the rules read at the merge base; its report lists findings for the owner and is never an approval; run it with `python -I` from a fresh clone of `main` kept for reviews, where no pull request's branch was ever checked out, synced or installed, as its docstring and the review kit give the steps (`uv run python -I scripts/parity/fresh_review.py --live --budget-usd 20 --pr PR --head SHA --spec SPEC --out DIR`, DIR outside the clone, the key in `HYPOTRAIL_ANTHROPIC_API_KEY`).
- [`docs/parity/review-kit.md`](docs/parity/review-kit.md): how each parity review layer is run and passed, and the protected review files a product pull request may not change.
- [`docs/demo/edit_copy.py`](docs/demo/edit_copy.py): the script that makes each edit of task 6 of the L2 demonstration in a Workload copy and rewrites the copy's lock (the handbook's chapter on the L2 demonstration).
- `src/hypotrail/` (`core/`, `agentic/`, `ml/`, `report/`) and `examples/` (declarative Workloads and their data, such as `examples/bike_day`, and `examples/external/`, programs that stand in for someone else's and never import `hypotrail`); `tests/`.
- [`clients/vscode/`](clients/vscode/): the VS Code client (the extension, its CLI bridge, the Study panel and the Copilot tools).
- [`clients/vscode/run-tool.contract.md`](clients/vscode/run-tool.contract.md): the contract of the Copilot run tool, with its case corpus under `clients/vscode/test/run-tool-corpus/`.
- [`clients/vscode/copilot-instructions.md`](clients/vscode/copilot-instructions.md): the template of Copilot's instructions file, copied to `.github/copilot-instructions.md` in a workspace that holds a Study.
- [`clients/claude-code/`](clients/claude-code/): the Claude Code `UserPromptSubmit` hook template (the script and the settings fragment that registers it).
- [`GLOSSARY.md`](GLOSSARY.md): the domain vocabulary.
- [`docs/adr/`](docs/adr/): architecture decisions and why they were made.
- [`docs/adr/0012-chat-first-the-panel-frozen.md`](docs/adr/0012-chat-first-the-panel-frozen.md): phase 1, the tabular journey in the chat with the live Marimo notebook beside it; the panel is frozen until the owner brings it back.
- `src/hypotrail/ml/contracts/` and `src/hypotrail/agentic/contracts/`: the file formats that chadlis/mlkit and chadlis/agentkit write for `import ml` and `import agent` (JSON Schemas, examples, refused cases), with their changes in [`docs/contracts/CHANGELOG.md`](docs/contracts/CHANGELOG.md). The ranking Track's contract, [`docs/contracts/ranking-track.md`](docs/contracts/ranking-track.md), says what the ranking Track will read from chadlis/mlkit.
- [`docs/product/PRODUCT.md`](docs/product/PRODUCT.md): product direction: users, journeys and product boundaries.
- [`docs/product/ROADMAP.md`](docs/product/ROADMAP.md): milestone direction: current work, the selected milestones L2 and L3, later options and legacy reuse.
- [`docs/product/PACKAGE-CANDIDATES.md`](docs/product/PACKAGE-CANDIDATES.md): package candidates: research leads to examine when a milestone needs them.
- [`AGENTS.md`](AGENTS.md): rules for contributors and coding agents.
- [`.claude/skills/drive/`](.claude/skills/drive/SKILL.md): how a slice is taken from its issue to a pull request (`/drive`, or `/drive #n` for a given slice), with the agent types it uses in [`.claude/agents/`](.claude/agents/) and the checks on its fix prompts and merges (`premises.py`, `fix_prompt_check.py`, `post_fix_prompt.sh`, `check_record.py`; the hooks are registered in [`.claude/settings.json`](.claude/settings.json)).
- [`.claude/skills/verify-panel/`](.claude/skills/verify-panel/SKILL.md): a contact sheet of the VS Code client's Study panel at a given head, in VS Code's four default themes, drawn by headless Chrome.
- [chadlis/hypotrail-learning](https://github.com/chadlis/hypotrail-learning): the learning book (French) and the original specification of the first milestone.

## License

Not chosen yet.
