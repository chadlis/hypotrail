// The final scope of Parity v1 (spec 6.5, T41): no region left out of the strict comparison and no provisional product gap. While the
// owner has not decided a provisional set, this test fails and names each set. It is not a `*.test.ts` file, so `npm test` leaves it
// out: `npm run test:signoff` runs it, in the CI job `parity-final-signoff`, which is red until the owner signs and is never skipped.
import { test } from "node:test";
import { assertT29FinalScope } from "./parity-t29-accepted";

test("the final walk has no region left out of the strict comparison and no provisional product gap", () => {
  assertT29FinalScope();
});
