# Parity reference

The archived French reproduction is the approved reference. The English twin
replays the same old panel and walk on Auto MPG using the old tool's English
copy. An unsigned difference in [the parity table](table.md) blocks the corresponding surface
merge. [Translation inventory](translated.md) lists texts with no English source.

## Gate 0

The owner approved the English twin pinned at
`a18b45fbfa7b089a9e415dab5179a7d605334139` in Hypotrail Learning.

> c validé tu peux avancer

[Owner's words, D-292](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7241003460)

## Checks for surface changes

1. Run `npm test` in `clients/vscode` when the surface ticket adds its DOM
   check. It compares the kept state to the twin's ordered element list with tag,
   classes, data attributes and their specified identity values, and own text.
2. Run `uv run --frozen python -m pytest tests/test_parity_texts.py` once T06
   lands. It compares served text and checks the legacy English source digests.
3. After T03, run
   `node .claude/skills/verify-panel/render.js <out> <head> --parity <reference-folder>`.
   Review both board themes at 420 px and 900 px, including charts, layout and
   contrast. Keep the sheet with the ticket's review evidence.

The old Models screen opens as a Path review while Now shows Variants. Its two
fixture slots use that same view. The completed Study has no alternate Path
entry, so both completion slots use its final Now view.

Compare figures at the precision shown in the reference. Only EBM differences
within 0.15 mpg are eligible for an owner-signed row. A conflict between a new
rule and the reference is an owner decision.

## Build a panel view before the kept reads

`clients/vscode/test/parity-harness.ts` is the shared harness of the wave-4
panel tickets. `renderState` renders a journey state through the real host
receiver and webview document in headless Chrome and projects it as T01
projected the twin. `region`, `excluding`, `BLOCKS` and `CHARTS` cut the same
part of both flat element lists. `compare` runs the checks in order:
structure, text with each number replaced by "#", then each number as
displayed. An exception names a row of [the parity table](table.md), the
anchor it applies under, the reference text or figure it accepts and, for a
figure, a tolerance of at most 0.15. A structure difference is never an
exception: cut the element out with `excluding` so the rest is still
compared. `renderScreen` renders a screen's current or review view with the
navigation the twin used.

`tests/fixtures/parity/synthetic/` holds 18 synthetic `journey/1` states,
one per English capture, written by
`python -I scripts/parity/synthesize_states.py` and checked by
`tests/test_parity_synthetic_states.py`. They hold aggregates only and copy
every value from their capture. They are for building a view; they are not
kept reads, and a surface is accepted only on the kept reads of T19b.

## Compare passive replay evidence

```sh
python -I scripts/parity/check_evidence.py --manifest MANIFEST \
  --french-reference FRENCH --english-reference ENGLISH \
  --expected EXPECTED --candidate CANDIDATE
```

The trusted manifest supplies the exact lowercase 40-hex `candidate_sha`,
`french_sha256`, `english_sha256` and a nonempty list of unique
`scenario_ids`. Each reference file must match its independent SHA-256 pin.
The trusted expected projection supplies `scenarios`, a mapping from each
declared ID to a nonempty ordered list of `tag/classes/data/values/text`
records. The candidate supplies the same mapping and its `candidate_sha`.
Each record has a valid tag and lists unique `data-*` names in `data`.
The `values` mapping holds exactly the listed identity attributes
`data-anchor`, `data-block`, `data-chart`, `data-question` and `data-frame`.

The comparator accepts UTF-8 JSON up to 1 MiB for the manifest and 32 MiB
per projection or reference file. It reports `PARITY_MATCH` with the
scenario count, or a fixed failure verdict. Exit 1 means a reference, head,
coverage or DOM check failed. Exit 2 means an input is invalid. The trusted
producer supplies the projections after applying the reference rules.
Synthetic subprocess tests cover this comparator. Hosted extraction and the
exact replay gate are tracked in [#365](https://github.com/chadlis/hypotrail/issues/365).

## Project one pinned reference screen

From a trusted checkout, compile the client browser driver and pass the full
reference HTML, its SHA-256 and a one-based native screen ordinal. Choose a
new output file in private scratch storage.

```sh
npm --prefix clients/vscode run compile
node scripts/parity/project_reference.cjs --reference FILE --sha256 SHA256 \
  --screen ORDINAL --output SCRATCH_FILE
```

The helper checks the full pin before launching Chromium. It uses the
reference's native controls and default dark view for one non-Annex screen.
After selection it waits for the current iframe and its settled panel DOM.
It checks the Now step for the current view. A native review requires the
matching Path card to receive and clear the native navigation highlight.
The output is an ordered JSON array of T01 element records from `#app` and
its descendants. Text comes from each element's direct text nodes and
preserves whitespace. Stdout gives `REFERENCE_PROJECTED` and the element
count, or a fixed failure verdict. Hosted replay remains part of #365.

## Regenerate the legacy CLI fixtures

Use a read-only checkout of the old tool at
`4ef4925af0568dbf57ec02ed872a1af2b1f00b14` with its framework environment installed.
Pass the archived replay bundle at `9d1d294` and a fresh scratch directory.
The capture uses the bundle's scripted answers for the old Auto MPG Study.
The four French-only scripted inputs use the English text of the specification.
No old engine or live model runs in CI.

The French CLI pause signature is compared with the original walk. The old
panel's recording supplies the action kind, position and ordered options. The
fresh French digest supplies the same panel-facing options, including the
empty picker on automatic runs.

The private English twin includes `observe-change.js`. Run it against the
twin and the English snapshots to keep the ten browser observations with
the legacy revision read before and after each selection. Supply that
folder to include the "Change something" fixtures.

```sh
python scripts/parity/capture_old.py \
  --old-hypotrail /path/to/legacy-checkout \
  --replay /path/to/parity-v1/replay \
  --scratch /path/to/empty-capture-directory \
  --change-observations /path/to/browser-observations \
  --out tests/fixtures/parity/reference-en
uv run --frozen python -m pytest tests/test_parity_reference.py
```

## Section 1.4 branch checklist

Each row cites a separate capture from the old Auto MPG walk. The change option
asks for a different value and records no adoption. A split change uses a new
Workload revision in the new tool.

| Step | Branch | Fixture basename |
| --- | --- | --- |
| 2 | Change something | `02-prediction_time-pause.change` |
| 3 | Change something | `03-feature_availability-pause.change` |
| 4 | Change something | `04-split-pause.change` |
| 5 | Change something | `05-error_metric-pause.change` |
| 6 | Change something | `06-success_criterion-pause.change` |
| 6 | Set the minimum reduction to 20% | `06-success_criterion-pause.20-percent` |
| 8 | Change something | `08-preprocessing-pause.change` |
| 11 | Change something | `12-model_variant-pause.change` |
| 12 | Change something | `14-model_choice-pause.change` |
| 12 | Choose the EBM | `14-model_choice-pause.ebm` |
| 12 | Choose the reference | `14-model_choice-pause.reference` |
| 13 | Change something | `16-final_test-pause.change` |
| 14 | Change something | `17-conclusion-pause.change` |
| 14 | Keep the reference | `17-conclusion-pause.keep-reference` |
| 14 | Do not conclude | `17-conclusion-pause.do-not-conclude` |
| 2 | Show the refusal for a missing proposal | `02-prediction_time-pause.refusal` |
