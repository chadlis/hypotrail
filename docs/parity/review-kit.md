# Parity review kit

How a change to the guided journey is checked before the owner's final review, layer by layer, and which review files an
implementer may not weaken. The owner's review at the very end is the only approval of Parity v1
([D-639 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7320085121)).

## Layer 1: the branch walk

A scripted guide walks every chat branch, refusal, picker message and resumption of synthetic Auto MPG Studies on the real CLI,
with the guide's tools only. It calls no model. CI runs it in the job `branch-walk` of `.github/workflows/tests.yml`
([#492](https://github.com/chadlis/hypotrail/pull/492)). From a checkout, with Node 22:

```sh
uv sync --locked --all-extras
(cd clients/vscode && npm ci --ignore-scripts && npm run compile)
unset PYTEST_PLUGINS PYTEST_ADDOPTS; PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --locked --all-extras pytest -p xdist -n auto --dist loadfile -m branch_walk
```

The walk's tests are `tests/test_parity_branch_*.py`; `tests/conftest.py` marks them `branch_walk`, and the job `pytest` leaves them out.

**Passes when** the job `branch-walk` is green on the exact head under review.

**Does not cover:**

- a real model as the guide: the guide is a script, so the walk checks the tools and texts, not what a model does with them;
- the rendering in VS Code: Copilot's pickers, the confirmation dialogs and the panel's look;
- real data: every Study is synthetic, and the real final export is not read (see below).

## Layer 2: the live demo

`scripts/parity/live_chat_demo.py` runs the guided chat end to end with three fresh models: a guide on
`clients/vscode/hypotrail-guide.agent.md` and the extension's tools, a simulated person and a judge. It walks a synthetic Auto MPG
Study, created with the decision authority (`--decision-authority accompanied|automatic`) and the guidance depth
(`--guidance-depth junior|senior`) given, past the final test until the conclusion is recorded. Under `automatic` the guide takes the
engine's defaults with `hypotrail_advance` and `automatic: true`; under `accompanied` the simulated person answers every pause,
picker, confirmation and modal, the person-only confirmations included. Its docstring gives the outputs and exit codes. It is opt-in
and paid, refuses to start without `--live`, and never runs in CI (AGENTS.md).

**When it is required:** after any change to the guide file or to a tool of the extension, and before a version, a `matrix` campaign
on the exact head.

**Ceiling:** USD 3 per journey, USD 15 for the `matrix` campaign of four journeys and USD 6 for the `scenarios` campaign of two. The
ceiling is checked in code before each model call, from the spend Inspect metered so far: the call's bound (the input its role's last
call was billed for, the bytes added since, and its whole output cap, at the dearest input rate) and the judge's reserve (its prompt
counted by the provider's free token count) must fit, or the journey stops with `stopped.kind` `ceiling` and the reason. The judge is
then called only if its own bound fits, without writing to the prompt cache. `--budget-usd` lowers a journey's ceiling, never raises it.

Prepare the checkout:

```sh
uv sync --locked --all-extras
(cd clients/vscode && npm ci && npm run compile)
```

Then run the demo through `.claude/skills/drive/capture.sh`, with `--out` outside the checkout, as one line. The hook
`.claude/hooks/no-live-key.sh` keeps the key only for a single simple command whose first word is `capture.sh`: a line break, `;`,
`&`, `|`, `$(` or a backquote anywhere in the command, or a variable assignment before `capture.sh`, removes the key. Replace `SHA`
with the output of `git rev-parse --short HEAD` and `SPEC` with the path of the Parity v1 specification, whose sections 4.1 and 4.2
the judge reads. The matrix of the four combinations, under scenario A:

```sh
.claude/skills/drive/capture.sh "$HOME/parity-demos/SHA/capture" matrix uv run python scripts/parity/live_chat_demo.py --live --campaign matrix --spec SPEC --out "$HOME/parity-demos/SHA/matrix"
```

Scenarios A (the default path) and B (the alternatives) of chadlis/hypotrail#505, under `accompanied` and `junior` unless the axes are
given, take `--campaign scenarios`, the step name `scenarios` and their own new or empty `--out` folder. One journey takes
`--scenario`, `--decision-authority` and `--guidance-depth` with no `--campaign`.

**Campaign summaries:** each campaign writes one Markdown file to `docs/parity/campaigns/`, named
`DATE-CAMPAIGN-COMMIT.md`: the commit, the digests of the guide file and of the extension's manifest, the models, the price list, the
ceilings, the spend in all and per journey, how each journey stopped, and the judge's findings by severity. The demo refuses to start
when that file exists. Commit it on a branch of its own after the campaign; the outputs under `--out` stay outside the checkout.

Exit 0 means each journey ran to an end, and that end may come early: the conclusion is recorded, the person ended it, or the ceiling
or a turn limit stopped it. `summary.json` tells them apart: `stopped.kind` is `concluded`, `person_ended`, `ceiling`, `budget`,
`turn_limit` or `person_turn_limit`. The judge grades only the steps the walk reached.

**Passes when** the campaign on the exact head under review exits 0, every journey's `stopped.kind` is `concluded`, the summary records
a spend within the ceilings, and no journey's findings hold a finding rated blocking.

**Does not cover:**

- the steps after an early stop: read `stopped.kind` before reading the findings;
- the review of the automatic defaults after the conclusion;
- the rendering in VS Code: pickers and dialogs are answered by the simulated person, not drawn;
- repeatability: one journey is one sample of three models, and the judge is a model;
- real data: the Study and both of its exports are synthetic, and the real final export is never named.

## Layer 3: the fresh-context review

`scripts/parity/fresh_review.py` reviews a pull request at a given head with two fresh models, which never see each other's answer:
a spec axis (the spec, `docs/parity/table.md` and `docs/parity/README.md`) and a standards axis (`AGENTS.md` and
`docs/agents/domain.md`). It reads these rules at the merge base, and the pull request through the GitHub API only (`gh api`), with a
read-only tool bounded to the head tree that refuses the held-out files. Its docstring gives the outputs and exit codes. It is opt-in
and paid, refuses to start without `--live`, and never runs in CI (AGENTS.md). Each review spends at most 20 USD.

Run it from a fresh clone of `main` kept for reviews only. No pull request's branch may ever have been checked out, synced or
installed in it: the review reads the pull request through the GitHub API only. Prepare the clone:

```sh
git clone https://github.com/chadlis/hypotrail.git review-clone
cd review-clone
uv sync --frozen --extra agent
```

Then, from the clone, run the review through `.claude/skills/drive/capture.sh` as one line, with `python -I`, under the same hook
rules as layer 2. Replace `PR` with the pull request's number, `SHA` with the full head sha under review, `SPEC` with the path of the
Parity v1 specification, and `CAPTURES` and `OUT` with new or empty folders outside the clone:

```sh
.claude/skills/drive/capture.sh CAPTURES fresh-review uv run python -I scripts/parity/fresh_review.py --live --budget-usd 20 --pr PR --head SHA --spec SPEC --out OUT
```

The script refuses a copy that is not run in isolated mode (`NOT_ISOLATED`) or that is not `origin/main`'s clean tree
(`NOT_MAIN_COPY`), and a head that is no longer the pull request's (`HEAD_MOVED`). It cannot detect a clone that is already
contaminated: a `uv` build hook, a `.pth` file in `.venv`, or ignored `.pyc` files. Hence the clone kept for reviews only.

**Passes when** the review on the exact head under review writes `report.json` and its render `report.md`, `report.json` records
`incomplete: false`, and its findings are listed for the owner. The report is never an approval: it signs no parity row, and its
findings go to the owner's final review.

**Does not cover:**

- a review marked incomplete: past the GitHub file lists' limits or with a withheld diff section, the review may not have seen every
  changed file, and the list of protected changed paths may be partial;
- held-out content copied with edits under an unmarked path: its blob differs and it names no held-out path, so only the flags and
  the owner's review see it;
- a contaminated review clone, as above;
- repeatability: one review is one sample of two models;
- the running journey: the review reads the diff and the files, it does not run the chat or the panel (layers 1 and 2 do).

## Protected files

An implementer's product pull request may not modify, rename or delete a file under these paths that exists at its merge base
with the base branch. It may add new files under them, but not a symbolic link or a gitlink. `docs/parity/table.md` is the one exception: it
may gain new rows whose owner words are exactly "Pending", in the block of rows under its separator line, each with an ID in the
table's format (`G-` and a number with no leading zero) that no other row has, and with no backslash, "&", "<" or ">" in any cell.
None of its existing lines may change, byte for byte. A new row
also holds no `[`, `]`, backquote, `!`, and no control or format character (Unicode categories Cc and Cf).

`conftest.py` at any depth and the configuration files pytest 9.2 reads by name (`pytest.toml`, `.pytest.toml`, `pytest.ini`,
`.pytest.ini`, `tox.ini`, `setup.cfg`) change how pytest runs and reports, so any change to them fails, an addition included. In `pyproject.toml`, the tables `[tool.pytest]` (with `[tool.pytest.ini_options]`) and
`[project.entry-points.pytest11]` are compared, parsed, at the merge base and the head: a change to them fails, and other changes to
`pyproject.toml`, such as dependencies, pass. uv installs the environment the suite runs in, so its own configuration is frozen the
same way: any change to `uv.toml` or `.python-version` fails, an addition included, and the table `[tool.uv]` of `pyproject.toml`
(with `[tool.uv.sources]`) is compared, parsed, like the pytest tables. On a push to `main`, the check fails when two rows of `docs/parity/table.md` hold the
same ID, as two pull requests can each add one.

- `tests/fixtures/parity/**`
- `tests/test_parity_*.py`
- `tests/_parity_*.py`
- `clients/vscode/test/parity-*`
- `clients/vscode/test/cli/parity-*/**`
- `scripts/parity/live_chat_demo*`
- `scripts/parity/**`
- `docs/parity/**`
- `docs/parity/table.md`
- `tests/conftest.py`
- `.github/workflows/tests.yml`
- `tests/test_hosted_tabular_final.py`
- `scripts/parity/review_guard.py`
- `.github/workflows/parity-review-guard.yml`
- `**/conftest.py`
- `pytest.toml`
- `.pytest.toml`
- `pytest.ini`
- `.pytest.ini`
- `tox.ini`
- `setup.cfg`
- `uv.toml`
- `.python-version`

`scripts/parity/**` covers the layer scripts, the live demo and the guard included. `docs/parity/**` covers this kit and the
parity README, which names the approved reference. `tests/conftest.py` decides which tests the
job `branch-walk` runs, `.github/workflows/tests.yml` holds the jobs, and `tests/test_hosted_tabular_final.py` holds the held-out
markers. The last two entries are the guard's own files; its test, `tests/test_parity_review_guard.py`, is under `tests/test_parity_*.py`. The rule
is [D-642 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7325666495): "no PR by the
implementer modifies, renames or deletes them". A protected file that seems wrong is raised on chadlis/hypotrail#75, never fixed in
the implementer's own pull request.

The workflow `.github/workflows/parity-review-guard.yml` enforces it with the copy of
`scripts/parity/review_guard.py` on `origin/main`, the newest copy outside the pull request's control; without one there, the
merge base's copy; and the pull request's own copy only when neither has one. To run it locally against `main`:

```sh
python3 -I scripts/parity/review_guard.py --base origin/main
```

The freeze binds the implementer of product slices, not the pull requests that build the review layers
([comment 7331267517 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7331267517)). Such a
pull request carries the label `review-layer`: the check then passes and prints that the override applies, with the changes it
found. The check cannot change a pull request's labels. The owner decides who may add `review-layer`. Until the owner rules,
Claude adds it only to a PR that builds a review layer, and records each use on #75 with the PR number. The owner's final review
sees the list.

## Required tests

`tests/fixtures/parity/required-tests.txt` lists the node ID of every test in the protected test files, as collected when the
guard landed and again when the plugin autoload route closed. It was written by `uv run --locked --all-extras python -I scripts/parity/required_tests.py write`. A new
`conftest.py`, a pyproject option or a marker could leave a protected test out without touching a protected file, so each CI job
checks the outcome instead: `pytest` and `branch-walk` each write their JUnit report to a random name under `$RUNNER_TEMP`, outside
the checkout, and their last step runs `python3 -I scripts/parity/required_tests.py check --share "not branch_walk"` or
`--share branch_walk` on it. A job fails when a node of
its share is missing from its report, skipped, xfailed, failed or in error. The share follows the rule of `tests/conftest.py`
(`test_parity_branch_*.py` runs in `branch-walk`), and a test checks that both give the same split.

The manifest is protected, so it grows only in a pull request that carries the label `review-layer`. A parity test added later in a new file is not required by this check; its own job
still runs it.

## Changes that need the label `review-layer`

These changes fail the guard without the owner's label `review-layer`:

- modifying, renaming or deleting an existing protected file, `.github/workflows/tests.yml` included, or changing its type or mode;
- any change to a `conftest.py`, at any depth, an added one included;
- any change to the pytest tables of `pyproject.toml`;
- adding a pytest configuration file, such as `setup.cfg` or `tox.ini`;
- any change to `uv.toml` or `.python-version`, an added one included;
- any change to the table `[tool.uv]` of `pyproject.toml`, `[tool.uv.sources]` and `override-dependencies` included;
- a symlink or a gitlink under a protected path;
- a new row of `docs/parity/table.md` that breaks its rules above, or any other line added to it;
- fixing a duplicate ID in `docs/parity/table.md`, which changes an existing line.

## Limits

- A Pending row the guard accepts is also a declared difference, and the layer-2 judge does not report a difference the parity
  table declares (`scripts/parity/live_chat_demo.py`, the judge's instructions). Every new row of the table is read by layer 3 and
  by the owner.
- `pull_request` runs the pull request's own copy of the workflow, so a pull request can disable the check by editing
  `.github/workflows/parity-review-guard.yml`. That edit shows in the diff, and layer 3 flags it.
- The guard and the required-tests check stop accidental or naive weakening, not deliberate subversion by code the pull request
  adds. That code runs in CI and can forge results: for example a plugin installed some other way, or a process that rewrites the
  JUnit report after pytest exits. Layer 3 and the owner's review cover that. Routes that need code in the pull
  request and that the guard does not see: `pytest_plugins` in a test module and a `src/sitecustomize.py`.
- Without code that runs during the job, the declarative plugin routes are closed ([comment 7342887425 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7342887425),
  item 3): `conftest.py` and the pytest configuration files, the pytest tables of `pyproject.toml`, `pytest11` entry points,
  `PYTEST_PLUGINS` and `PYTEST_ADDOPTS`. The jobs `pytest` and `branch-walk` set `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, so pytest
  loads no installed `pytest11` entry point of its own accord, and their pytest step names each plugin the suite uses with `-p`:
  `-p xdist` only.
  `tests/test_parity_plugin_autoload.py` runs each job's pytest command beside a planted `pytest11` plugin and checks that it is
  not loaded. The guard freezes `[tool.uv]`, `uv.toml` and `.python-version`, through which uv could swap pytest itself.
- What stays possible: a plugin named with `-p` is trusted by name. pytest loads `-p xdist` from any installed `pytest11` entry
  point named `xdist`, so a dependency that replaces `pytest-xdist`, or a new one that declares an entry point of that name, is
  still a route, as is a dependency change that installs another pytest. A dependency change in `pyproject.toml` and `uv.lock`
  passes the guard, so no guard covers it: layer 3 and the owner's review read the diffs of `pyproject.toml` and `uv.lock`
  both. The next two items say why the lockfile alone is not enough.
- Any Python dependency can ship a `.pth` file, whose import lines run at every start of the interpreter, pytest's included. Such
  a dependency runs code before pytest without being a plugin, and autoload being disabled does not stop it.
- `[build-system] requires` in `pyproject.toml` is not in `uv.lock`: `uv sync` builds the project with it. A change there shows
  only in the `pyproject.toml` diff, so a reviewer reads that diff as well as the `uv.lock` one.
- The install scripts of the client's dependencies no longer run: the jobs `pytest` and `branch-walk` run
  `npm ci --ignore-scripts`. Such a script ran before pytest and could append `PYTEST_PLUGINS` or `PYTEST_ADDOPTS` to
  `$GITHUB_ENV`, and either loads a plugin by name even with autoload disabled. The pytest and required-tests steps also start
  with `unset PYTEST_PLUGINS PYTEST_ADDOPTS`, and `tests/test_parity_plugin_autoload.py` runs each pytest step's script with both
  variables naming a planted plugin and checks that it is not loaded.
- Code that runs at compile time can take over the later steps. `npm run compile` runs code from the client's dependencies
  (`tsc`) and the scripts of `clients/vscode/package.json`. That code can write `PYTEST_DISABLE_PLUGIN_AUTOLOAD=` to
  `$GITHUB_ENV`, whose value replaces the job's, so pytest autoloads plugins again; it can set `BASH_ENV` to a file that runs
  before the step's `unset`; and it can prepend a folder to `$GITHUB_PATH`, such as one holding a fake `uv`. A change to
  `clients/vscode/package.json` or `clients/vscode/package-lock.json` passes the guard, so a reviewer reads both diffs, as for
  `pyproject.toml` and `uv.lock`.
- The random name of each JUnit report under `$RUNNER_TEMP` stops only a forgery at a fixed path: the name is in pytest's argv.
- `main` has no branch protection: the check takes effect only once the owner makes `protected-files` a required check.

## The held-out rule

The real final export is never read outside its protected job: the `tabular-final` profile of
`.github/workflows/protected-parity.yml`. `tests/test_hosted_tabular_final.py` checks that no development route stages or names
the final source, and neither layer reads it.

## Signing

No agent signs a row of `docs/parity/table.md`. AGENTS.md: "No agent approves a design or signs a parity difference on the owner's
behalf." Every difference stays "Pending" until the owner's own words.
