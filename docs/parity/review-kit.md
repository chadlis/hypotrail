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
(cd clients/vscode && npm ci && npm run compile)
uv run --locked --all-extras pytest -n auto --dist loadfile -m branch_walk
```

The walk's tests are `tests/test_parity_branch_*.py`; `tests/conftest.py` marks them `branch_walk`, and the job `pytest` leaves them out.

**Passes when** the job `branch-walk` is green on the exact head under review.

**Does not cover:**

- a real model as the guide: the guide is a script, so the walk checks the tools and texts, not what a model does with them;
- the rendering in VS Code: Copilot's pickers, the confirmation dialogs and the panel's look;
- real data: every Study is synthetic, and the real final export is not read (see below).

## Layer 2: the live demo

`scripts/parity/live_chat_demo.py` runs the guided chat end to end with three fresh models: a guide on
`clients/vscode/hypotrail-guide.agent.md` and the extension's tools, a simulated person and a judge. Its docstring gives the
outputs and exit codes. It is opt-in and paid, refuses to start without `--live`, and never runs in CI (AGENTS.md). Each demo
spends at most 20 USD. Run it through `.claude/skills/drive/capture.sh`, the only command that keeps the key, with `--out` outside
the checkout:

```sh
uv sync --locked --all-extras
(cd clients/vscode && npm ci && npm run compile)
DEMO="$HOME/parity-demos/$(git rev-parse --short HEAD)"
.claude/skills/drive/capture.sh "$DEMO/capture" scenario-a \
  uv run python scripts/parity/live_chat_demo.py --live --budget-usd 20 --scenario A \
  --spec /path/to/spec-parity-v1.md --out "$DEMO/scenario-a"
```

Scenario B (the alternatives) takes `--scenario B` and its own new or empty `--out` folder. `--spec` is the Parity v1
specification, whose sections 4.1 and 4.2 the judge reads.

**Passes when** the demo on the exact head under review exits 0, `summary.json` records a total spend of at most 20 USD, and
`findings.json` holds no finding rated blocking.

**Does not cover:**

- steps 13 and 14: the walk stops at the final test's pause, and the judge grades steps 1 to 12 only;
- the rendering in VS Code: pickers and dialogs are answered by the simulated person, not drawn;
- repeatability: one run is one sample of three models, and the judge is a model;
- real data: the Study is synthetic, and the demo holds no final-test input.

## Layer 3: the fresh-context review

Pending: a separate pull request is building it.

## Protected files

An implementer's product pull request may not modify, rename or delete a file under these paths that exists at its merge base
with the base branch. It may add new files under them. `docs/parity/table.md` is the one exception: it may gain new rows whose
owner words are "Pending", inside its table, and none of its existing lines may change.

- `tests/fixtures/parity/**`
- `tests/test_parity_*.py`
- `tests/_parity_*.py`
- `clients/vscode/test/parity-*`
- `clients/vscode/test/cli/parity-*/**`
- `scripts/parity/live_chat_demo*`
- `docs/parity/table.md`
- `scripts/parity/review_guard.py`
- `.github/workflows/parity-review-guard.yml`

The last two are the guard's own files; its test, `tests/test_parity_review_guard.py`, is under `tests/test_parity_*.py`. The rule
is [D-642 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7325666495): "no PR by the
implementer modifies, renames or deletes them". A protected file that seems wrong is raised on chadlis/hypotrail#75, never fixed in
the implementer's own pull request.

The workflow `.github/workflows/parity-review-guard.yml` enforces it with the merge base's copy of
`scripts/parity/review_guard.py`. To run it locally against `main`:

```sh
python3 -I scripts/parity/review_guard.py --base origin/main
```

The freeze binds the implementer of product slices, not the pull requests that build the review layers
([comment 7331267517 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7331267517)). Such a
pull request carries the label `review-layer`: the check then passes and prints that the override applies, with the changes it
found. The check cannot change a pull request's labels. Only the owner or Claude adds the label `review-layer`.

## The held-out rule

The real final export is never read outside its protected job: the `tabular-final` profile of
`.github/workflows/protected-parity.yml`. `tests/test_hosted_tabular_final.py` checks that no development route stages or names
the final source, and neither layer reads it.

## Signing

No agent signs a row of `docs/parity/table.md`. AGENTS.md: "No agent approves a design or signs a parity difference on the owner's
behalf." Every difference stays "Pending" until the owner's own words.
