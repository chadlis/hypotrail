# The run tool's contract

`hypotrail_run` is the Copilot tool through which the chat runs a command of the CLI on a Study. It runs only the commands listed below, and it refuses some inputs before it starts the command. It may write records and advance the Study's Write sequence, but it never writes an act. The guard covers act writers, not record writers (D-174 on chadlis/hypotrail#75, item 4).

The corpus of command cases is `clients/vscode/test/run-tool-corpus/cases.jsonl`. It was written from this contract before the tool's code.

## The input

```json
{
  "type": "object",
  "properties": {
    "study": {
      "type": "string",
      "description": "The absolute path of the folder of the Study to run the command on, as a read or a refusal of these tools lists it. Required, even when the workspace holds one Study."
    },
    "command": {
      "type": "string",
      "enum": ["run", "import", "assess", "compare", "profile", "report", "explore", "recover"],
      "description": "The command of the CLI to run. import is always refused: a person runs an Import through the CLI."
    },
    "arguments": {
      "type": "array",
      "items": { "type": "string" },
      "description": "The arguments after the command, one string each: for run, the Track (ml or agent) first, then the options, each as --name=value or as --name followed by its value. Leave out --study, --read-sequence and --json: the tool passes them."
    },
    "read_sequence": {
      "type": "integer",
      "minimum": 0,
      "description": "The write_sequence of the Study as last read. Required for run, assess, compare, report, explore and recover; profile writes nothing and does not take it."
    }
  },
  "required": ["study", "command", "arguments"]
}
```

## The commands

The tool runs only these commands, each with only the options its row lists. An option is given once, as `--name=value` or as `--name` followed by its value. In the second form, a value that starts with `--` is read as a missing value. The tool passes each option as one argument, `--name=value`, so that no value is read as an option. A name is never shortened, and it is compared as written.

| Command | Track | Options the chat gives | Read sequence |
|---|---|---|---|
| `run` | `ml` | `--config`, `--partition`, `--request-id`, `--retry-of` | passed |
| `run` | `agent` | `--mode`, `--config`, `--request-id`, `--retry-of` | passed |
| `assess` | none | `--observations`, `--scorer`, `--references` | passed |
| `compare` | none | `--control`, `--candidate`, `--factor` | passed |
| `profile` | none | none | not passed |
| `report` | none | `--out`, `--lesson`, `--handoff`, `--notebook`, `--workbench` | passed |
| `explore` | none | `--analysis`, `--column`, `--request-id` | passed |
| `recover` | none | `--attempt`, `--words` | passed |

For `run agent`, the only value of `--mode` the tool passes is `scripted_fixture`. For `recover`, the tool parses `--words` as one JSON list of the person’s whole messages and passes the list on standard input. The command accepts only an Attempt id and the relayed messages. The scope check is against the actual Attempt in the Study. The tool checks the current pause for a recoverable Attempt at the supplied Write sequence and presents the messages for confirmation. The marked CLI command checks Development fit bounds and the Write sequence inside the writer lock. It records the interruption and keeps the original messages as an unverified relay in the existing reason. The ordinary `run` command and a later retry have their own confirmation and request.

For commands other than the recovery input described above, the tool starts the CLI with the program and first arguments of `contract.json` (`program`, `first_arguments`), from the checkout root, with no shell. The arguments after them are, in this order:

1. the command, then the Track for `run`;
2. `--study=<the Study's absolute path>`;
3. each option the chat gives, as `--name=value`, in the order given;
4. `--read-sequence=<read_sequence>`, except for `profile`;
5. `--json`.

What the CLI checks is left to the CLI: a required option that is missing, an unknown Configuration, Scorer or id, a stale Write sequence (`STUDY_CHANGED`). The tool reports the CLI's answer as printed, and it never starts the command again.

These are Hypotrail's own commands and no kit status is needed to run them. The `explore` writer records one development analysis under the CLI's Write sequence and request checks.

