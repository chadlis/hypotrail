# Tabular regression uses declared development folds and a private final-test assignment

Status: proposed. T11 remains incomplete.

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
the two Partition counts and the development fold count. The assignment stays
beside the private reference under D-312. Its digest is separate from the
source dataset's digest. An assignment uses `row_id,partition,fold` with one
row per identifier. `dev` requires a fold in the declared range, every
development fold must appear, and `public_check` requires an empty fold. The
validator checks the digest before parsing any records and returns no row
information.

## Open acceptance

The public source has opt-in byte verification under D-313 and #377. The
draft validates synthetic declarations and assignments. T11 still requires
the exact private assignment, the production Workload with its pin and the
reference comparison. The private reference proof requires CI access under
#365. Study entry points follow in T12.
