# Where a human act happens, and how a record says it

Status: accepted; the owner's read is owed before any private Study (D-168)

## Context

A Decision whose author is `human` must mean that a person chose, but no record can show that today. The caller declares the channel of the person's words, and nothing checks it: `CHANNELS = ("panel", "choice", "chat_relayed")` (`src/hypotrail/core/decisions.py:69`). Every `words` object is built with `"authenticated": False` (`src/hypotrail/core/decisions.py:329`), whatever the channel. GLOSSARY, **Decision**, says the same: "`authenticated` is false, and the agent's own wording is never `words`".

The Copilot write tool, `hypotrail_decide` (`clients/vscode/src/tools.ts`), accepts `author: "human"` and declares `chat_relayed` for the words it is given. It asks for confirmation through VS Code's tool confirmation, which offers to always allow the tool. Once a user picks that option, the chat agent alone records a `human` Decision, and no dialog appears (chadlis/hypotrail#269). The panel's Record is meant to be the act that makes a Decision human: the panel sends `channel` "panel" and no `by`, since "it knows no person" (D-151 on chadlis/hypotrail#75, answer 6).

Owner decisions bound where such an act may happen:

- D-136 on chadlis/hypotrail#75: "Nothing that tells the reader what to do is computed by the client". A proxy Decision stays "◇ Decided by a rule, not by a person" until a validation record exists, and that validation "is a new record that cites the Decision. A Decision is never rewritten."
- D-148 on chadlis/hypotrail#75, item 1: "a proxy Decision that differs from the rule is marked, not refused".
- D-165 on chadlis/hypotrail#75: "The validation level is configurable. A pull request is the strongest level, not a required step, and no physical key is used. This applies to pre-registration and to the held-out pass." The PR is optional for framing too (item 2), and "The chat is allowed at every station except the held-out pass" (item 3).
- D-167 on chadlis/hypotrail#75: the outside kits hold "a separate evaluator job that alone reads the held-out labels".
- D-166 on chadlis/hypotrail#75: "#269 waits for J0-a, as ratified."

Hypotrail seals nothing: "Any future holdout mechanism needs its own explicit protocol and threat boundary." (`docs/product/ROADMAP.md:148`). The Plan and the Validation record are not built yet (ADR 0005, Consequences). The open points of the draft were answered by the owner's proxy (D-168 on chadlis/hypotrail#75).

## Decision

1. **One surface per act.**
   - The panel records: its Record is where a person's choice becomes a `human` Decision.
   - The chat prepares and relays. It may explain, draft a rule or the person's wording, and relay words, but its relay is never presented as the person's act.
   - A pull request is the strongest level.
   - The job is the outside evaluator (D-167), not a surface of Hypotrail. It has an identity the agents do not have, it runs the CLI, and it writes the final Decision of a reserved pass, such as the held-out pass, from a file. Hypotrail supplies only its commands.
2. **The channel values.** `words.channel` keeps `panel`, `choice` and `chat_relayed`, and gains `file_relayed`: the caller read the words from a file and relays them. The `source` of a Decision with the channel `file_relayed` names the outside act the file comes from, as non-empty declared text: a pull request citation (point 5), or the job's run and its account. It is not the path or digest of the words file, since the words are already stored whole. `source` stays a string, and there is no `decision/3`.
3. **`authenticated` stays always false.** Hypotrail checks no citation, so a cited act is still what the caller declares. A cited pull request raises the derived level mark only. `authenticated` may turn true only when Hypotrail itself has run a check and recorded it, and a later ADR decides that.
4. **The validation level is configurable** (D-165 items 1 and 2). The level is held in the Plan, as one key beside `rule`, `budget` and `delegation` (ADR 0005). The levels, strongest first, are:
   1. `pr`: `source` cites a merged pull request;
   2. `panel`: channel `panel` or `choice`;
   3. `relayed`: channel `chat_relayed` or `file_relayed`;
   4. `undeclared`: a `human` Decision with no words.

   A `proxy` Decision is off the scale. It reads "Decided by a rule, not by a person", and it takes the level of the Validation that cites it. A Decision written by a person through the CLI has the level of its declared channel: nothing tells a person from an agent at a terminal. Each Decision is shown with a mark of its level, and each level is labelled as declared. When its level is lower than the one in the Plan in force at its write, it also gets the mark "below the declared level". Both marks are derived when the Study is read and never stored. A Decision below the level is marked and never refused by `decide`, on a reserved pass too.
5. **A pull request citation** is written in `source` as `https://github.com/<owner>/<repo>/pull/<n>@<40-hex merge commit>`. Hypotrail checks only its form, offline, and never asks the forge. The mark reads "pr, cited, not checked by Hypotrail".
6. **The order rule and the wall are not configurable.**
   - The order rule: the rule and the declared level are recorded before the Study's first Exposure. It is read from the write journal, where the Exposure entries already are. It is shown at every level, and nothing is refused at write.
   - The wall: no agent of any kind, whether chat or terminal, reads the held-out labels or the per-Item results of a reserved pass. No surface does either, the panel included, until the final Decision is recorded. The wall is held by the evaluator's place and the job's identity, outside Hypotrail. No Hypotrail setting stands for it, and the validation level says nothing about it.
7. **#269.** The owner decides, after the J0-a trial, whether `hypotrail_decide` may still write `author: "human"` (D-164 and D-166 on chadlis/hypotrail#75). The two options:
   - **Option 1.** The tool refuses `author: "human"` before any start. It records `proxy` Decisions only, and a `human` Decision goes through the panel's Record or the CLI.
   - **Option 2.** The tool keeps `human`, and such a Decision carries a channel or mark that says the chat tool recorded it. The panel shows it as awaiting the person's validation, through the Validation record.

   Until that decision the tool does not change.

## Consequences

- **Durable formats.**
  - `file_relayed` becomes a value of `words.channel` in `decision/2`: the one durable addition, which stays once a record holds it. A record written before it stays valid and replays.
  - `authenticated` keeps its meaning, always false.
  - The level key arrives with the Plan slice, as part of the Plan record.
  - The level marks, the "below the declared level" mark and the order rule's display are read keys, computed when the Study is read. They can be removed without a migration.
- Until the Plan exists, the level is stated in the words of the pre-registration Decision and read by people, and the "below the declared level" mark waits for the Plan.
- GLOSSARY, **Decision**, gains a dated clarification for `file_relayed`. ADR 0004 gains a dated line for the `--channel` value and for the marks in `status --json`.
- If the job's account is shared with agents, `file_relayed` is worth no more than `chat_relayed`, and a cited pull request no more than `relayed`. The mark must then say so.
- Under option 1, recording moves out of the chat in the accompanied path. A `human` Decision from a terminal agent stays possible through the CLI, and only the agent's instructions close that path. Under option 2, the chat keeps recording, and the Validation record becomes a precondition for reading such a Decision as the person's.
- The Validation record, the Plan's level key, the check of a citation's form and the order rule's display are not built by this ADR. The wall's storage, the job's identity and the separate accounts are outside Hypotrail.

## Alternatives rejected

- **The channel as proof of identity**: the caller declares every channel (`decisions.py:68`), so reading `panel` as "the person chose" says more than the record holds.
- **`authenticated` true when an act is cited**: an agent with a terminal could pass a pull request URL as `--source` and get `authenticated: true`.
- **The level held in the Workload**: a change of level would then stop every Decision from applying, and one Workload serves a public twin and a private Study at different levels.
- **Finer ranks, such as the job above the chat**: Hypotrail cannot tell a job from a chat, so a finer rank would claim what the record does not hold.
- **The path or sha256 of the words file as `source`**: the words are already stored whole, and a path inside the evaluator's place means nothing to a reader.
- **An online check of the pull request**: the core imports nothing, and CI makes no network call. Such a check would be a later opt-in read.
- **A fixed level for every Study, with the pull request required**: D-165 items 1 and 2 make it "not a required step".
- **A physical key as the strongest level**: D-165 item 1, "no physical key is used".
- **A Decision below the level refused at write**: D-148 item 1, "marked, not refused". A reserved pass is protected by the wall, not by a refusal in the core.
- **Leaving #269 as it is**, with a note that "always allow" hands the choice to Copilot (option 3 of chadlis/hypotrail#269): the chat would then write `human` with no act of the person.
- **A configurable order rule or wall**: a low level would then let a Study hold results that the order and the wall exist to prevent.

## Open

- **#269**: option 1 or option 2. The owner decides after the J0-a trial.
- **A `file_relayed` Decision without `source`**: `decide` refuses it with `INVALID_ARGUMENTS` before the lock, as it refuses other wrong uses of its word options, or records it and marks it.
- **After the final Decision of a reserved pass**: only a person may open its Study in the panel, or an agent may too.
- **What leaves the wall before the final Decision**: an aggregate report with no question or answer text, or nothing.
- **Any spending on the wall**: the owner's.
- **The owner's read of this ADR** comes before any private Study fixes its record format. Public twins do not wait for it.

## Dated lines

- 2026-11-26: the open point on a `file_relayed` Decision without `source` is settled by its first answer: `decide` refuses it with `INVALID_ARGUMENTS`, exit 2, before the lock, and nothing is written; an empty `source` is refused the same way (D-172 on chadlis/hypotrail#75, as the amendment of chadlis/hypotrail#276 records it; built by chadlis/hypotrail#276). The same ticket derives the level of point 4 as the key `level` of each Decision in `status --json`.
- 2026-11-28: point 1 is amended for the accompanied journey (ADR 0010; D-278 on chadlis/hypotrail#75). On a Track that serves a journey, the chat records: at each pause the person picks an option or types their answer, and `journey answer`, started by the chat tool `hypotrail_answer`, records a `human` Decision with their words whole, channel `chat_choice` for a picked label and `chat_relayed` for a typed reply, `authenticated` false. The panel of the journey copies the question and records nothing. The panel's Record stays the act on a Track without a journey.
- 2026-11-28: point 7 (#269) is settled by the owner as option 2, without waiting for the Validation record (D-278 on chadlis/hypotrail#75): the chat tool keeps `human`, and every such Decision shows its level and "not authenticated" wherever it is shown, in the panel, the report and the chat. `journey answer` can answer only the pause the core offers, with an option the core offers; it takes no free question and never writes `proxy`.
- 2026-11-28: point 2 gains one channel value, `chat_choice` (D-283 on chadlis/hypotrail#75; D-278 on chadlis/hypotrail#75): a label the person picked in a chat picker, relayed by the agent. In point 4 it has the level `relayed`. `choice` keeps the level `panel`, so no existing Decision changes level.
  As for `file_relayed`, there is no `decision/3`.
- 2026-11-30: the sealed final test of a tabular Study is opened by a `human` Decision `journey:final_test` (Parity v1 T18; D-280 on chadlis/hypotrail#75, OD-2: « Rejoué comme avant quand la Workload le déclare et que la Study n'est pas protégée. "Une fois" compte les ouvertures ; une ouverture enregistre ses trois Exposures. Ailleurs, le jeu tenu à part reste chez l'évaluateur. »). `decide` refuses that question with any other author. The opening permits, under the Study's writer lock, one `run ml` on `public_check` for the Configuration the Decision names by citing its development Attempt and one for `mean_baseline`, each fitted on every development row, one `assess` of each and one `compare` of the two, three Exposures in all; everything else on `public_check` stays `PUBLIC_CHECK_REFUSED`. Only the first opening Decision opens: "once" counts openings. A protected Study, or a Workload without `final_test.opened_in_walk`, stays sealed. What is written after the opening is marked by today's `check_informed` only, which marks a Configuration absent from the first freeze; the wider mark "after the final test" is left to the journey's step 13. Before it sends that Decision, the Copilot write tool shows the extension's own modal, which "Always Allow" does not skip, and sends nothing unless the person opens the final test there.
- 2026-12-06: the chat writes the lesson page, the Study notebook and the workbench of a tabular Study after its final test's recorded opening (chadlis/hypotrail#618). The phase 1 plan asks, at D3, « Le chat écrit-il les livrables après l'ouverture du test final ? » and recommends « Oui pour la page de leçon, le notebook et l'établi. Les commandes qui lisent le test final restent hors du chat. » The owner validated the seven recommendations by tapping « Oui, mais automatique complet » ([D-981 on chadlis/hypotrail#75](https://github.com/chadlis/hypotrail/issues/75#issuecomment-7460021242)). His earlier words on [#597](https://github.com/chadlis/hypotrail/issues/597) are « à n'importe quel moment du chat ». This narrows D-165 item 3 as the Context quotes it ("The chat is allowed at every station except the held-out pass") and the 2026-11-30 line's "everything else on `public_check` stays `PUBLIC_CHECK_REFUSED`": these three files, which show the final test's recorded aggregates and none of its rows, are no longer refused to the chat's deliver tool. No act moves: the files record no Decision, and the chat still runs, assesses and compares nothing on `public_check` (ADR 0004, dated line of the same day, for the gate).
- 2026-12-06: the chat tools `hypotrail_answer` and `hypotrail_decide` ask the extension's own modal, which "Always Allow" does not skip, before they record a `human` Decision at a step the person answers alone, the core's `PERSON_ONLY_STEPS`: model choice, final test and conclusion. The final test keeps the modal of the 2026-11-30 line; model choice and conclusion gain one that names the step and shows what is recorded. For `hypotrail_answer`: the engine's words for the value when the engine has them, else the guide's restatement marked "Restatement written by the guide in the chat, shown to you"; at the conclusion, the conclusion text the Decision records as its option, whole; the person's words or picked label; and its confirmation's level line, typed or picked in the chat and relayed, ending "not authenticated". For `hypotrail_decide`: its confirmation's lines (the question, the option, the source when given, the words with their label), then a line ending "not authenticated" with the level the core gives the record (point 4): `pr` for a source citing a pull request at a commit, else `relayed` with words, else `undeclared`. Cancel sends nothing to the CLI. `hypotrail_decide` also refuses a `proxy` Decision at model choice and conclusion. The guard is on the Copilot tools only: the CLI's own Decisions, such as the defaults the automation records as `proxy`, do not go through them. Option 2 of chadlis/hypotrail#269 (the point 7 line of 2026-11-28) is the marking; this modal goes beyond it for these three steps, as tickets chadlis/hypotrail#625 and #269 ask. The other steps are unchanged and rest on that marking: their Decisions carry `chat_choice` or `chat_relayed` and show "not authenticated". The ticket belongs to the phase 1 plan (tracker chadlis/hypotrail#636), whose recommendations D1 to D7 the owner approved in D-981 on chadlis/hypotrail#75 (comment 7460021242); D-981 does not decide this modal. The automatic decision authority (D1 of D-981, chadlis/hypotrail#630) will lift these modals for its mode with its own dated line.
- 2026-12-07: under the `automatic` decision authority the final test is also opened by the automation's `proxy` Decision `journey:final_test`, recorded with the source "journey default" and the rationale of origin `engine` while the decision authority in force is `automatic` (D1 of D-981 on chadlis/hypotrail#75; ADR 0012, dated line of 2026-12-07; chadlis/hypotrail#630). This lifts the 2026-11-30 line for that decision authority only: under `accompanied` the opening is a `human` Decision, `decide` refuses that question with any other author, and the opening counts once. Under the `automatic` decision authority the per-step modals of the 2026-12-06 line are replaced by one modal of the extension before the automatic advance, shown while the Study's read says the final test is sealed: it says that the automatic decision authority takes every remaining Decision with the engine's defaults and opens the final test once, which cannot be undone, and nothing runs unless the person confirms it there; VS Code's "Always Allow" for a tool does not skip it. The words of the hand-back are declared, not authenticated, so the real guard is the person seeing that modal. The per-step modals still guard a `human` Decision at the three steps in every Study. A Study created with `init --automation until_final_test` stops before the final test until the person hands the decisions back by a recorded act (the coordinator's provisional routing).
