# Chat first, the panel frozen

Status: accepted (D-981 on chadlis/hypotrail#75); point 7 is provisional until the owner signs it at the end of phase 1.

## Context

ADR 0010 gives the accompanied journey two surfaces, the chat and the panel, and most of the Parity v1 rollout went into the panel. After the live demo of 2026-12-05 the owner asked for the whole journey to be doable in the chat alone ([#589](https://github.com/chadlis/hypotrail/issues/589), item 1) and for a Marimo notebook the chat fills in as the journey goes ([#590](https://github.com/chadlis/hypotrail/issues/590)).

On 2026-12-06 at 15:30 UTC, in the project thread, the owner said: « ce qu'on peut faire, c'est, nous concentrer sur le chat, que le chat marche très bien, qu'il marche de bout en bout, qu'on puisse aussi, lui donner la main pour qu'il fasse, tout le flux de façon complètement automatique et que ça puisse être tracé, qu'on puisse revenir par l'audit de tout ce qui a été fait ». On the visual surface: « il y aura uniquement le compagnon, en Marimo Notebook, en live ». On the panel: « pas du tout, prioriser pour le moment le panneau et l'intégrer dans un deuxième temps ». The tracking issue of phase 1 ([#636](https://github.com/chadlis/hypotrail/issues/636)) reads these words as: concentrate on the chat, with the live Marimo notebook as the only visual companion, and integrate the panel later.

At 15:37 UTC the owner answered the seven recommendations D1 to D7 of the phase 1 plan with « Oui, mais automatique complet », whose card read « Comme la première option, sauf D1 : l'agent ouvre aussi le test final seul. La règle OD-2 est levée par une ligne d'ADR. » ([D-981 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7460021242)).

OD-2 is the rule of ADR 0006's dated line of 2026-11-30: the sealed final test of a tabular Study is opened only by a `human` Decision `journey:final_test`. The automatic mode of ADR 0005's dated line of 2026-12-03 (`init --automation until_final_test`) records proxy Decisions and stops before the final test. [#173](https://github.com/chadlis/hypotrail/issues/173) asked for words for how much the agent decides alone and how much a session teaches, apart from Mode, which is the provenance of an Attempt (GLOSSARY; `docs/product/PRODUCT.md`, "Product boundaries").

## Decision

1. **Phase 1 is the tabular journey in the chat.** The guide in the VS Code Copilot chat (`clients/vscode/hypotrail-guide.agent.md` and the extension's tools) takes a tabular regression Study from its creation to the end of its journey. The live Marimo notebook (`report --notebook`, opened with `marimo edit --watch`, ADR 0010's dated line of 2026-12-06) is the only visual companion.
2. **The panel is frozen.** It gets no new work and no new parity row in `docs/parity/table.md`. Its code stays, and the `client` job of `.github/workflows/tests.yml` stays a blocking check: a change that breaks the panel's build or tests is not merged. An issue about the panel is labelled `panel-later`. The panel returns after phase 1, by an owner decision.
3. **Two interaction axes, apart from Mode.** **Decision authority** says who takes the Decisions of a Study: `accompanied` (the person) or `automatic` (the agent). **Guidance depth** says how much the chat teaches: `junior` (the old tool's teaching layers) or `senior` (D4: it removes teaching layers and rewords no engine text). The plan and the owner call each of them a "mode"; the repository names them by these two terms, and Mode keeps its meaning. The automatic mode of ADR 0005's dated line of 2026-12-03 is the `automatic` decision authority as built so far.
4. **The automatic decision authority decides every step** (D1), the opening of the final test included, each as a traced proxy Decision. This lifts OD-2 for that decision authority only: under `accompanied`, the final test is still opened by a `human` Decision. A Decision an agent took is never presented as human. The automatic decision authority takes the engine's defaults: no model chooses a value. What it decided is read back through the audit ([#626](https://github.com/chadlis/hypotrail/issues/626)) and changed afterwards by a new Decision, never by rewriting one ([#631](https://github.com/chadlis/hypotrail/issues/631)).
5. **Where the axes are recorded** (D5). The Study holds both, chosen at its creation and changed by a recorded act; each Decision keeps the values in force at its write ([#624](https://github.com/chadlis/hypotrail/issues/624), [#628](https://github.com/chadlis/hypotrail/issues/628)).
6. **The other decisions of D-981.**
   - D2: no paid journey runs in CI, which replays without a model; a paid demo runs on demand, at most USD 3 per journey ([#634](https://github.com/chadlis/hypotrail/issues/634)).
   - D3: the chat writes the lesson page, the notebook and the workbench after the final test is opened ([#618](https://github.com/chadlis/hypotrail/issues/618)).
   - D6: the sample rows of step 1 go in the notebook, not in the chat ([#619](https://github.com/chadlis/hypotrail/issues/619)).
   - D7: the write journal carries a declared time, outside the identity of the records ([#623](https://github.com/chadlis/hypotrail/issues/623)).
7. **How a new chat surface is accepted in phase 1.** AGENTS.md accepts a change to a user-facing surface of the journey "against the approved reference (`docs/parity/README.md`), by a reviewer who did not build it". A chat surface the reference has stays accepted that way. A chat surface the reference does not have, such as the automatic decision authority, the senior guidance depth or the audit, is accepted by a journey test without a model, run in CI, and by a fresh review by a reviewer who did not build it. Neither is the owner's approval, and no agent approves a design on his behalf: the owner reviews these surfaces at the end of phase 1. This point is provisional until he signs it.

## Consequences

- Until #630 builds point 4, the code keeps OD-2 everywhere: `journey advance` stops before the final test, as ADR 0005's and ADR 0010's dated lines of 2026-12-03 say, and ADR 0006's dated line of 2026-11-30 still describes the opening. The ticket that changes the code adds a dated line to each of them.
- Until #618 builds D3, the run tool's guard of ADR 0010's dated line of 2026-12-06 holds: once a final-test Attempt exists, the chat writes no deliverable.
- GLOSSARY gains the entries **Decision authority** and **Guidance depth**. Their fields land with #624 and #628.
- The rows of `docs/parity/table.md` already written stay as they are, signed or provisional.
- Paid live runs stay opt-in and never run in CI (AGENTS.md).

## Alternatives rejected

- **Building the chat and the panel together**: the owner's words of 15:30 UTC.
- **One word, "mode", for both axes**: Mode is the provenance of an Attempt, and `docs/product/PRODUCT.md` forbids reusing it with another meaning.
- **An automatic decision authority that stops before the final test**: the plan's recommendation for D1, which the owner changed with « Oui, mais automatique complet ».
