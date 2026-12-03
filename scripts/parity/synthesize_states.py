"""Derive synthetic `journey/1` states from committed captures made before the final test opened.

Each output is built from one capture in `tests/fixtures/parity/reference-en/<state>.json`
(the old `status --summary --digest` of the English twin's walk). It copies presentation
data from that capture, including any Development examples the panel shows. It lets wave-4
panel tickets build views. The harness requires a kept read for acceptance (D-136).

    python -I scripts/parity/synthesize_states.py            # write the local fixtures
    python -I scripts/parity/synthesize_states.py --check    # exit 1 when a generated fixture drifted
"""

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "tests" / "fixtures" / "parity" / "reference-en"
OUT = ROOT / "tests" / "fixtures" / "parity" / "synthetic"
STATES = (
    "01-discover_data", "02-prediction_time-pause", "03-feature_availability-pause", "04-split-pause",
    "05-error_metric-pause", "06-success_criterion-pause", "07-structural_eda-run", "08-preprocessing-pause",
    "09-train_eda-run", "10-train_eda-read", "11-models-run", "12-model_variant-pause", "13-model_choice-run",
    "14-model_choice-pause",
)
NOTE = (
    "Synthetic journey/1 states derived from English captures made before the final test opened. "
    "They are inputs for building panel views. T19b supplies kept reads for acceptance. "
    "The pause holds the captured question and picker labels. Chat-only evidence and recommendations are placeholders. "
    "As in the capture, steps.current lags pause.position at 10-train_eda-read and 11-models-run "
    "(Exploration current, the Models pause waiting); a new read derives both from one source."
)


class Refusal(Exception):
    pass


def _number(order: list, step: str | None) -> int | None:
    return order.index(step) + 1 if step is not None else None


def _steps(digest: dict, cards: dict, order: list) -> dict:
    texts = digest["texts"]["en"]
    moments = [{"id": moment["id"], "title": moment["title"], "steps": list(moment["steps"])} for moment in digest["moments"]]
    moment_of = {step: moment["id"] for moment in moments for step in moment["steps"]}
    rows, current = [], None
    for card in cards["steps"]:
        step, state = card["step"], card["state"]
        if state == "current" and current is None:
            current = {"step": step, "n": card["n"]}
        decided = card.get("decision")
        rows.append({
            "step": step, "n": card["n"], "name": card["name"], "short": card["short"],
            "title": texts["plan"][step], "moment": moment_of[step], "state": state,
            "value_words": texts["headlines"].get(step) if state == "done" else None,
            # The new read's Decision shape. Value ids are T19's, so option_id stays null here.
            "decision": {"decision_id": decided["decision_id"], "option_id": None, "level": "relayed"} if decided else None,
            "results": [],
            "reopened": False,
        })
    return {"total": len(order), "current": current, "recap": digest["next_action"]["plan_recap"], "moments": moments, "list": rows}


def _guide_text(action: dict) -> dict:
    """Place the old junior digest where the new pause keeps that kind of sentence (spec 2.2)."""
    text = action.get("junior_digest") or ""
    if text.startswith("Proposal on "):
        return {"proposal": text}
    if text.startswith("Next: "):
        return {"then": [{"text": text}]}
    return {"digest": [{"text": text}] if text else []}


def _pause(digest: dict, order: list) -> dict:
    action = digest["next_action"]
    old = action["pause"]
    position = old["position"]
    guide = _guide_text(action)
    return {
        "schema_version": "journey-pause/1",
        "id": position["step_id"],
        "kind": old["kind"],
        "position": {
            "step_id": position["step_id"], "n": _number(order, position["step_id"]),
            "total": position["total"], "completed": position["completed"],
        },
        "question": old["question"],
        "options": [
            {"id": option, "label": old["option_labels"][option], "recommended": option == old["recommended_option"]}
            for option in old["options"]
        ],
        "choice_options": [],
        "cited_ids": [],
        "delegable": False,
        "digest": guide.get("digest", []),
        "recommended": None,
        "value": {"id": None, "words": old["proposal_text"]} if old.get("proposal_text") else None,
        "proposal": guide.get("proposal"),
        "explain": [],
        "change_note": None,
        "then": {"text": guide.get("then", []), "commands": []},
        "panel_line": None,
        "limitations": [{"code": item["code"], "text": item["text"]} for item in old["limitations"]],
        "evidence": [],
    }