VS Code asks the person to confirm each call before the command starts, unless they chose "Always Allow" for the tool.

## What the tool reads before it starts the command

The tool takes the facts below from the arguments. For `assess`, `compare` and `report`, it also reads the Study through `status --study=<path> --json`, the read of `hypotrail_read_study`, which writes nothing. It never reads a file of the Study.

- An Attempt's Partition is `attempts[].partition` of that read, the Partition of the Observation set the Attempt produced (D-175 on chadlis/hypotrail#75).
- `assess` would touch the Attempt whose `observation_set_id` is the value of `--observations`.
- `compare` would touch the Attempts whose Observation sets are cited by the Assessments named by `--control` and `--candidate`, through `assessments[].observation_set_id`.
- `report` would touch every Attempt of the Study.

Ids are compared without their surrounding white space and without regard to case. An id that the read does not hold touches no Attempt, and the CLI then refuses it.

The tool's `status` check gives early feedback. The bridge also sets `HYPOTRAIL_RUN_TOOL=1` in the command's child environment. For `run ml`, the CLI refuses `public_check` under the Study's writer lock with `PUBLIC_CHECK_REFUSED`, except for the two fits of a tabular Study's opened final test (Parity v1 T18). For `assess`, `compare` and `report`, the CLI checks the Write sequence and the Partition under the Study's writer lock before opening Attempt or derived payloads. It uses the Attempt manifest as well as any Observation set, so `report` also refuses a protected Attempt with no Observation set. A guarded report gathers and renders while holding the same lock. If this check discovers a `public_check` Attempt, the CLI returns `PUBLIC_CHECK_REFUSED`. A tabular Study's `assess` and `compare` apply the final-test gate instead: they take `public_check` only as the opened final test permits, once each. The report returns `REPORT_SCOPE_UNVERIFIED` before gathering when an Attempt's Partition or the source of an Assessment or Comparison is unknown. Scripted fixtures have no Workload Case Partition. The guard governs Attempts and their derived results. Shared Workload inputs retain their recorded integrity checks. Direct CLI use follows its usual contract.

## What is refused before any command starts

A refusal starts no command: nothing is written, and the Write sequence does not move. The tool checks the rules in the order of the table below and gives the code of the first rule that refuses. A row with two codes gives the one its text names. Only the checks after the read in the order start the read.

For the scans of live Mode and protected Partitions, an argument or Partition value is lowercased, and every white space, `-` and `_` is removed.

