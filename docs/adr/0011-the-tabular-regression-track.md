# Tabular regression uses declared development folds and a private final-test assignment

Status: proposed.

## Context

Parity v1 uses Auto MPG as the reference Workload. This Track evaluates on
declared out-of-fold development rows and reserves one Partition named
`public_check` for the final test. Each development fold is evaluated by
fitting on the other development folds. The approved reference requires
318 development rows, 80 final-test rows and five development folds.

## Draft declaration

The schema fixes `track` as `tabular_regression` and `domain` as
`regression`. The Workload declares the source digest and row identity rule,
the prediction moment, the target column and unit, column roles and availability
statements, the brief, and the closed alternatives for error metrics, uncertain
columns and variant kinds. Its paired bootstrap declares a seed, replicate
count and level. The pinned legacy defaults are 20261017, 2000 and 0.95.
`final_test.opened_in_walk` declares the opt-in. Opening the final-test
Partition remains subject to OD-2 and the existing evaluator boundary.

The public `memberships` declaration holds the private assignment's SHA-256,
the two Partition counts and the development fold count. D-312 requires
private storage for the assignment. Its digest is separate from the source
dataset's digest. An assignment uses `row_id,partition,fold` with one row per
identifier. `dev` requires a fold in the declared range, every development
fold must appear, and `public_check` requires an empty fold. The validator
checks the digest before parsing any records and returns no row information.

The independently reviewed D-319 proof used the pre-final reference metadata
and development-only objects. It derived the complement from the declared
source-line universe and matched its canonical digest to the reference
final-assignment digest. That proof established the private assignment pin
and the counts in the public Auto MPG Workload.

## Verification and Study initialization

The public source has opt-in byte verification under D-313 and #377. The
tests validate the public declaration and use synthetic rows to test
assignment refusals. Hosted CI verified the exact private assignment for T11
(#379).

T12 validates and freezes the canonical Workload declaration and the private
memberships in the Study. Both the input assignment and the Study stay
outside Git. Initialization requires neither the dataset nor References.
The Study starts with zero Attempts and zero Exposures.

*Amended 2026-11-30:* the final fit of a Configuration fits it on every development row with exactly the preparation its development folds apply: an adopted fold preparation (log transform, caps, rare levels, missing indicators) is learned on the development rows only and applied to the final-test rows. On `main` before chadlis/hypotrail#479, the final fit of the linear model and of the ridge variants skipped an adopted fold preparation, and the tuned ridge's could not run with one. A Study whose final test was opened with an adopted preparation before that change keeps the figures of the old fit: its final test opens once, so it cannot be run again.