def _cards(cards: dict, order: list, moment_of: dict) -> dict:
    steps = []
    for card in cards["steps"]:
        steps.append({**card, "moment": moment_of[card["step"]]})
    return {"schema_version": "step-cards/1", "current": _number(order, cards["current"]), "total": cards["total"], "steps": steps}


def journey(capture: dict) -> dict:
    """One synthetic `journey/1` object from one English capture."""
    digest = capture["digest"]
    cards = digest["texts"]["en"]["step_cards"]
    order = [step["id"] for step in digest["plan"]]
    steps = _steps(digest, cards, order)
    moment_of = {step: moment["id"] for moment in steps["moments"] for step in moment["steps"]}
    final = digest["final_test"]
    return {
        "ok": True,
        "schema_version": "journey/1",
        "language": "en",
        # G-2: the old revision counter is the Write sequence the person sees.
        "write_sequence": digest["revision"],
        "steps": steps,
        "pause": _pause(digest, order),
        "cards": _cards(cards, order, moment_of),
        "todo": [],
        "since": [],
        "ledger": {"target_looks": digest["ledger"]["target_looks"]["total"], "lines": []},
        "deliverables": [],
        "pills": {
            "defensible": {
                "state": digest["defensibility"]["kind"],
                "points": [{"id": item["id"], "done": item["done"]} for item in digest["defensibility"]["checklist"]],
            },
            "mode": "guided",
            # A sealed test has no final-test Exposures.
            "final_test": {"state": final["status"], "rows": final["rows"], "exposures": 0},
        },
        "glossary": {},
        "predictions": [],
        "whatif": None,
        "after": None,
    }


def _dump(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def outputs(reference: Path) -> dict:
    files = {}
    for name in STATES:
        path = reference / f"{name}.json"
        if not path.is_file():
            raise Refusal(f"missing capture {path.name}")
        capture = json.loads(path.read_text(encoding="utf-8"))
        digest = capture["digest"]
        if digest["final_test"]["status"] != "sealed" or digest["ledger"]["final_test"]["openings"] != 0:
            raise Refusal(f"capture records a final-test opening in {path.name}")
        files[f"{name}.journey.json"] = _dump(journey(capture))
    files["manifest.json"] = _dump({
        "note": NOTE, "kept_read": False,
        "states": [{"state": name, "source": f"tests/fixtures/parity/reference-en/{name}.json"} for name in STATES],
    })
    return files


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args(argv)
    try:
        files = outputs(options.reference)
    except (Refusal, KeyError, ValueError) as error:
        print(f"SYNTHETIC_INPUT_INVALID: {error}", file=sys.stderr)
        return 2
    present = {path.name for path in options.out.iterdir()} if options.out.is_dir() else set()
    extra = sorted(present - set(files))
    if options.check:
        drifted = sorted(name for name, text in files.items()
                         if name not in present or (options.out / name).read_text(encoding="utf-8") != text)
        if drifted or extra:
            print(f"SYNTHETIC_DRIFT: {', '.join(drifted + extra)}", file=sys.stderr)
            return 1
        print(f"SYNTHETIC_MATCH {len(STATES)}")
        return 0
    if extra:
        print(f"SYNTHETIC_OUTPUT_NOT_CLEAN: {', '.join(extra)}", file=sys.stderr)
        return 2
    options.out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (options.out / name).write_text(text, encoding="utf-8")
    print(f"SYNTHETIC_WRITTEN {len(STATES)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