| Code | When |
|---|---|
| `STUDY_NOT_FOUND` | `study` is not the absolute path of one of the Studies the walk finds in the workspace. |
| `COMMAND_NOT_ALLOWED` | `command` is not exactly one of the eight commands of the input: `decide`, `deviation`, `init`, `status`, `figures`, `data` and `spike` included, and any other spelling. Guided recovery without the person’s messages also has this refusal. |
| `IMPORT_REFUSED` | `command` is `import`: a person runs an Import through the CLI, since no read gives the Partition of an Import's population before it is recorded. |
| `ARGUMENTS_NOT_VALID` | `arguments` is not a list of strings. |
| `LIVE_MODE_REFUSED` | An argument holds `llmlive` once normalized. For `recover` the scan applies to the Attempt id. Or, for `run` with `agent` first, an option name that is not exactly one of its row's names is a prefix, in any case, of an option that only `llm_live` takes: `--partition`, `--repeats`, `--model`, `--cases`, `--episode-cost-limit-usd` or `--price-list`. Or the value of `--mode` is not `scripted_fixture`. |
| `PUBLIC_CHECK_REFUSED` | An argument holds `publiccheck` once normalized. For `recover` the scan applies to the Attempt id. |
| `ARGUMENTS_NOT_VALID` | For `run`, the first argument is neither `ml` nor `agent`. |
| `ARGUMENTS_NOT_VALID`, `OPTION_NOT_ALLOWED` | The options are read in the order given, and the first that fails gives its code. An argument that is not an option stands where no value is taken, or an option of its command's row has no value: `ARGUMENTS_NOT_VALID`. An option is not one of its command's row: `OPTION_NOT_ALLOWED`, with `--study`, `--json`, `--read-sequence`, `--examples-dir`, `--help`, `-h` and every shortened name included. |
| `OPTION_REPEATED` | An option is given more than once. |
| `RANKING_HELD_OUT_REFUSED` | The value of `--partition` is `heldout` once normalized. |
| `ARGUMENTS_NOT_VALID` | Recovery is missing an Attempt id or its message list is malformed. |
| `READ_SEQUENCE_MISSING` | The command is not `profile`, and `read_sequence` is not an integer of 0 or more. |
| `RANKING_HELD_OUT_REFUSED`, `STATUS_UNREADABLE` | For `assess`, `compare` and `report`, the read of the Study did not succeed. A protected ranking refusal keeps its code. Other unsuccessful reads give `STATUS_UNREADABLE`. |
| `PUBLIC_CHECK_REFUSED` | For `assess`, `compare` and `report`, an Attempt the command would touch has the Partition `public_check` (D-174 item 4; D-165 item 3: "The chat is allowed at every station except the held-out pass."). |
| `STATUS_UNREADABLE` | The current Journey pause could not be read for recovery. |
| `STUDY_CHANGED` | The current pause gives a different Write sequence from the requested recovery. |
| `ATTEMPT_NOT_RECOVERABLE` | The current pause does not list the requested Attempt for recovery. |
| `CANCELLED` | The recovery request was cancelled before the writer started. |

`decide` and `deviation` are refused because they are act writers: "The chat prepares and relays." (ADR 0006, Decision 1). `llm_live` is refused because it is a paid live run (D-174 item 4). A `public_check` read is refused because there is no chat at the held-out pass (D-165 item 3). The opened final test of a tabular Study (D-280, OD-2) is not started by this tool: the tool's scan above is unchanged, and the opening's writes run in the CLI under its gate.

`hypotrail_deliver` starts `report` with `--lesson`, `--notebook` or `--workbench` through the same checks, except the `PUBLIC_CHECK_REFUSED` row on the Attempts a `report` would touch. The bridge sets `HYPOTRAIL_DELIVER_TOOL=1` for this tool only, beside `HYPOTRAIL_RUN_TOOL=1`. With both, the CLI admits `public_check` Attempts for these three files under the Study's writer lock only once the Study's write journal records the final test's opening, and records the Exposure as a direct report does. Without a recorded opening, including a `public_check` Attempt with none, it refuses them with `PUBLIC_CHECK_REFUSED`, and it always refuses them for an ordinary `report` and for `--handoff`. The three files show the final test's recorded aggregates, never one of its rows. A `report --lesson`, `--notebook` or `--workbench` started through `hypotrail_run` gets no deliver marker: this tool's scan refuses it, and the CLI would too. The phase 1 plan's D3 recommends « Oui pour la page de leçon, le notebook et l'établi. Les commandes qui lisent le test final restent hors du chat. », validated by the owner (D-981 on chadlis/hypotrail#75).

The ranking `held_out` Partition is available only in the declared evaluator CLI context (D-264). The tool and the panel start their CLI processes without the evaluator declaration. Their status reads refuse the protected Study before opening its records.

## What the tool gives back

- A refusal: its code, why it refused, and that nothing was started.
- The CLI's answer: the object it printed, its error with the exit code, or what the bridge holds of a call that got no usable answer. A command that got no usable answer may have written. The tool does not start it again, and it asks for a new read of the Study first.

A successful writer reply includes `panel_line`, taken from the current verified journey pause when available, and `details_line`. For `run`, `details_line` names the Configuration, request and Observation set. An unavailable pause leaves `panel_line` null and the saved command result stays available. Other writers have a null `details_line`.
