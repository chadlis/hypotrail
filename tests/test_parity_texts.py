"""Source provenance for Parity v1 journey content."""

from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parity" / "port_content.py"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL)


@pytest.fixture
def source_tree(tmp_path):
    git(tmp_path, "init", "--quiet")
    sources = {
        "framework/mlkit/study/content/steps.yaml": b"steps: {}\n",
        "framework/mlkit/study/content/steps_fr.yaml": b"steps: {}\n",
        "clients/vscode-companion/media/copy/core.js": b"HT.copy.core = {};\n",
        "framework/mlkit/study/state.py": b"title = _t('French', 'English')\n",
        "framework/mlkit/study/extension.py": b"from xyz import fixture\n",
        "framework/mlkit/study/understanding/render.py": b"title = {'en': 'Review'}\n",
        "framework/mlkit/study/content/ignore.csv": b"synthetic-private-data\n",
        "use-cases/synthetic/held-out.csv": b"synthetic-private-data\n",
    }
    for name, content in sources.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    git(tmp_path, "add", "--all")
    git(tmp_path, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "Synthetic source tree")
    return tmp_path, git(tmp_path, "rev-parse", "HEAD").decode().strip(), sources


def test_inventory_reads_only_the_pinned_code_and_content_blobs(source_tree):
    root, revision, files = source_tree
    (root / "framework/mlkit/study/content/steps.yaml").write_bytes(b"dirty: true\n")
    program = runpy.run_path(str(SCRIPT))
    sources = program["read_sources"](root, revision)
    paths = {
        "framework/mlkit/study/content/steps.yaml",
        "framework/mlkit/study/content/steps_fr.yaml",
        "clients/vscode-companion/media/copy/core.js",
        "framework/mlkit/study/state.py",
        "framework/mlkit/study/understanding/render.py",
    }
    assert [entry.path for entry in sources] == sorted(paths)
    assert {entry.path: entry.digest for entry in sources} == {path: sha256(files[path]).hexdigest() for path in paths}
    assert {entry.path: entry.content for entry in sources} == {path: files[path] for path in paths}


def test_source_selection_refuses_an_unpinned_revision(source_tree):
    root, _, _ = source_tree
    program = runpy.run_path(str(SCRIPT))
    with pytest.raises(ValueError, match="full commit"):
        program["read_sources"](root, "HEAD")


def test_yaml_selects_english_without_trimming_cooked_source_strings():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/content/steps.yaml",
        b"surface:\n  title:\n    en: '  English copy  '\n    fr: 'French copy'\n"
        b"  context: |\n    First line\n    Second line\n"
        b"  inherit_fr: 'French copy'\n"
        b"  fr_labels: {next: 'French copy'}\n"
        b"  framing: [Frame, 'value: {{slot:split:folds|int}}']\n",
    )
    assert program["read_english_yaml"](source) == {
        "surface": {
            "title": {"en": "  English copy  "},
            "context": "First line\nSecond line\n",
            "framing": ["Frame", "value: {{slot:split:folds|int}}"],
        },
    }


def test_standalone_french_catalog_is_not_parsed():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/content/steps_fr.yaml", b"ignored: [not parsed\n",
    )
    assert program["read_english_yaml"](source) is None


def test_python_extracts_english_syntax_without_evaluating_a_module():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/junior.py",
        b"raise RuntimeError('must never execute')\n"
        b"_t(lang, '  Exact  ', 'French')\n"
        b"_t(lang, f'Value {issued!r:>{width}}' + (' yes' if allowed else ' no'), 'French')\n",
    )
    first, second = program["read_english_python"](source)
    assert first == {"line": 2, "column": 0, "english": {"kind": "literal", "value": "  Exact  "}}
    assert second["line"] == 3 and second["column"] == 0
    expression = second["english"]
    assert expression["kind"] == "add"
    left = expression["left"]
    assert left["parts"][0] == {"kind": "literal", "value": "Value "}
    value = left["parts"][1]
    assert (value["kind"], value["name"], value["expression"], value["conversion"]) == ("hole", "value_1", "issued", "r")
    assert value["format"]["parts"][0] == {"kind": "literal", "value": ">"}
    assert value["format"]["parts"][1]["expression"] == "width"
    assert expression["right"] == {
        "kind": "if", "condition": "allowed",
        "then": {"kind": "literal", "value": " yes"},
        "else": {"kind": "literal", "value": " no"},
    }


def test_javascript_copy_keeps_literals_and_template_slots_without_running_it():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/core.js",
        b"(function (HT) {\n"
        b"  throw new Error('must not run');\n"
        b"  HT.copy.core = {title: '  Exact  ', stage: n => `stage ${n}`};\n"
        b"})(Hypotrail);\n",
    )
    catalog = program["read_english_javascript"](source)
    assert catalog["file"] == source.path and catalog["sha256"] == source.digest
    root, = catalog["exports"]
    assert root["name"] == "core"
    title, stage = root["value"]["entries"]
    assert title["key"] == "title" and title["value"]["value"] == "  Exact  "
    first, slot, _ = stage["value"]["body"]["parts"]
    assert first["value"] == "stage " and slot["expression"] == "n"
    assert [issue["kind"] for issue in catalog["issues"]] == ["unresolved-statement"]


def test_regression_cv_glossary_uses_the_legacy_overlay_order():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/content/glossary.yaml",
        b"terms:\n  excluded: {definition: Binary}\n  shared: {label: Shared, definition: Base}\n"
        b"binary_only: [excluded]\n"
        b"regression_terms:\n  shared: {label: '  Regression  ', definition: Regression}\n"
        b"cv_terms:\n  shared: {definition: 'CV', example: Example}\n  excluded: {definition: Binary CV}\n"
        b"regression_cv_terms:\n  shared: {definition: '  Regression CV  '}\n",
    )
    assert program["static_catalog"](source) == {
        "schema_version": "journey-content/1",
        "language": "en",
        "kind": "glossary",
        "data": {"terms": {"shared": {
            "label": "  Regression  ",
            "definition": "  Regression CV  ",
            "example": "Example",
        }}},
    }


def test_regression_predictions_and_step_cards_keep_their_exact_english_shape():
    program = runpy.run_path(str(SCRIPT))
    learn = program["Source"](
        "framework/mlkit/study/content/learn.yaml",
        b"predictions:\n"
        b"  - {task: binary, id: discarded, question: Binary}\n"
        b"  - {task: regression, id: kept, question: '  Predict before looking.  '}\n",
    )
    cards = program["Source"](
        "framework/mlkit/study/content/step_cards.yaml",
        b"schema: hypotrail.content.step_cards/1\n"
        b"steps:\n  discover_data:\n    title: {en: '  Look  ', fr: Regardez}\n"
        b"questions: {}\nframes: {}\n",
    )
    assert program["static_catalog"](learn)["data"] == {"predictions": [
        {"task": "regression", "id": "kept", "question": "  Predict before looking.  "}
    ]}
    assert program["static_catalog"](cards)["data"] == {
        "steps": {"discover_data": {"title": {"en": "  Look  "}}},
        "questions": {},
        "frames": {},
    }


def test_regression_steps_use_whole_task_overrides_then_cv_field_overlays():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/content/steps.yaml",
        b"steps:\n  models: {name: Binary, omitted: Binary}\n  policy: {name: Policy}\n"
        b"regression_steps:\n  models: {name: Regression, detail: Keep}\n"
        b"cv_steps:\n  models: {name: Binary CV, removed: Binary}\n"
        b"regression_cv_steps:\n  models: {name: '  Regression CV  '}\n"
        b"moments:\n  - {id: compare, title: '  Compare models  ', steps: [models, policy]}\n"
        b"regression_moments:\n  compare: [models]\n"
        b"pending: Pending\nstale: Stale\n",
    )
    data = program["static_catalog"](source)["data"]
    assert data == {
        "steps": {"models": {"name": "  Regression CV  ", "detail": "Keep"}},
        "moments": [{"id": "compare", "title": "  Compare models  "}],
        "pending": "Pending",
        "stale": "Stale",
    }


def test_lesson_and_its_supporting_report_keep_the_legacy_overlay_order():
    program = runpy.run_path(str(SCRIPT))
    lesson = program["Source"](
        "framework/mlkit/study/content/lesson.yaml",
        b"ui: {title: {en: Shared, fr: Partage}, subtitle: Shared}\n"
        b"regression: {ui: {title: {en: '  Regression  '}}}\n"
        b"summary: {best_binary: Binary, intro: Shared}\n"
        b"figures: {policy: Binary, observed: Shared}\n"
        b"binary: {ui: {title: {en: Binary}}}\n",
    )
    report = program["Source"](
        "framework/mlkit/study/content/report.yaml",
        b"summary: {title: Base, body: Base}\n"
        b"notebook: {title: Excluded}\nsections: {workbench: Excluded, rows: Shared}\n"
        b"cross_validation: {summary: {title: CV, foot: CV}}\n"
        b"regression:\n  summary: {title: Regression, body: '  Regression  '}\n"
        b"  cross_validation: {summary: {title: '  Regression CV  '}}\n",
    )
    assert program["lesson_catalog"](lesson, report)["data"] == {
        "lesson": {
            "ui": {"title": {"en": "  Regression  "}, "subtitle": "Shared"},
            "summary": {"intro": "Shared"},
            "figures": {"observed": "Shared"},
        },
        "report": {
            "summary": {"title": "  Regression CV  ", "body": "  Regression  ", "foot": "CV"},
            "sections": {"rows": "Shared"},
        },
    }


def test_engine_step_texts_read_the_pinned_regression_branches_without_importing():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/state.py",
        b"raise RuntimeError('legacy state must never execute')\n"
        b"STEPS = ({'id': 'split', 'title': ' Split ', 'question': 'Old split', 'pause': 2},)\n"
        b"REGRESSION_STEPS = (STEPS[0], {'id': 'models', 'title': ' Fit ', 'question': 'Old fit'},"
        b" {'id': 'train_eda', 'title': 'Old title'}, {'id': 'preprocessing', 'title': 'Prepare'})\n"
        b"DISCOVER_STEP = {'title': ' Discover '}\n"
        b"SUCCESS_STEP = {'title': ' Set a criterion ', 'question': 'Binary'}\n"
        b"REGRESSION_SUCCESS_STEP = dict(SUCCESS_STEP, question=' Regression ')\n"
        b"PREPROCESSING_STEP = {'title': ' Prepare '}\n"
        b"ERROR_METRIC_STEP = {'title': ' Choose how to measure '}\n"
        b"STRUCTURAL_EDA_STEP = {'title': ' Check the data '}\n"
        b"VARIANT_STEP = {'title': ' Define variants '}\n"
        b"FINAL_TEST_STEP = {'title': ' Open once ', 'question': 'Binary'}\n"
        b"CV_STEP_TEXTS = {'split': {'question': ' Shared CV '}, 'models': {'question': 'Binary CV'}}\n"
        b"REGRESSION_CV_STEP_TEXTS = {**CV_STEP_TEXTS, 'models': {'question': ' Regression CV '}}\n"
        b"STRUCTURAL_TRAIN_EDA_TEXTS = {(BINARY, True): {'title': 'Binary'},"
        b" (REGRESSION, True): {'title': 'Regression CV target'}}\n"
        b"STRUCTURAL_PREPROCESSING_QUESTION = ' Structure first '\n"
        b"B1_REGRESSION_STEPS = tuple(dict(s, question=' Regression final ')"
        b" if s['id'] == FINAL_TEST else s for s in unavailable)\n",
    )
    steps = program["read_engine_step_texts"](source)
    assert steps["split"] == {"title": " Split ", "question": " Shared CV "}
    assert steps["models"] == {"title": " Fit ", "question": " Regression CV "}
    assert steps["train_eda"] == {"title": "Regression CV target"}
    assert steps["preprocessing"] == {"title": " Prepare ", "question": " Structure first "}
    assert steps["success_criterion"] == {"title": " Set a criterion ", "question": " Regression "}
    assert steps["final_test"] == {"title": " Open once ", "question": " Regression final "}
    assert steps["error_metric"] == {"title": " Choose how to measure "}


def test_manifest_checks_all_reviewed_dispositions_and_binds_them_to_source_bytes(source_tree):
    root, revision, _ = source_tree
    program = runpy.run_path(str(SCRIPT))
    sources = program["read_sources"](root, revision)
    dispositions = {source.path: ("ported", "English fixture copy.") for source in sources}
    dispositions["framework/mlkit/study/content/steps_fr.yaml"] = ("not in v1", "French twin.")
    manifest = program["source_manifest"](sources, dispositions, revision)
    assert manifest == {
        "source_commit": revision,
        "sources": [
            {
                "path": source.path, "sha256": source.digest,
                "status": dispositions[source.path][0], "reason": dispositions[source.path][1],
            }
            for source in sources
        ],
    }
    with pytest.raises(ValueError, match="Every pinned source"):
        program["source_manifest"](sources, {}, revision)
    incomplete = {**dispositions, sources[0].path: ("pending", "No selection yet.")}
    with pytest.raises(ValueError, match="Unresolved release disposition"):
        program["source_manifest"](sources, incomplete, revision)


@pytest.fixture
def select_content():
    return runpy.run_path(str(SCRIPT))["select_content"]


def test_cv_activities_replace_specs_and_relabel_only_labels(select_content):
    raw = {
        "regression_activities": {
            "split": {"label": "Old"},
            "fit.linear": {"nested": [{"label": "Training", "key": "Training"}]},
        },
        "regression_cv_activities": {"split": {"label": "Folds"}},
        "regression_metrics": ["mae"],
        "cv_labels": {"Training": "Development"},
        "policy_metrics": ["Binary"],
    }
    assert select_content("activities.yaml", raw) == {
        "activities": {
            "split": {"label": "Folds"},
            "fit.linear": {"nested": [{"label": "Development", "key": "Training"}]},
        },
        "regression_metrics": ["mae"],
    }
    assert raw["regression_activities"]["fit.linear"]["nested"][0]["label"] == "Training"


def test_digest_excludes_binary_entries_and_applies_regression_activity_copy(select_content):
    raw = {
        "decisions": {"policy": "Binary", "split": "Shared"},
        "activities": {"fit.logistic": "Binary", "fit.baseline": "Old", "eda.quality": "Shared"},
        "regression": {"activities": {"fit.baseline": "Mean"}},
        "templates": {"result_added_rules": "Binary", "confirmed": "  Done  "},
        "junior_templates": {"result_replaced_rules": "Binary", "other": "Shared"},
        "activity_fallback": "Fallback",
        "slot_with_column": "Slot",
        "junior_causes": {},
        "effects": {},
        "causes": {},
    }
    assert select_content("digest.yaml", raw) == {
        "decisions": {"split": "Shared"},
        "activities": {"eda.quality": "Shared", "fit.baseline": "Mean"},
        "templates": {"confirmed": "  Done  "},
        "junior_templates": {"other": "Shared"},
        "activity_fallback": "Fallback",
        "slot_with_column": "Slot",
        "junior_causes": {},
        "effects": {},
        "causes": {},
    }


def test_drafts_select_cv_reasoning_and_matching_figure_metadata(select_content):
    row = {"restatement": "Holdout", "restatement_cv": "  CV {{n}}  ", "rationale": "Why"}
    raw = {
        "drafts": {"policy": {}, "model_choice": {"fit.linear": row, "fit.baseline": row}},
        "figures": {"policy": {}, "model_choice": {"n": {"fmt": "int"}}},
    }
    assert select_content("drafts.yaml", raw) == {
        "drafts": {"model_choice": {
            model: {"restatement_cv": "  CV {{n}}  ", "rationale": "Why"}
            for model in ("fit.linear", "fit.baseline")
        }},
        "figures": {"model_choice": {"n": {"fmt": "int"}}},
    }


def test_evidence_selects_cv_headlines_and_regression_diagnostics(select_content):
    raw = {
        "changes": {"policy.parameter": "Binary", "policy.rule_type": "Binary", "split": "Shared"},
        "regression_headlines": {"diag.regression": "Diagnostic", "diag.final_test": "Final", "split": "Old"},
        "regression_cv_headlines": {"split": "Folds"},
    }
    assert select_content("evidence.yaml", raw) == {
        "headlines": {"diag.regression": "Diagnostic", "diag.final_test": "Final", "split": "Folds"},
        "changes": {"split": "Shared"},
    }


def test_named_python_templates_match_source_and_track_bindings():
    import ast
    from inspect import getsource
    from string import Formatter

    from hypotrail.ml.tabular.journey import duplicate_counts

    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/junior.py",
        b"def duplicates_line(out, group_policy, lang):\n"
        + b"\n" * 512
        + b"    if not out.get('n_groups'):\n"
        b"        return _t(lang, '  None {here}.  ', 'French')\n"
        b"    if group_policy:\n"
        b"        pass\n"
        b"        return _t(lang, f'{out[\"n_rows\"]} rows in {out[\"n_groups\"]} groups. Kept together.', 'French')\n"
        + b"\n" * 6
        + b"    return _t(lang, f'{out[\"n_rows\"]} rows in {out[\"n_groups\"]} groups.', 'French')\n",
    )
    data = program["read_duplicate_texts"](source)
    calls = {
        node.lineno: node.args[1] for node in ast.walk(ast.parse(source.content))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_t"
    }
    assert data["none"].encode() == calls[515].value.encode()
    result, = (node for node in ast.parse(getsource(duplicate_counts)).body[0].body
               if isinstance(node, ast.Return))
    binder = result.value
    expressions = {key.value: value for key, value in zip(binder.keys, binder.values, strict=True)}
    for name, line in (("grouped", 518), ("ungrouped", 525)):
        restored = []
        for literal, field, format_spec, conversion in Formatter().parse(data[name]):
            if literal:
                restored.append(ast.Constant(literal))
            if field is not None:
                assert format_spec == "" and conversion is None
                restored.append(ast.FormattedValue(expressions[field], -1, None))
        assert ast.dump(ast.JoinedStr(restored)) == ast.dump(calls[line])
    values = duplicate_counts({"n_rows": 17, "n_groups": 4})
    assert data["ungrouped"].format_map(values) == "17 rows in 4 groups."


def test_named_template_rejects_an_unmapped_expression():
    program = runpy.run_path(str(SCRIPT))
    with pytest.raises(ValueError, match="Unmapped journey template"):
        program["named_template"]({
            "kind": "hole",
            "expression": "out.get('n_rows')",
            "conversion": None,
            "format": None,
        }, {})


def test_panel_step_card_copy_selects_the_english_literals_and_named_parameters():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/stepcard.js",
        b"HT.copy.stepcard = {"
        b"  nowHeading: (i, n) => `  Now ${i}/${n}  `,"
        b"  blocks: {picture: '  Picture  ', answer: 'Look'},"
        b"  cited: n => `record ${n}`,"
        b"  anotherLanguage: {fr: 'French'}"
        b"};\n",
    )
    assert program["read_panel_copy"](source) == {
        "nowHeading": {"template": "  Now {i}/{n}  ", "parameters": ["i", "n"]},
        "blocks": {"picture": "  Picture  ", "answer": "Look"},
        "cited": {"template": "record {n}", "parameters": ["n"]},
    }


def test_panel_step_card_copy_refuses_an_unbound_template_expression():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/stepcard.js",
        b"HT.copy.stepcard = {nowHeading: n => `Now ${unknown(n)}`};\n",
    )
    with pytest.raises(ValueError, match="Unmapped panel template"):
        program["read_panel_copy"](source)


def test_companion_copy_retains_names_and_the_exact_panel_line_prefix():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/companion_env.py",
        b"TITLES = {'en': 'Title', 'fr': external()}\n"
        b"ANCHOR_LABELS = {'en': {'now': 'Now'}}\n"
        b"CONTENT_LABELS = {'en': {'done': 'Done', 'answer_rules': 'Legacy rule'}}\n"
        b"DRAWER_LABELS = {'en': {'notions': ' My notions '}}\n"
        b"STEP_LABELS = {'en': {'policy': 'Binary', 'split': ' Split '}}\n"
        b"STEP_NAMES = {'en': {'policy': 'Binary', 'split': 'Split'}}\n"
        b"EDA_CARD_LABELS = {'en': {'eda.target_rate': 'Binary', 'eda.mean_by': 'Mean'}}\n"
        b"FIGURE_LABELS = {'en': {'split': 'the split'}}\n"
        b"LINE_MARK = {'en': '> **Panel** : '}\n"
        b"LINES = {'en': {'path_figure': LINE_MARK['en'] + '{step} to {figure}'}}\n",
    )
    copy = program["read_companion_copy"](source)
    assert copy == {
        "title": "Title",
        "anchor_labels": {"now": "Now"},
        "content_labels": {"done": "Done"},
        "drawer_labels": {"notions": " My notions "},
        "step_labels": {"split": " Split "},
        "step_names": {"split": "Split"},
        "eda_card_labels": {"eda.mean_by": "Mean"},
        "figure_labels": {"split": "the split"},
        "line_mark": "> **Panel** : ",
        "lines": {"path_figure": "> **Panel** : {step} to {figure}"},
    }


def test_computation_copy_preserves_words_and_leaves_notebook_progress_out():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/progress.py",
        b"STATES = {'en': ('started', 'running', 'done in', 'stopped after')}\n"
        b"STEP_WORDS = {'en': {'fold': 'fold', 'grid': 'grid value'}}\n"
        b"DELIVERABLES = {'en': 'The report and the notebook'}\n",
    )
    assert program["read_progress_copy"](source) == {
        "started": "started",
        "running": "running",
        "done": "done in",
        "stopped": "stopped after",
        "fold": "fold",
        "grid": "grid value",
    }


def test_guidance_copy_keeps_the_first_member_of_each_bilingual_option():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/guidance.py",
        b"OPTION_LABELS = {'adopt': (' I adopt this decision ', load_french()),"
        b" 'change': ('Change something', 'Modifier')}\n",
    )
    assert program["read_english_pairs"](source, "OPTION_LABELS") == {
        "adopt": " I adopt this decision ", "change": "Change something",
    }


def test_audience_copy_keeps_the_regression_words_without_policy_copy():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/audience.py",
        b"DECISION_WORDS = {'policy': 'a rule', 'model_choice': ' a model '}\n"
        b"STEP_WORDS = {'models': 'the model fits'}\n"
        b"ACTIVITY_WORDS = {'diag.binary': 'binary', 'diag.regression': 'diagnostics'}\n"
        b"MODEL_WORDS = {'fit.linear': 'the linear model', 'fit.logistic': 'binary'}\n"
        b"VERDICT_WORDS = {'adopt_policy': 'binary', 'inconclusive': 'inconclusive'}\n"
        b"CV_METHOD_WORDS = {'kfold_stratified': 'binary', 'kfold_quantile': 'target quantiles',"
        b" 'temporal_folds': 'folds in time order'}\n",
    )
    assert program["read_audience_copy"](source) == {
        "decision_words": {"model_choice": " a model "},
        "step_words": {"models": "the model fits"},
        "activity_words": {"diag.regression": "diagnostics"},
        "model_words": {"fit.linear": "the linear model"},
        "verdict_words": {"inconclusive": "inconclusive"},
        "cv_method_words": {"kfold_quantile": "target quantiles", "temporal_folds": "folds in time order"},
    }


def test_panel_page_and_learning_copy_omit_out_of_scope_ui():
    program = runpy.run_path(str(SCRIPT))
    page = program["Source"](
        "clients/vscode-companion/media/copy/page.js",
        b"HT.copy.page = {"
        b" languageNames: {en: 'English', fr: 'French'},"
        b" contents: {data_card: 'The data card', answer_rules: 'Removed'},"
        b" tasks: {regression: 'Regression', binary: 'Scoring'},"
        b" since: 'Since your last visit', now: name => `Now ${name}`"
        b"};\n",
    )
    learn = program["Source"](
        "clients/vscode-companion/media/copy/learn.js",
        b"HT.copy.learn = {"
        b" layerTitle: 'Concepts', cardStep: name => `Step: ${name}`,"
        b" sessionLogOff: 'Out', exportPlanInChat: 'Out', askInsert: 'Out', exportButton: 'Export'"
        b"};\n",
    )
    assert program["read_panel_copy"](page) == {
        "languageNames": {"en": "English"},
        "contents": {"data_card": "The data card"},
        "tasks": {"regression": "Regression"},
        "since": "Since your last visit",
        "now": {"template": "Now {name}", "parameters": ["name"]},
    }
    assert program["read_panel_copy"](learn) == {
        "layerTitle": "Concepts",
        "cardStep": {"template": "Step: {name}", "parameters": ["name"]},
        "exportButton": "Export",
    }


def test_named_template_keeps_python_conversion_and_formatting():
    import ast

    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/criterion.py",
        b"_t(lang, f'{point:g} from {measure!r}', 'French')\n",
    )
    record, = program["read_english_python"](source)
    fields = {ast.dump(ast.parse(name, mode="eval").body): name for name in ("point", "measure")}
    template = program["named_template"](record["english"], fields)
    assert template == "{point:g} from {measure!r}"
    assert template.format(point=8.125, measure="Relative error") == "8.125 from 'Relative error'"


def test_pinned_python_literal_selection_rejects_dynamic_copy():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/criterion.py",
        b"_t(lang, '  Metric  ', 'French')\n_t(lang, f'{shape}', 'French')\n",
    )
    assert program["read_selected_python_literals"](source, {1: "criterion"}) == {
        "criterion": "  Metric  ",
    }
    with pytest.raises(ValueError, match="Pinned literal not found"):
        program["read_selected_python_literals"](source, {2: "criterion"})


def test_defensibility_copy_keeps_the_checklist_and_explanation_verbatim():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/panel_digest.py",
        b"DEFENSIBILITY_NOTE = {'en': {'meaning': '  Exact  ',"
        b" 'checklist': {'final_test_opened_once': 'The final test, opened once'},"
        b" 'not_alarm': 'Still pending', 'limits_lead': 'Limits:'}, 'fr': not_needed()}\n",
    )
    assert program["read_defensibility_copy"](source) == {
        "meaning": "  Exact  ",
        "checklist": {"final_test_opened_once": "The final test, opened once"},
        "not_alarm": "Still pending",
        "limits_lead": "Limits:",
    }


def test_panel_chart_copy_keeps_accessible_labels_and_simple_bindings():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/stepcard.js",
        b"HT.copy.stepcard = {"
        b"  obsPred: {aria: (model, hi) => `Observed against predicted, ${model}; up to ${hi}  `},"
        b"  summary: {q25: 'low quartile'},"
        b"  brief: {source: 'Use-case brief', pending: 'PDF import is excluded'}"
        b"};\n",
    )
    assert program["read_panel_copy"](source) == {
        "obsPred": {"aria": {
            "template": "Observed against predicted, {model}; up to {hi}  ",
            "parameters": ["model", "hi"],
        }},
        "summary": {"q25": "low quartile"},
        "brief": {"source": "Use-case brief"},
    }


def test_panel_copy_does_not_treat_parser_recovery_as_pinned_source():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/stepcard.js",
        b"HT.copy.stepcard = {more: 'Read more'\n",
    )
    with pytest.raises(ValueError, match="Invalid pinned JavaScript"):
        program["read_panel_copy"](source)


def test_port_verifies_the_actual_binding_source_instead_of_duplicated_expressions():
    import ast

    program = runpy.run_path(str(SCRIPT))
    binding = b'def duplicate_counts(out):\n    return {"rows": out["n_rows"], "groups": out["n_groups"]}\n'
    fields = program["read_binding_fields"](binding, "duplicate_counts")
    expected = {
        ast.dump(ast.parse('out["n_rows"]', mode="eval").body): "rows",
        ast.dump(ast.parse('out["n_groups"]', mode="eval").body): "groups",
    }
    assert fields == expected
    with pytest.raises(ValueError, match="Ambiguous journey binding"):
        program["read_binding_fields"](binding.replace(b'"n_rows"', b'"n_groups"'), "duplicate_counts")


def test_lesson_chart_copy_retains_reading_order_and_guardrails():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/lesson.js",
        b"HT.copy.lesson = {"
        b" guide: {why: 'Why this chart', attn: 'Watch out'},"
        b" read: {histogram: {steps: [' First  ', 'Second'], attn: 'How to read it'}},"
        b" developmentRows: n => `${n} development rows`"
        b"};\n",
    )
    assert program["read_panel_copy"](source) == {
        "guide": {"why": "Why this chart", "attn": "Watch out"},
        "read": {"histogram": {"steps": [" First  ", "Second"], "attn": "How to read it"}},
        "developmentRows": {"template": "{n} development rows", "parameters": ["n"]},
    }


def test_figures_keep_regression_titles_and_handoff_copy_without_azure():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/figures.js",
        b"HT.copy.figures = {"
        b" frames: {final: 'Final evidence'},"
        b" residuals: {scatterTitle: m => `Observed out of fold: ${m}`},"
        b" after: {handoffLead: 'Reviewer handoff', azureTitle: 'Azure ML export plan'},"
        b" fallbackHeadlines: {discover_data: (rows, dev, sealed) => (rows ? `${rows} / ${dev} / ${sealed}` : 'Data read'),"
        b" models: 'Compared out of fold'}"
        b"};\n",
    )
    assert program["read_panel_copy"](source) == {
        "frames": {"final": "Final evidence"},
        "residuals": {"scatterTitle": {"template": "Observed out of fold: {m}", "parameters": ["m"]}},
        "after": {"handoffLead": "Reviewer handoff"},
        "fallbackHeadlines": {
            "discover_data": {
                "parameters": ["rows", "dev", "sealed"],
                "variants": {"with_rows": "{rows} / {dev} / {sealed}", "without_rows": "Data read"},
            },
            "models": "Compared out of fold",
        },
    }
    changed = program["Source"](source.path, source.content.replace(
        b"(rows, dev, sealed) => (rows ? `${rows} / ${dev} / ${sealed}` : 'Data read')",
        b"x => unknown(x)",
    ))
    with pytest.raises(ValueError, match="Unmapped compound panel template signature"):
        program["read_panel_copy"](changed)


def test_availability_timeline_keeps_english_reasons_as_source_strings():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/case_display.py",
        b"REASONS = {'unknown': (' Not documented ', load_french()),"
        b" 'target': ('Measured after the moment', 'Mesure apres')}\n",
    )
    assert program["read_english_pairs"](source, "REASONS") == {
        "unknown": " Not documented ",
        "target": "Measured after the moment",
    }


def test_after_study_copy_keeps_the_handoff_sentence_and_omits_azure():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/after_study.py",
        b"def junior_text(supported, reason, words, lang):\n"
        b"    if lang == 'fr':\n"
        b"        head = 'French'\n"
        b"        return head\n"
        b"    head = ('  Reviewer ' 'handoff.  ')\n"
        b"    tail = f'Azure ML export: {reason}'\n"
        b"    return head + tail\n",
    )
    assert program["read_after_study_copy"](source) == {"handoff": "  Reviewer handoff.  "}


def test_evidence_copy_preserves_regression_labels_and_omits_binary_and_notebook_copy():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/evidence.js",
        b"HT.copy.evidence = {"
        b" includesZero: '  The interval includes zero.  ',"
        b" reference: {binary: 'Baseline', regression: 'Reference'},"
        b" fits: {'fit.linear': 'Linear', 'fit.logistic': 'Logistic'},"
        b" purposes: {out_of_fold_evaluation: 'Model evaluation', validation_policy_selection: 'Rule selection'},"
        b" showInNotebook: 'Show in notebook'"
        b"};\n",
    )
    assert program["read_panel_copy"](source) == {
        "includesZero": "  The interval includes zero.  ",
        "reference": {"regression": "Reference"},
        "fits": {"fit.linear": "Linear"},
        "purposes": {"out_of_fold_evaluation": "Model evaluation"},
    }


def test_compound_chart_templates_keep_both_branches_and_exact_spacing():
    from hypotrail.ml.tabular.journey import folds_aria_variant, summary_axis_variant, trend_axis_variant

    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/stepcard.js",
        b"HT.copy.stepcard = {"
        b"folds: {aria: (k, n, col, sealed) => `${k} folds${sealed ? `; ${sealed} sealed` : ''}.`},"
        b"summary: {axis: (target, unit, n) => `${target}${unit && unit !== target ? ` (${unit})` : ''} - ${n} rows`},"
        b"trend: {axis: (col, k) => (k ? `${col}, ${k} bins` : col)}"
        b"};\n",
    )
    port = program["read_panel_copy"](source)
    folds = port["folds"]["aria"]["variants"]
    assert folds[folds_aria_variant("0")].format(k="five", sealed="0") == "five folds; 0 sealed."
    assert folds[folds_aria_variant("")].format(k="five") == "five folds."
    summary = port["summary"]["axis"]["variants"]
    assert summary[summary_axis_variant("MPG", "mpg")].format(target="MPG", unit="mpg", n="six") == "MPG (mpg) - six rows"
    assert summary[summary_axis_variant("MPG", "MPG")].format(target="MPG", n="six") == "MPG - six rows"
    trend = port["trend"]["axis"]["variants"]
    assert trend[trend_axis_variant("four")].format(col="Weight", k="four") == "Weight, four bins"
    assert trend[trend_axis_variant("")].format(col="Weight") == "Weight"
    changed = program["Source"](source.path, source.content.replace(b"sealed ?", b"some_other_value ?"))
    with pytest.raises(ValueError, match="Unmapped compound Step Card"):
        program["read_panel_copy"](changed)


def test_statement_copy_is_bound_to_the_track_and_preserves_the_english_fallbacks():
    from hypotrail.ml.tabular.journey import comparison_claim_fields, criterion_claim_fields, metric_claim_fields

    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/statements.py",
        b"def render(kind, language, statement, metric, shown):\n"
        b"    if kind == 'metric_observed':\n"
        b'        text = "French" if language == "fr" else f\'Observed {metric} on {statement.get("population", "the stated population")}: {shown}.\'\n'
        b"    elif kind == 'comparison_observed':\n"
        b'        text = "French" if language == "fr" else f\'Observed paired difference from {statement.get("reference_model")}: {shown}.\'\n'
        b"    elif kind == 'criterion_assessment':\n"
        b"        status = statement.get('status', 'undetermined')\n"
        b'        text = "French" if language == "fr" else f\'Criterion assessment: {status} ({shown}).\'\n',
    )
    port = program["read_statement_copy"](source)
    assert port["metric_observed"].format_map(metric_claim_fields({}, "MAE", "2.4 mpg")) == (
        "Observed MAE on the stated population: 2.4 mpg."
    )
    assert port["comparison_observed"].format_map(comparison_claim_fields(
        {"reference_model": "the mean reference"}, "-1.1 mpg",
    )) == "Observed paired difference from the mean reference: -1.1 mpg."
    assert port["criterion_assessment"].format_map(criterion_claim_fields({}, "2.4 mpg")) == (
        "Criterion assessment: undetermined (2.4 mpg)."
    )
    changed = program["Source"](source.path, source.content.replace(b"{shown}", b"{another_number}", 1))
    with pytest.raises(ValueError, match="Unmapped journey template"):
        program["read_statement_copy"](changed)


def test_release_manifest_lists_reviewed_pinned_sources():
    program = runpy.run_path(str(SCRIPT))
    manifest = json.loads((SCRIPT.parents[2] / "docs/parity/content-manifest.json").read_bytes())
    assert manifest["source_commit"] == program["LEGACY_COMMIT"]
    paths = [entry["path"] for entry in manifest["sources"]]
    assert len(paths) == 69
    assert paths == sorted(set(paths))
    for entry in manifest["sources"]:
        assert len(bytes.fromhex(entry["sha256"])) == sha256().digest_size
        assert entry["status"] in {"ported", "not in v1"}
        assert entry["reason"].strip()


def test_release_manifest_reuses_published_dispositions_without_a_second_map():
    program = runpy.run_path(str(SCRIPT))
    original = {"sources": [
        {"path": "first", "sha256": "first digest", "status": "ported", "reason": "English copy."},
        {"path": "second", "sha256": "second digest", "status": "not in v1", "reason": "French twin."},
    ]}
    assert program["manifest_dispositions"](original) == {
        "first": ("ported", "English copy."),
        "second": ("not in v1", "French twin."),
    }
    with pytest.raises(ValueError, match="Duplicate source disposition"):
        program["manifest_dispositions"]({"sources": [*original["sources"], original["sources"][0]]})


def test_sample_note_preserves_source_and_binds_the_two_measured_values():
    from hypotrail.ml.tabular.journey import sample_note_fields

    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/exposure.py",
        b'SAMPLE_NOTE = {"en": "These eight rows were shown at step 1, before the split.", "fr": unknown()}\n',
    )
    template = program["read_sample_note"](source)
    assert template == "These {sample_rows_in_words} rows were shown at step {discover_step}, before the split."
    assert template.format_map(sample_note_fields("eight", 1)) == (
        "These eight rows were shown at step 1, before the split."
    )
    assert template.format_map(sample_note_fields("six", 2)) == "These six rows were shown at step 2, before the split."


def test_decision_and_what_if_copy_omit_removed_modes_and_binary_copies():
    program = runpy.run_path(str(SCRIPT))
    decisions = program["Source"](
        "clients/vscode-companion/media/copy/decisions.js",
        b"HT.copy.decisions = {"
        b" historyTitle: ' History ', modeNames: {training: 'Training'},"
        b" artefactNames: {report: 'Report', notebook: 'Notebook'},"
        b" slotWords: {'policy.evaluation': 'Rule', 'evaluate.regression': 'Models'}"
        b"};\n",
    )
    whatif = program["Source"](
        "clients/vscode-companion/media/copy/whatif.js",
        b"HT.copy.whatif = {common: {title: ' What if? '}, regression: {title: 'Models'}, binary: {title: 'Rules'}};\n",
    )
    assert program["read_panel_copy"](decisions) == {
        "historyTitle": " History ",
        "artefactNames": {"report": "Report"},
        "slotWords": {"evaluate.regression": "Models"},
    }
    assert program["read_panel_copy"](whatif) == {
        "common": {"title": " What if? "}, "regression": {"title": "Models"},
    }


def test_overview_copy_retains_report_and_regression_labels():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/overview.js",
        b"HT.copy.overview = {"
        b" sinceStart: ' Since the start ', deliverable: {report: 'Report', notebook: 'Notebook'},"
        b" journeyLabels: {conclusion: 'Conclusion', policy: 'Rule'},"
        b" criterion: {reduction: 'Error reduction', points: 'Rule points'},"
        b" marimoName: x => x, v0: {note: 'Old tab'}"
        b"};\n",
    )
    assert program["read_panel_copy"](source) == {
        "sinceStart": " Since the start ",
        "deliverable": {"report": "Report"},
        "journeyLabels": {"conclusion": "Conclusion"},
        "criterion": {"reduction": "Error reduction"},
    }


def test_automatic_mode_keeps_the_review_wording_and_stops_before_the_final_test():
    from hypotrail.ml.tabular.journey import automatic_programme_fields, automatic_review_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["automation"]
    assert copy["stop_before_final"] == "I stopped before the final test, as planned."
    assert copy["review_restatement"].format_map(automatic_review_fields("Metric", "MAE")) == (
        "Metric: MAE (value recorded by the automatic mode, not yet in your words)."
    )
    assert copy["programme"].format_map(automatic_programme_fields(["split", "fit"])) == (
        "On the programme: split; fit."
    )


def test_eda_copy_selects_direct_regression_fields_without_running_spreads():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/eda.js",
        b"HT.copy.eda = {binary: {summaryTerm: 'Binary'}, regression: {"
        b" ...unknown(), data: unknown(), summaryTerm: ' Target distribution ',"
        b" byTitle: column => `Target mean by ${column}`"
        b"}};\n",
    )
    assert program["read_panel_copy"](source) == {"regression": {
        "summaryTerm": " Target distribution ",
        "byTitle": {"template": "Target mean by {column}", "parameters": ["column"]},
    }}


def test_junior_copy_resolves_only_reviewed_static_bindings():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/junior.js",
        b"const limitText = {open_holds: ' A condition is open ', workbench_not_tracked: 'Excluded'};\n"
        b"const groups = {needs: 'needs you'};\n"
        b"const other = unknown();\n"
        b"HT.copy.junior = {limitText, groups, other, digestFallback: 'The study changed.'};\n",
    )
    assert program["read_panel_copy"](source) == {
        "limitText": {"open_holds": " A condition is open "},
        "groups": {"needs": "needs you"},
        "digestFallback": "The study changed.",
    }


def test_junior_panel_keeps_regression_names_and_limit_fallback():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    panel = catalog["data"]["panel"]["junior"]
    assert panel["decisionName"]["model_variant"] == "the variant to compare"
    assert "policy" not in panel["decisionName"]
    assert panel["changedName"]["fit.baseline"] == "the baseline"
    assert panel["modelName"]["baseline"] == "the reference (predict the mean)"
    assert panel["modelName"]["known"]["fit.variant:2"] == "the second variant"
    assert panel["limitFallback"]["template"].format(label="An unfamiliar limit") == "An unfamiliar limit."


def test_junior_panel_keeps_since_sentences_and_recorded_decision_value_words():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    panel = catalog["data"]["panel"]["junior"]
    digest = panel["digestText"]
    assert digest["activities"]["eda.mean_by"] == "A target mean by group"
    assert digest["result_replaced"]["template"].format(
        activity="A target mean by group", column_suffix=" of weight",
    ) == "A target mean by group of weight was computed again."
    assert digest["hold_resolved_words"]["template"].format(
        decision="the split", hold_words=' "Get more data"', resolution_words="More data arrived",
    ) == 'Your condition on the split, "Get more data", was resolved in your words: "More data arrived".'
    value = panel["value"]
    assert value["division"]["folds"]["template"].format(folds=5) == (
        "Cross-validation in 5 folds: every row is predicted once by a model that did not see it"
    )
    assert value["feature_availability"]["uncertain_kept"]["template"].format(
        count=1, columns="weight",
    ) == "1 uncertain, kept (weight)"
    assert value["criterion"]["template"].format(percent=20) == (
        "Adopt only if the validation error is at least 20% below the reference (predict the mean)"
    )
    assert value["final_test"]["template"].format(model="the linear model") == (
        "Open the final test once for the linear model"
    )


def test_picker_copy_keeps_regression_verdicts_and_binds_the_split_fold_count():
    from hypotrail.ml.tabular.journey import split_question_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    picker = catalog["data"]["python"]["pickers"]
    assert picker["verdicts"] == {
        "adopt_model": "Adopt the chosen model",
        "keep_baseline": "Keep the reference (predict the mean)",
        "inconclusive": "Do not conclude (inconclusive)",
    }
    action = {"default_value": {"folds": True}, "recommended": {"value": {"folds": 5}}}
    assert picker["questions"]["split_folds"].format_map(split_question_fields(action)) == (
        "Do you evaluate with this 5-fold cross-validation?"
    )
    assert split_question_fields({"default_value": {"folds": 1}}) == {"folds": None}


def test_guide_copy_keeps_plan_words_and_non_training_handoff():
    from hypotrail.ml.tabular.journey import question_follow_up_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    guide = catalog["data"]["python"]["guide"]
    assert guide["plan"]["lead"] == "The plan, in order: "
    assert guide["plan"]["current"].format(step="Data", n=1, total=14) == (
        "Current step: Data (1 of 14)."
    )
    assert guide["guided_proposal_tail"] == "If it suits you, say that you adopt it; otherwise say what you change."
    assert guide["decision_after_run"].format_map(question_follow_up_fields("Which model do you choose?")) == (
        "Once it is done, you decide: Which model do you choose?"
    )


def test_trial_copy_keeps_regression_family_and_group_labels():
    from hypotrail.ml.tabular.journey import dropped_group_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    trials = catalog["data"]["python"]["trials"]
    assert trials["family"]["ebm"] == "an Explainable Boosting Machine"
    assert trials["regularisation"]["weak"] == "weaker regularisation"
    assert trials["drop_group"].format_map(dropped_group_fields({"group": "Engine"})) == (
        'without the group "Engine"'
    )
    assert "draft.tuned.binary" not in trials["advice"]
    assert trials["last_separator"] == " and "


_EDA_COMPOSITION_FIXTURE = b"""const AVAILABILITY = {kept: " Available "};
const data = task => ({
  structural: task === 'regression' ? ' no target figure ' : 'no outcome read',
  targetLater: task === 'regression' ? 'Target distribution' : 'Outcome rate',
  availability: AVAILABILITY,
  dictionaryTitle: n => `Dictionary (${n})`,
  rowsTitle: 'Unseeded sample',
  meaningsLabel: 'Choose French',
  unrelated: forbidden(),
});
const quality = word => ({
  eyebrow: ` Quality, no ${word} `,
  chipNoMissing: 'No missing cell',
  chipRare: n => (n === '1' ? ' one rare category ' : `${n} rare categories`),
});
const named = word => ({
  quality: quality(word),
  looksLead: ` Looks at the ${word} so far: `,
  unrelated: forbidden(),
});
const common = {
  eyebrows: {targetSummary: 'Training', correlation: 'Predictors', targetRate: 'Binary'},
  explorationTitle: 'Training rows',
  bannerLead: 'Base banner',
  hint: 'Use the old workbench',
  cv: {
    eyebrows: {targetSummary: ' Development ', targetRate: 'Still binary'},
    explorationTitle: 'Development rows',
    hint: 'Use the old workbench in CV',
  },
};
HT.copy.eda = {
  binary: {summaryTerm: 'Binary only'},
  regression: {
    ...common,
    ...named('target'),
    data: data('regression'),
    summaryTerm: ' Regression text ',
    cv: {
      ...common.cv,
      explorationTitle: 'Override development rows',
      requestQuestion: (activity, column) => (activity === 'eda.distribution'
        ? `Distribution of ${column} in development rows?`
        : `Mean by ${column}?`),
    },
  },
};
"""


def test_eda_composition_preserves_effective_cv_words_and_source_spacing():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/eda.js", _EDA_COMPOSITION_FIXTURE,
    )
    copy = program["read_panel_copy"](source)["regression"]
    assert copy["looksLead"] == " Looks at the target so far: "
    assert copy["explorationTitle"] == "Override development rows"
    assert copy["eyebrows"] == {"targetSummary": " Development ", "correlation": "Predictors"}
    assert copy["data"]["structural"] == " no target figure "
    assert copy["data"]["availability"] == {"kept": " Available "}
    assert copy["quality"]["eyebrow"] == " Quality, no target "
    assert not {"hint", "cv"}.intersection(copy)
    changed = program["Source"](source.path, source.content.replace(b"named('target')", b"named('outcome')"))
    with pytest.raises(ValueError, match="Unmapped EDA"):
        program["read_panel_copy"](changed)


def test_eda_quality_and_request_question_preserve_the_original_choice_of_copy():
    from hypotrail.ml.tabular.journey import eda_rare_category_variant, eda_request_question_variant

    program = runpy.run_path(str(SCRIPT))
    path = "clients/vscode-companion/media/copy/eda.js"
    copy = program["read_panel_copy"](program["Source"](path, _EDA_COMPOSITION_FIXTURE))["regression"]
    rare = copy["quality"]["chipRare"]["variants"]
    assert rare[eda_rare_category_variant("1")] == " one rare category "
    assert rare[eda_rare_category_variant("4")].format(n="4") == "4 rare categories"
    questions = copy["requestQuestion"]["variants"]
    assert questions[eda_request_question_variant("eda.distribution")].format(column="Weight") == (
        "Distribution of Weight in development rows?"
    )
    assert questions[eda_request_question_variant("eda.mean_by")].format(column="Weight") == "Mean by Weight?"
    changed = _EDA_COMPOSITION_FIXTURE.replace(b"n === '1'", b"n === '2'")
    with pytest.raises(ValueError, match="Unmapped compound EDA"):
        program["read_panel_copy"](program["Source"](path, changed))


def test_adoption_precondition_copy_keeps_english_evidence_refusal():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/preconditions.py",
        b"ADOPTION_MESSAGES = {'evidence': {'en': '  Final evidence is missing.  ', 'fr': unavailable()}}\n",
    )
    assert program["read_adoption_copy"](source) == {"evidence": "  Final evidence is missing.  "}


def test_eda_chart_explanations_keep_their_number_insertion_boundaries():
    program = runpy.run_path(str(SCRIPT))
    path = "clients/vscode-companion/media/copy/eda.js"
    source = _EDA_COMPOSITION_FIXTURE.replace(
        b"  bannerLead: 'Base banner',",
        b"  bannerLead: 'Base banner',\n"
        b"  signalLegend: () => ['Uses ', ' folds.'],\n"
        b"  noLeak: () => ['Nothing reaches ', '.'],\n"
        b"  together: (a, b) => [`${a} and ${b} are the same `, ' rows.'],\n"
        b"  leakLine: metric => [` reaches ${metric === 'AUC' ? 'an AUC' : 'an R\xc2\xb2'} of `, '.'],\n"
        b"  notAtPredictionHint: name => `${name} is excluded. ` + 'Read its chart.',",
    )
    copy = program["read_panel_copy"](program["Source"](path, source))["regression"]
    assert copy["signalLegend"] == {"parameters": [], "segments": ["Uses ", " folds."]}
    assert copy["noLeak"] == {"parameters": [], "segments": ["Nothing reaches ", "."]}
    assert copy["together"] == {
        "parameters": ["a", "b"], "segments": ["{a} and {b} are the same ", " rows."],
    }
    assert copy["leakLine"] == {"parameters": ["metric"], "segments": [" reaches an R² of ", "."]}
    assert copy["notAtPredictionHint"] == {
        "parameters": ["name"], "template": "{name} is excluded. Read its chart.",
    }
    changed = source.replace(b"metric === 'AUC'", b"metric !== 'AUC'")
    with pytest.raises(ValueError, match="Unmapped panel template"):
        program["read_panel_copy"](program["Source"](path, changed))


def test_lesson_findings_keep_bound_numbers_separate_from_words():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/lesson.js",
        b"HT.copy.lesson = {concl: {"
        b"  histogram: (lo, hi, n) => ['The fullest range runs from ', lo, ' to ', hi, ', with ', n, ' rows.'],"
        b"  corrNone: 'No pair reaches the flag level.'"
        b"}};\n",
    )
    assert program["read_panel_copy"](source) == {
        "concl": {
            "histogram": {
                "parameters": ["lo", "hi", "n"],
                "segments": ["The fullest range runs from ", {"parameter": "lo"}, " to ", {"parameter": "hi"},
                             ", with ", {"parameter": "n"}, " rows."],
            },
            "corrNone": "No pair reaches the flag level.",
        },
    }


def test_guide_proposal_and_scheduled_activity_keep_the_original_words():
    from hypotrail.ml.tabular.journey import guide_proposal_fields, guide_recommendation_fields, guide_run_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    guide = copy["guide"]
    audience = copy["audience"]
    assert guide["proposal"].format_map(guide_proposal_fields("prediction_time", "Use the known columns.", audience)) == (
        'Proposal on the prediction moment: "Use the known columns."'
    )
    assert guide["scheduled_activity"].format_map(guide_run_fields("eda.distribution:weight", audience)) == (
        "Next: the distribution of a column (weight), run without asking you."
    )
    assert guide["scheduled_activity"].format_map(guide_run_fields("fit.variant:2", audience)) == (
        "Next: the second variant model, run without asking you."
    )
    assert guide["recommendation"].format_map(guide_recommendation_fields({"why": "Use the fixed plan."})) == (
        "Recommended: Use the fixed plan."
    )


def test_data_card_copy_keeps_sealed_count_target_and_sample_wording():
    from hypotrail.ml.tabular.journey import guide_sealed_count_fields, guide_target_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    card = catalog["data"]["python"]["guide"]["data_card"]
    assert card["sealed"].format_map(guide_sealed_count_fields(1200)) == (
        "The holdout (final test), 1,200 rows, stays sealed and is opened once at the end."
    )
    assert card["target"].format_map(guide_target_fields("weight", "kg")) == "The target is weight (kg)."
    assert card["target"].format_map(guide_target_fields("weight", "")) == "The target is weight."
    assert "eight development rows" in card["explanation"].format(sample_rows_in_words="eight")
    assert "six development rows" in card["explanation"].format(sample_rows_in_words="six")


def test_criterion_status_copy_keeps_the_population_and_original_warning():
    from hypotrail.ml.tabular.journey import guide_criterion_status_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    criterion = copy["guide"]["criterion_status"]
    assert criterion["line"].format_map(guide_criterion_status_fields(
        copy["legacy_zero_copy"]["uncertain"], criterion["development"],
    )) == "The success criterion is uncertain (its confidence interval includes 0) on the development set."
    assert criterion["final"] == "on the holdout (final test)"


def test_automatic_decision_explains_where_the_recorded_value_came_from():
    from hypotrail.ml.tabular.journey import automatic_decision_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    automatic = copy["automation"]["decision"]
    assert automatic["restatement"].format_map(automatic_decision_fields("prediction_time", copy["audience"])) == (
        "Automatic decision on the prediction moment: the engine's value, recorded by the "
        "automatic mode chosen at launch, to review in your own words at the end."
    )
    assert automatic["rationale"] == (
        "Recorded by the automatic mode with the value the engine drafts or recommends, or by its fixed "
        "rule where it recommends nothing; never the junior's words."
    )


def test_data_drawer_keeps_its_sealed_partition_and_protocol_wording():
    from hypotrail.ml.tabular.journey import data_drawer_partition_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    drawer = catalog["data"]["python"]["data_drawer"]
    assert drawer["ungrouped"] == "Other columns"
    assert drawer["sealed_partition"].format_map(data_drawer_partition_fields({"rows": 1200})) == (
        "1200 rows are set aside as the final test. This view does not read them; the local source file remains accessible."
    )
    assert drawer["note"] == (
        "These are development rows only; the final test stays sealed. The card shows what the columns mean and a "
        "few rows, never how often the outcome occurs: that is explored after the split, on the rows it leaves for "
        "exploration. The test is reserved by the protocol; the local source file remains accessible. Confirmations "
        "are agent-reported, not independently authenticated. Cross-study history is not enforced."
    )


def test_final_test_guard_copy_preserves_the_recovery_steps():
    from hypotrail.ml.tabular.journey import (
        opening_configuration_fields,
        opening_reconfirmation_fields,
        opening_result_fields,
    )

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    guard = copy["opening"]
    fields = opening_result_fields(
        "the reference model and the linear model", [guard["outdated_inputs"]], guard["sealed"],
    )
    assert guard["outdated_results"].format_map(fields) == (
        "The final test is opened on current results only, and these are not current: "
        "the reference model and the linear model. Why: they were computed from results that are no longer current. "
        "Run them again first, then open the final test. No final-test row was read: the final test is still sealed."
    )
    assert guard["refresh_results"].format_map(fields) == (
        "First " "run again: the reference model and the linear model."
    )
    assert guard["changed_configuration"].format_map(opening_configuration_fields(
        "the mean baseline", "the linear model",
    )) == "You confirmed it for the mean baseline, and the study now chooses the linear model."
    assert guard["reconfirm_decisions"].format_map(opening_reconfirmation_fields(
        ["model_choice", "conclusion"], copy["audience"],
    )) == "Then confirm again: the model choice and the conclusion."
    assert guard["reconfirm_final_test"] == (
        "Then confirm the final test again, in your own words, on the configuration the study then chooses."
    )


def test_activity_labels_preserve_legacy_variant_and_column_suffixes():
    from hypotrail.ml.tabular.journey import activity_label_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    labels = catalog["data"]["python"]["activity_labels"]
    ordinals = labels["ordinals"]
    assert labels["variant"].format_map(activity_label_fields(
        {"label": "Fit the variant"}, "fit.variant", "3", ordinals,
    )) == "Fit the variant, the third one"
    assert labels["column"].format_map(activity_label_fields(
        {"label": "Distribution"}, "eda.distribution", "weight", ordinals,
    )) == "Distribution: weight"
    assert labels["column"].format_map(activity_label_fields(
        {}, "eda.distribution", "weight", ordinals,
    )) == "eda.distribution: weight"


def test_model_picker_preserves_the_variant_label_with_its_own_change():
    from hypotrail.ml.tabular.journey import guide_model_variant_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    picker = catalog["data"]["python"]["pickers"]["model_variant"]
    assert picker["single"] == "The variant"
    assert picker["ordered"] == ["The first variant", "The second variant", "The third variant"]
    assert picker["detail"].format_map(guide_model_variant_fields(
        picker["ordered"][1], "an Explainable Boosting Machine (EBM)",
    )) == "The second variant · an Explainable Boosting Machine (EBM)"


def test_guide_decision_summaries_keep_legacy_words_and_bind_study_facts():
    from hypotrail.ml.tabular.journey import (
        guide_availability_fields,
        guide_cv_fields,
        guide_prediction_time_fields,
        guide_sealed_count_fields,
    )

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    summary = catalog["data"]["python"]["guide"]["decision_summary"]
    assert summary["case_prediction_time"].format_map(guide_prediction_time_fields({"value": "Before dispatch"})) == (
        'The case states: "Before dispatch".'
    )
    draft = {"known": "available_at_prediction", "later": "not_available",
             "z": "uncertain_excluded", "a": "uncertain_excluded"}
    fields = guide_availability_fields(draft)
    assert summary["availability_counts"].format_map(fields) == (
        "From the case: 1 columns available, 1 not available, 2 doubtful."
    )
    assert summary["doubtful_columns"].format_map(fields) == "Doubtful: a, z."
    assert summary["cv_with_count"].format_map(guide_cv_fields(1200, 5)) == (
        "k-fold cross-validation: the development set (1,200 rows) is divided into 5 folds; "
        "each fold is in turn the validation fold, predicted by a model fitted on the other folds, "
        "the training folds. Every development row gets one out-of-fold prediction."
    )
    assert summary["cv_without_count"].format_map(guide_cv_fields(None, 3)) == (
        "k-fold cross-validation: the development set is divided into 3 folds; each fold is in turn the "
        "validation fold, predicted by a model fitted on the training folds."
    )
    assert summary["final_count"].format_map(guide_sealed_count_fields(72)) == "It holds 72 rows."
    assert summary["model_choice"] == (
        "Model choice: keep the mean baseline or adopt the linear model, read on the mean absolute error "
        "(MAE) and its paired interval."
    )
    assert "Final figures come first, development figures next to them, labelled as such." in summary["conclusion"]


def test_lesson_report_keeps_its_own_brief_and_variant_labels():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    engine = catalog["data"]["engine"]
    assert engine["brief"]["decision"] == "The decision helped"
    assert engine["brief"]["data_provenance"] == "Where the data come from"
    assert engine["trials"]["metric"] == {"mae": "Out-of-fold MAE by fold (mean, standard error)"}
    assert "legacy" not in engine["trials"]
    assert engine["diagnostic_checks"]["nonlinearity"] == "a shape the linear model does not follow"
    assert engine["variant_names"]["fit.variant:2"] == "Second variant"


def test_trial_copy_keeps_regression_grid_meanings_and_the_original_budget_explanation():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]
    assert copy["python"]["trials"]["grid_meanings"] == {
        "linear": "ridge penalty strength on the standardised features",
        "ebm": "number of pairwise interaction terms",
        "hgb": "depth of each tree",
    }
    evidence = copy["panel"]["evidence"]
    assert evidence["legacy_budget_note"] == (
        "Every variant the study ever confirmed counts, a replaced one too: the more trials on the same rows, "
        "the more the best one is flattered by chance."
    )
    assert "budgetLegacy" not in evidence["variants"]
    assert "budgetWhy" not in evidence["variants"]


def test_trial_bibliography_preserves_legacy_locators_without_catalog_digits():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "framework/mlkit/study/trials.py",
        ("ONE_SE_SOURCE = 'Source (2009), 2nd ed., §7.10'\n"
         "OPTIMISM_SOURCE = 'Source (2009), Annals of Applied Statistics 3(2): 822-829'\n"
         "SELECTION_NOTE = 'This limitation (Bengio & Grandvalet 2004) remains.'\n").encode(),
    )
    templates = program["read_trial_bibliography"](source)
    assert templates["one_se"].format(year=2009, edition=2, chapter=7, section=10) == "Source (2009), 2nd ed., §7.10"
    assert templates["optimism"].format(year=2009, volume=3, issue=2, first_page=822, last_page=829) == (
        "Source (2009), Annals of Applied Statistics 3(2): 822-829"
    )
    assert templates["selection_note"].format(year=2004) == "This limitation (Bengio & Grandvalet 2004) remains."
    assert not any(character.isascii() and character.isdigit() for template in templates.values() for character in template)
    changed = program["Source"](source.path, source.content.replace(b"limitation", b"8 limits"))
    with pytest.raises(ValueError, match="Unmapped trial bibliography"):
        program["read_trial_bibliography"](changed)


def test_draft_copy_keeps_the_exploration_and_family_explanations():
    from hypotrail.ml.tabular.journey import draft_exploration_fields, draft_interaction_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    drafts = copy["preparation"]
    fields = draft_exploration_fields("eda.mean_by", "weight", copy["audience"])
    assert drafts["exploration_target"].format_map(fields) == (
        "The exploration continues with a target mean by group (weight). "
        "It reads the target of the development rows: one more look, counted."
    )
    assert drafts["exploration_no_target"].format_map(fields).endswith("It reads no target.")
    assert drafts["interaction_signal"].format_map(draft_interaction_fields(["weight", "origin"])) == (
        "an effect that varies with weight and origin"
    )
    assert drafts["family_summary"] == (
        "Boosting here is tree boosting, the same family as XGBoost and LightGBM. A random forest is not offered: "
        "a random forest usually does less well than a tuned boosting on tabular data, and a variant of the same "
        "kind would spend a trial for little new information."
    )


def test_guide_picker_keeps_adoption_and_reconfirmation_distinct():
    from hypotrail.ml.tabular.journey import remedy_decision_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    questions = copy["pickers"]["questions"]
    assert questions["adopt"] == "Do you adopt this decision?"
    assert questions["reconfirm"].format_map(remedy_decision_fields("conclusion", copy["audience"])) == (
        "Do you confirm the conclusion again?"
    )
    assert questions["prediction_time"] == "At what moment is the score computed and acted on?"
    assert questions["feature_availability"] == "Which columns are known at that moment, and which must be excluded?"


def test_guide_status_copy_keeps_required_decisions_and_the_completion_limits():
    from hypotrail.ml.tabular.journey import guide_hold_fields, guide_requires_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    status = copy["audience"]["guide_status"]
    assert status["done"] == (
        "Every step of the plan is done. Before relying on the conclusion, read the limits the report lists."
    )
    assert status["requires_decisions"].format_map(guide_requires_fields(
        {"requires": ["model_choice", "conclusion"]}, copy["audience"],
    )) == "This step waits for earlier steps: the model choice and the conclusion."
    assert status["resolve_hold"].format_map(guide_hold_fields(
        {"decision": "model_choice", "user_words": "  Check the diagnostics first.  "}, copy["audience"],
    )).startswith('You put the model choice on hold, in your words: "Check the diagnostics first."')


def test_guide_recommendation_reasons_bind_the_proposed_options():
    from hypotrail.ml.tabular.journey import (
        recommendation_error_unit_fields,
        recommendation_fold_fields,
        recommendation_minimum_fields,
    )

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    reasons = catalog["data"]["python"]["guide"]["recommendation_reasons"]
    assert reasons["split_folds"].format_map(recommendation_fold_fields({"folds": 5})) == " Here 5 folds."
    assert reasons["criterion_minimum"].format_map(recommendation_minimum_fields({"min_share": "0.20"})) == (
        "The middle option, 20% less error than the reference (predict the mean): a moderate bar chosen by convention, "
        "not from the costs of this case. Keep it, or name the minimum your team needs."
    )
    assert "it reads in mpg." in reasons["error_metric"].format_map(recommendation_error_unit_fields("mpg"))
    assert "it reads in the unit of the target." in reasons["error_metric"].format_map(
        recommendation_error_unit_fields(None),
    )


def test_panel_keeps_the_regression_path_questions_for_the_guide():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    questions = catalog["data"]["panel"]["page"]["askQuestions"]
    assert questions["discover_data"] == "What should I look at first in these data?"
    assert questions["model_choice"] == "How do I choose between these configurations?"
    assert questions["review"]["template"].format(name="the criterion") == "What does the criterion change in my study?"
    assert questions["done"] == "Help me summarise the conclusion in three sentences"
    assert questions["fallback"]["template"].format(title="MAE") == 'What does "MAE" mean for my study?'
    assert "policy" not in questions


def test_panel_keeps_waiting_and_end_summary_wording():
    from hypotrail.ml.tabular.journey import page_journey_variant

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    page = catalog["data"]["panel"]["page"]
    assert page["waiting"]["template"].format(title="Model choice") == "Waiting · Model choice"
    assert page["deliverablesBodyUnknown"] == "They no longer match the study."
    assert page["conclusion"]["template"].format(basis="in your words") == "Conclusion · in your words"
    variants = page["journey"]["variants"]
    assert variants[page_journey_variant(None, None)].format(steps=14, own=10) == (
        "Your path: 14 steps, 10 decisions in your words."
    )
    assert variants[page_journey_variant(2, 1)].format(steps=14, own=10, looks=2) == (
        "Your path: 14 steps, 10 decisions in your words, 2 looks at the target, the final test opened once."
    )


def test_panel_catalog_preserves_mixed_legacy_phrases_for_reference_comparison():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    panel = catalog["data"]["panel"]
    page = panel["page"]
    assert "look" not in page["sample"]
    assert "howIntro" not in page
    assert page["legacy_reference"]["sample.look"]["template"].format(n=8, target="mpg") == (
        "these 8 values of mpg are seen now, and the study's ledger records it. The draw is fixed: the panel, "
        "the report and the notebook show the same rows; drawing others would be one more look."
    )
    assert panel["eda"]["legacy_reference"]["cv.hint"].endswith(
        "For free exploration, use your workbench notebook, marked as an experiment."
    )
    assert panel["lesson"]["legacy_reference"]["read.curve"]["steps"][1] == "A vertical line marks a share chosen for the study."


def test_evidence_features_keeps_the_original_excluded_list_wording():
    from hypotrail.ml.tabular.journey import evidence_feature_count_fields, evidence_feature_count_variant

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    features = catalog["data"]["panel"]["evidence"]["features"]["variants"]
    assert features[evidence_feature_count_variant(["year", "weight"])].format_map(
        evidence_feature_count_fields("5", ["year", "weight"]),
    ) == "5 · year, weight excluded"
    assert features[evidence_feature_count_variant([])].format_map(evidence_feature_count_fields("7", [])) == "7"


def test_evidence_lineage_copy_keeps_the_original_branches_and_detail_order():
    from hypotrail.ml.tabular.journey import evidence_currency_variant, evidence_exposure_text

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["panel"]["evidence"]
    assert copy["idLine"]["variants"][evidence_currency_variant(False)].format(rid8="abcdabcd") == "abcdabcd… · stale"
    assert copy["sourceStatus"]["variants"][evidence_currency_variant(True)].format(label="Workload") == "Workload · sha ok"
    assert copy["impact"]["variants"]["with_kept"].format(
        title="criterion", change="minimum", stale="comparison", kept="linear model",
    ) == "Changing criterion (minimum) would make comparison stale; linear model would stay current."
    assert evidence_exposure_text("Assessed", "development", "", copy["exposure"]["separator"]) == (
        "Assessed · development"
    )


def test_page_progress_and_clipboard_keep_their_original_copy():
    from hypotrail.ml.tabular.journey import page_progress_variant, page_since_count_variant

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    page = catalog["data"]["panel"]["page"]
    progress = page["progress"]
    fields = {"i": 4, "n": 14, "moment": "Explore"}
    variant = page_progress_variant(fields["moment"])
    assert [part.format_map(fields) for part in progress["step"]["variants"][variant]] == ["Step 4/14", " · Explore"]
    assert progress["stepSr"]["variants"][variant].format_map(fields) == "Step 4 of 14, phase Explore."
    assert progress["stepSr"]["variants"][page_progress_variant("")].format_map(fields) == "Step 4 of 14."
    assert page["sinceCount"]["variants"][page_since_count_variant(1)].format(shown="1") == "1 change"
    assert page["sinceCount"]["variants"][page_since_count_variant(2)].format(shown="2") == "2 changes"
    assert page["copy"]["template"].format(q="Which model?") == 'Copy "Which model?"'
    assert page["copyTitle"]["template"].format(q="Which model?") == (
        'Copies the question "Which model?" for the chat; it records nothing.'
    )


def test_page_ledger_and_automation_keep_the_original_scope():
    from hypotrail.ml.tabular.journey import page_since_count_variant

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    page = catalog["data"]["panel"]["page"]
    assert page["ledger"]["finalTest"]["template"].format(o=0, m=1) == "final test 0/1 opening"
    assert page["ledger"]["looks"]["variants"][page_since_count_variant(1)].format(shown=1) == "1 look at the target"
    assert page["ledger"]["looks"]["variants"][page_since_count_variant(2)].format(shown=2) == "2 looks at the target"
    assert page["ledger"]["region"] == "Exposure ledger"
    assert page["automation"]["active"] == "automatic until the final test"
    assert page["automation"]["hover"] == {"until_final_test": (
        "Chosen when the study was created; it stops before the final test. "
        "Each decision it recorded waits for your review in the chat."
    )}
    assert "demo" not in page["automation"]


def test_page_tail_keeps_path_provenance_and_report_only_controls():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    page = catalog["data"]["panel"]["page"]
    assert page["delegatedScope"]["template"].format(scope="this decision") == " (this decision)"
    assert page["sourceResults"]["variants"]["one"] == "one result"
    assert page["sourceResults"]["variants"]["several"].format(shown="1,234") == "1,234 results"
    assert page["staleBadge"] == "Stale"
    stale = page["staleResult"]["variants"]
    assert stale["without_reason"].format(slot="evaluate.regression") == "evaluate.regression: stale. Not cited."
    assert stale["with_reason"].format(slot="evaluate.regression", reason="data changed") == (
        "evaluate.regression: stale, data changed. Not cited."
    )
    assert page["devColumn"] == "Development (used to choose)"
    assert page["finalColumn"] == "Final test (read once)"
    assert page["frame"]["final"] == "Final test · measured once"
    assert page["notionsIntro"] == (
        "The notions met so far, with their definition and your study's example. At the end, it is a sheet to keep."
    )
    assert page["notionsNone"] == "No notion met yet."
    assert page["notionsReading"] == "Reading the notions..."
    assert page["deliverablesOne"] == {"report": "Report out of date"}
    assert page["deliverablesFailedOne"] == {"report": "Report generation failed"}
    assert page["notGeneratedYet"] == "Not generated yet: the study produces them later in the journey."
    assert page["regenerate"] == "Regenerate"
    assert page["askInChat"] == "Ask for it in the chat."
    assert {"deliverablesBody", "deliverablesItem", "deliverablesFailed", "notRendered"}.isdisjoint(page)


def test_companion_figure_label_uses_the_legacy_activity_and_column():
    from hypotrail.ml.tabular.journey import companion_figure_label

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    companion = catalog["data"]["python"]["companion"]
    assert companion_figure_label("eda.distribution:weight", companion) == "Distribution · weight"
    assert companion_figure_label("fit.variant:3", companion) == companion["figure_labels"]["variants"]
    assert companion_figure_label("final_test.evaluation", companion) == companion["figure_labels"]["final_test"]
    assert companion_figure_label("diag.final_test", companion) == companion["figure_labels"]["diagnostics"]


def test_guide_remedy_copy_preserves_a_required_activity_and_replaced_proposal():
    from hypotrail.ml.tabular.journey import remedy_action_fields, remedy_activity_fields, remedy_decision_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    remedy = copy["remedy"]
    audience = copy["audience"]
    activity = remedy["performs_activity"].format_map(remedy_activity_fields("fit.linear", audience))
    assert activity == "the engine first " "runs the linear model"
    fields = remedy_action_fields(remedy["before_final_test"], activity, remedy["no_result"])
    assert remedy["perform_prerequisite"].format_map(fields) == (
        "Before the final test can be opened, the engine first " "runs the linear model: "
        "there is no result yet. It asks nothing of you."
    )
    assert remedy["proposal_replaced"].format_map(remedy_decision_fields("model_choice", audience)) == (
        "The proposal on the model choice was made before something it rests on changed, so it can no longer "
        "be adopted as it is. It is proposed to you again, then you say whether you adopt it."
    )


def test_lesson_report_preserves_both_citation_titles_and_the_document_title():
    from hypotrail.ml.tabular.journey import report_citation_fields, report_document_title_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    titles = catalog["data"]["engine"]["titles"]
    fields = report_citation_fields("123456789abcdef0", "scores.mae")
    assert titles["citation_short"].format_map(fields) == "result 123456789abc"
    assert titles["citation_full"].format_map(fields) == "result 123456789abcdef0 · scores.mae"
    assert titles["document"].format_map(report_document_title_fields(
        {"title": "The Study"}, "example-workload",
    )) == "The Study · example-workload"


def test_lesson_report_trial_sentences_keep_punctuation_and_recorded_fields():
    from hypotrail.ml.tabular import journey

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    engine = catalog["data"]["engine"]
    sentences = engine["trial_sentences"]
    labels = engine["trials"]
    checks = engine["diagnostic_checks"]
    assert sentences["budget"].format_map(journey.report_trial_budget_fields(
        labels["budget"], labels["budget_text"], {"used": 2, "max": 3},
    )) == "Variant budget: 2 variants confirmed out of 3."
    assert sentences["feature_flag"].format_map(journey.report_trial_feature_flag_fields(
        checks["nonlinearity"], {"feature": "weight"}, "0.0123",
    )) == "a shape the linear model does not follow: weight (p 0.0123)"
    assert sentences["calibration_flag"].format_map(journey.report_trial_calibration_flag_fields(
        checks["calibration_slope"], "0.72",
    )) == "scores too extreme or too flat (calibration slope): 0.72"


def test_lesson_report_selection_and_exclusion_preserve_text_and_citations():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    engine = catalog["data"]["engine"]
    words = engine["trial_sentences"]
    labels = engine["trials"]
    assert words["selection_pick"] == (
        "{rule_label}: {pick_label} {picked_configuration}, {best_label} {best_configuration}. "
        "{rule_text} {one_se_source}"
    )
    assert words["selection_optimism"] == "{optimism_label}: {estimate}. {optimism_text} {optimism_source}"
    assert words["family_exclusion"] == " ({excluded_label}: {excluded_reason})"

    from hypotrail.ml.tabular import journey

    citations = [
        {"text": "Example citation ("},
        {"text": "23", "value": 23, "path": "bibliography.first_page", "record_id": "method", "format": "int"},
        {"text": ")"},
    ]
    pick = journey.report_trial_pick_fields(
        labels["one_se"], labels["pick"], "the candidate", labels["best"], "Explainable Boosting Machine",
        "The rule keeps the simplest configuration.", citations,
    )
    assert pick["one_se_source"] is citations
    assert words["selection_pick"].format_map({**pick, "one_se_source": "[source]"}) == (
        "One-standard-error rule: pick the candidate, best mean Explainable Boosting Machine. "
        "The rule keeps the simplest configuration. [source]"
    )
    estimate = {
        "text": "0.14", "value": 0.14, "record_id": "comparison",
        "path": "model_selection.optimism.estimate", "format": "f2",
    }
    optimism = journey.report_trial_optimism_fields(labels["optimism"], estimate, "Average gap.", citations)
    assert optimism["estimate"] is estimate
    assert optimism["optimism_source"] is citations
    assert words["selection_optimism"].format_map({
        **optimism, "estimate": "[estimate]", "optimism_source": "[source]",
    }) == "Approximate selection optimism: [estimate]. Average gap. [source]"
    exclusion = journey.report_trial_exclusion_fields(labels["excluded"], {
        "excluded_reason": "the case requires an interpretable model",
    })
    assert words["family_exclusion"].format_map(exclusion) == " (Excluded: the case requires an interpretable model)"


def test_lesson_report_table_and_annex_copy_keep_the_source_boundaries():
    from hypotrail.ml.tabular.journey import report_model_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    copy = catalog["data"]["engine"]["html"]
    assert copy["availability_column"] == "Variable"
    assert copy["model_metrics_column"] == "Model"
    assert copy["comparison_columns"] == ["Metric", "Difference", "Interval"]
    assert copy["facts"]["source_prefix"] == "Source: "
    assert copy["facts"]["structure"] == "Structure"
    assert copy["history"]["title"] == "Historical record"
    assert copy["history"]["drift"]["label"] == "Final-test drift:"
    assert copy["history"]["drift"]["body"].startswith(" decisions or results changed")
    assert [column.format_map(report_model_fields("Linear")) for column in copy["residual_model_columns"]] == [
        "Linear: mean residual", "Linear: MAE",
    ]


def test_lesson_report_retains_grouped_residual_table_labels():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    residuals = catalog["data"]["engine"]["html"]["grouped_residuals"]
    assert residuals == {
        "columns": ["Value", "Rows", "Too few rows to read alone"],
        "small_count": "yes",
    }


def test_report_annex_keeps_labels_before_the_recorded_fields():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    annex = catalog["data"]["engine"]["html"]["annex"]
    assert annex == {
        "partition_prefix": "Partition ",
        "partition_missing": "not recorded",
        "fingerprint_prefix": "; code fingerprint ",
        "purposes_prefix": "Purposes recorded: ",
        "purposes_missing": "none",
        "selection_prefix": "Validation rows used for selection: ",
        "selection_used": "yes",
        "selection_unused": "no",
    }


def test_lesson_report_keeps_inline_result_and_structure_labels():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/lesson.json").read_bytes())
    report = catalog["data"]["engine"]["html"]
    assert report["result_question"] == "Question."
    assert report["facts"]["missing"] == "not available"


def test_variant_explanation_keeps_the_recorded_family_and_diagnostic_fields():
    from hypotrail.ml.tabular.journey import variant_contingency_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["trials"]["contingency"]
    assert copy["declared_after_evidence"] == (
        "This challenger was declared after model evidence and is recorded as diagnostic-informed/data-contingent."
    )
    fields = variant_contingency_fields(
        ["ebm", "hgb"], [{"check": "nonlinearity", "feature": "weight"}, {"check": "interaction"}],
    )
    assert copy["diagnostic_explanation"].format_map(fields) == (
        "The family (ebm, hgb) is proposed after the diagnostics of the linear fit flagged: "
        "nonlinearity (weight), interaction (all rows). Its comparison is data-contingent: "
        "a trial chosen after seeing these rows."
    )


def test_criterion_option_and_summary_keep_the_pinned_regression_format():
    from hypotrail.ml.tabular.journey import criterion_bar_fields, criterion_option_fields, criterion_value_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["criterion"]
    assert copy["candidate"].format_map(criterion_option_fields(0.1, "mpg")) == (
        "10% less error: if the mean baseline errs by E mpg on average, "
        "the model must err by at most 0.90 E mpg."
    )
    assert copy["relative_minimum"].format_map(criterion_value_fields("out-of-fold error", {"min_share": 0.2})) == (
        "out-of-fold error at least 20% below the reference (predict the mean)"
    )
    assert copy["business_bar"].format_map(criterion_bar_fields(3.75)) == ", and at most 3.8 (business bar)"



def test_criterion_proposal_templates_reproduce_the_approved_english_pauses():
    root = SCRIPT.parents[2]
    port = runpy.run_path(str(SCRIPT))["read_criterion_proposal_copy"]()
    catalog = json.loads((root / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())["data"]["python"]["criterion"]
    assert {key: catalog[key] for key in port} == port
    references = root / "tests/fixtures/parity/reference-en"
    for key, minimum, suffix in (("default", 10, ""), ("alternate", 20, ".20-percent")):
        capture = json.loads((references / f"06-success_criterion-pause{suffix}.json").read_bytes())
        expected = capture["summary"]["next_action"]["pause"]["proposal_text"]
        business = port[f"{key}_proposal_business"].format(business_bar="4.5", unit="mpg")
        assert port[f"{key}_proposal"].format(
            metric="mean absolute error", minimum_percent=minimum, business=business,
        ) == expected
        assert port[f"{key}_proposal"].format(
            metric="mean absolute error", minimum_percent=minimum, business="",
        ) == expected.removesuffix(business + ".") + "."


@pytest.mark.parametrize(("words", "basis"), (
    ("I adopt this.", "endorsed"),
    ("I adopt this; contingent.", "restated"),
    ("I adopt this; target looks before.", "restated"),
    ("I adopt this; seven.", "restated"),
    ("I adopt this; eight.", "endorsed"),
))
def test_recorded_preparation_matches_the_normalized_old_proposal(tmp_path, monkeypatch, words, basis):
    from hypotrail.core import write_journal
    from hypotrail.ml.tabular import journey

    def look(position):
        identifier = f"exploration-{position:064x}"
        return {
            "command": "explore", "outcome": "completed", "written": [
                {"kind": "exploration", "id": identifier}, {"kind": "target_look", "id": identifier},
            ],
        }

    reference = SCRIPT.parents[2] / "tests/fixtures/parity/reference-en/08-preprocessing-pause.change.json"
    restatement = json.loads(reference.read_bytes())["pause"]["proposal_text"]
    monkeypatch.setattr(write_journal, "entries", lambda study: [look(i) for i in range(1, 9)])
    record = {
        "question_id": "journey:preprocessing", "option_id": "default", "write_sequence": 8,
        "question": restatement + "\n\nAdopt this preparation?",
        "words": {"texts": [words], "channel": "chat_relayed"},
    }
    assert f" · {basis} · " in journey.recorded_proposal(tmp_path, "Preparation", record)


def test_preparation_cap_copy_binds_the_quantiles_from_the_effective_rule():
    from hypotrail.ml.tabular.journey import draft_range_cap_fields, draft_tail_cap_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["preparation"]
    fields = draft_tail_cap_fields("weight", 3200, 2600, 0.99, 0.005, 0.995)
    assert copy["extreme_tail"].format_map(fields) == (
        "weight goes up to 3200 while 99 % of the rows are at or below 2600: "
        "a few extreme values are capped at the training quantiles 0.005 and 0.995."
    )
    assert copy["outside_range"].format_map(draft_range_cap_fields("weight", 0.01, 0.99)) == (
        "weight has values outside the range the case declares: capped at the training quantiles 0.01 and 0.99."
    )
    assert "0.005" not in copy["outside_range"]


def test_preparation_verdicts_bind_effective_thresholds_and_preserve_formatting():
    from hypotrail.ml.tabular.journey import draft_missing_rule_fields, draft_skew_rule_fields, draft_tail_rule_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["preparation"]
    assert copy["missing_check"].format_map(draft_missing_rule_fields(12, 100, 0.12, 0.05)) == (
        "12 missing of 100 (12%) ≥ 5%"
    )
    assert copy["skew_check"].format_map(draft_skew_rule_fields(0.8, 1.0)) == "skewness 0.8 < 1"
    assert copy["tail_check"].format_map(draft_tail_rule_fields(800, 600, 3, 0.99)) == "max 800 > 3 × q99 (600)"
    assert copy["missing_check"].format_map(draft_missing_rule_fields(12, 100, 0.12, 0.2)) == (
        "12 missing of 100 (12%) < 20%"
    )


def test_preparation_verdict_line_keeps_check_and_parameter_order():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["preparation"]
    assert copy["quality_verdict"]["line"] == "{column}: {checks}: {outcome}."

    from hypotrail.ml.tabular.journey import (
        draft_missing_rule_fields,
        draft_quality_verdict_line,
        draft_skew_rule_fields,
    )

    checks = [
        {"words": copy["missing_check"].format_map(draft_missing_rule_fields(12, 100, 0.12, 0.05))},
        {"words": copy["skew_check"].format_map(draft_skew_rule_fields(1.5, 1.0))},
    ]
    assert draft_quality_verdict_line("weight", checks, ["missing", "log_transform", "missing"], copy) == (
        "weight: 12 missing of 100 (12%) ≥ 5%, skewness 1.5 ≥ 1: "
        "drafted: a missing-value indicator column, a signed log."
    )
    assert draft_quality_verdict_line("weight", checks, [], copy) == (
        "weight: 12 missing of 100 (12%) ≥ 5%, skewness 1.5 ≥ 1: no change."
    )
    assert draft_quality_verdict_line("origin", checks[:1], ["caps", "rare_category_min_rows"], copy) == (
        "origin: 12 missing of 100 (12%) ≥ 5%: drafted: caps at the training quantiles, its rare categories grouped."
    )


def test_preparation_reasons_preserve_the_observed_counts_and_defaults():
    from hypotrail.ml.tabular.journey import draft_group_fields, draft_imputation_fields, draft_rare_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["preparation"]
    assert copy["rare_categories"].format_map(draft_group_fields("origin", {"n_distinct": 7}, 3)) == (
        "origin has 7 distinct values, and its categories with fewer than 3 rows hold a noticeable share "
        "of the rows: they are grouped, in this column only."
    )
    assert copy["missing_indicator"].format_map(draft_imputation_fields("horsepower", 6, 318)) == (
        "horsepower is missing in 6 of the 318 rows: an indicator tells the model which values were filled in."
    )
    assert copy["rare_check_none"].format_map(draft_rare_fields(0, 3)) == "no category under 3 rows"
    assert copy["rare_check_some"].format_map(draft_rare_fields(2, 3)) == "2 categories under 3 rows"
    assert copy["without_transformation"] == "Without transformation"


def test_preparation_summary_keeps_rule_order_and_pipeline_values():
    from hypotrail.ml.tabular.journey import draft_pipeline_code_fields, draft_summary_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["preparation"]
    draft = {"reasons": [
        {"rule": "signed_log", "column": "weight"},
        {"rule": "missing_indicator", "column": "horsepower"},
        {"rule": "missing_indicator", "column": "acceleration"},
        {"rule": "missing_indicator", "column": "horsepower"},
    ]}
    assert copy["prepared_recommendation"].format_map(draft_summary_fields(draft, copy["summary"])) == (
        "Drafted from the data quality check, which does not read the target: "
        "a missing-value indicator for horsepower and acceleration; a signed log of weight. "
        "The default (nothing added) stays the comparison option."
    )
    assert copy["pipeline"].format_map(draft_pipeline_code_fields({"inactive": 0, "active": 1})) == (
        "In every case, the model replaces a missing value by the median or the most frequent category, "
        "puts the numbers on the same scale and codes each category as a 0/1 column."
    )


def test_preparation_and_variant_advice_use_recorded_look_counts_and_diagnostic_phrases():
    from hypotrail.ml.tabular.journey import draft_look_fields, draft_signal_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["preparation"]
    assert copy["target_looks"].format_map(draft_look_fields(2, "the target summary")) == (
        "This preparation is proposed after 2 look(s) at the target (the target summary)."
    )
    assert copy["ebm_question"].format_map(draft_signal_fields("the shape of weight")) == (
        "Does a readable non-linear model predict with a smaller error by following what the linear model misses: "
        "the shape of weight?"
    )
    assert copy["look_explanation"].startswith("A look at the target is an analysis")


def test_lesson_interval_findings_keep_all_legacy_suffixes_and_the_cited_value_segment():
    program = runpy.run_path(str(SCRIPT))
    path = "clients/vscode-companion/media/copy/lesson.js"
    blob = (
        b"HT.copy.lesson = {concl: {zero: (label, v, side) => [label, ': ', v, "
        b"({above: ', entirely above zero.', below: ', entirely below zero.', "
        b"across: ', across zero: these rows cannot tell the two apart.', none: '.'})[side] || '.']}};\n"
    )

    port = program["read_panel_copy"](program["Source"](path, blob))
    prefix = [{"parameter": "label"}, ": ", {"parameter": "v"}]
    assert port["concl"]["zero"] == {
        "parameters": ["label", "v", "side"],
        "selector": "side",
        "variants": {
            "above": [*prefix, ", entirely above zero."],
            "below": [*prefix, ", entirely below zero."],
            "across": [*prefix, ", across zero: these rows cannot tell the two apart."],
            "none": [*prefix, "."],
        },
        "fallback": [*prefix, "."],
    }

    changed = blob.replace(b")[side]", b")[label]")
    with pytest.raises(ValueError, match="Unmapped lesson interval conclusion"):
        program["read_panel_copy"](program["Source"](path, changed))


@pytest.mark.parametrize(("low", "high", "expected"), [
    (1, 2, "above"),
    (-2, -1, "below"),
    (-1, 1, "across"),
    (-1, 0, "across"),
    (-0.0, 1, "across"),
    (None, 1, "none"),
    (1, float("inf"), "none"),
    (float("nan"), -1, "none"),
    (True, 2, "none"),
])
def test_lesson_interval_branch_uses_both_finite_recorded_bounds(low, high, expected):
    from hypotrail.ml.tabular.journey import lesson_interval_conclusion_variant

    assert lesson_interval_conclusion_variant(low, high) == expected


def test_handoff_keeps_the_original_summary_and_binds_recorded_words_and_evidence():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["handoff"]

    from hypotrail.ml.tabular.journey import (
        handoff_cited_fields,
        handoff_confirmation_fields,
        handoff_decision_fields,
        handoff_title_fields,
    )

    assert copy["title"].format_map(handoff_title_fields({"id": "Example"})) == "# Handoff pack: Example"
    assert copy["title"].format_map(handoff_title_fields({})) == "# Handoff pack: study"
    assert copy["decisions_heading"] == "## Decisions"
    assert copy["cited_results_heading"] == "## Cited results"
    assert copy["limits_heading"] == "## Not yet defensible"
    assert copy["decision_title"].format_map(handoff_decision_fields("model_choice", "Model choice", "confirmed")) == (
        "### Model choice (`model_choice`)"
    )
    assert copy["decision_status"].format_map(handoff_decision_fields("model_choice", "Model choice", "reconfirm_required")) == (
        "- Status: reconfirm required"
    )
    confirmation = {"user_words": '  Keep the "reference".  ', "channel": "chat_choice"}
    fields = handoff_confirmation_fields(confirmation, copy["basis_words"]["endorsed"])
    assert copy["decision_words"].format_map(fields) == '- The junior\'s words: "  Keep the "reference".  "'
    assert copy["decision_basis"].format_map(fields) == "- Basis: the junior's own decision (an explicit endorsement)"
    assert copy["decision_channel"].format_map(fields) == "- Channel: chat_choice"
    assert copy["not_authenticated"] == "Recorded words, not an authenticated signature."
    assert copy["cited_result"].format_map(handoff_cited_fields(
        "evaluate.regression", "error on development rows", "abcdef1234",
    )) == "- `evaluate.regression`: error on development rows (result abcdef12)"
    assert copy["closing"].endswith("recorded words rather than signatures, and the limits listed above still apply.")


def test_handoff_values_preserve_legacy_labels_and_optional_attribution():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["handoff"]
    assert copy["decision_labels"]["model_variant"] == "variant"
    assert "policy" not in copy["decision_labels"]

    from hypotrail.ml.tabular.journey import (
        handoff_confirmation_details,
        handoff_decision_label,
        handoff_value_lines,
    )

    assert handoff_decision_label("error_metric", copy["decision_labels"]) == "Error measure"
    assert handoff_decision_label("OTHER_ID", copy["decision_labels"]) == "Other_id"
    assert handoff_value_lines("feature_availability", {
        "width": "not_available", "depth": "available_at_prediction", "height": "available_at_prediction",
    }, copy) == ["- Available at prediction: depth, height", "- Not available: width"]
    assert handoff_value_lines("model_choice", "fit.variant:2", copy) == ["- Value: the second variant (`fit.variant:2`)"]
    assert handoff_value_lines("model_choice", "unknown", copy) == ["- Value: unknown (`unknown`)"]
    assert handoff_value_lines("conclusion", {"verdict": "keep_baseline", "text": "  Keep it.  "}, copy) == [
        "- Verdict: keep baseline", '- Text: "  Keep it.  "',
    ]
    assert handoff_value_lines("conclusion", {"verdict": "inconclusive"}, copy) == ["- Verdict: inconclusive"]
    assert handoff_value_lines("split", {"z": "é", "a": 2}, copy) == ['- Value: `{"a": 2, "z": "é"}`']
    assert handoff_value_lines("prediction_time", "At inspection", copy) == ["- Value: At inspection"]
    assert handoff_value_lines("prediction_time", None, copy) == []
    confirmation = {"delegation_scope": "this_decision", "agent_concern": '  It says "later".  ', "channel": "chat"}
    assert handoff_confirmation_details(confirmation, "delegated", copy) == [
        "- Basis: delegated (scope: this decision)",
        '- Point raised by the agent, kept by the junior: "  It says "later".  "',
    ]
    assert handoff_confirmation_details({"channel": "chat"}, "explicit", copy) == ["- Basis: explicit"]


def test_data_drawer_panel_preserves_preview_labels_and_named_segments():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/page.js",
        b"HT.copy.page = {"
        b" dataCard: ' The data card ', frame: {structural: 'Structural reading',"
        b" sample: ', plus a preview of eight rows, target included (counted as a look) - no model'},"
        b" facts: {rows: n => ['Unreviewed', n], columns: (n, target) => [n, ` columns; to predict: ${target}`]},"
        b" sample: {caption: (n, total, unit) => `Preview - ${n} ${unit || 'rows'} drawn among ${total}`,"
        b" region: ' Regional description ', target: target => `${target} to predict`,"
        b" firstRows: n => `Unseeded fallback ${n}`, look: 'Mixed notebook promise',"
        b" lookLabel: 'A look at the target, counted:', rowKey: 'row'},"
        b" specialFold: (n, value) => `The ${n} rows with \"${value}\"`,"
        b" whySample: [' First sentence ', 'Second sentence'],"
        b" chartsInPath: 'The charts are filed under their steps in the path:',"
        b" howIntro: ['Mixed stages and notebook promises']"
        b"};\n",
    )
    assert program["read_panel_copy"](source) == {
        "dataCard": " The data card ",
        "frame": {
            "structural": "Structural reading",
            "sample": {
                "parameters": ["sample_rows_in_words"],
                "template": ", plus a preview of {sample_rows_in_words} rows, target included (counted as a look) - no model",
            },
        },
        "facts": {
            "columns": {"parameters": ["n", "target"], "segments": [{"parameter": "n"}, " columns; to predict: {target}"]},
        },
        "sample": {
            "caption": {"parameters": ["n", "total", "unit"], "template": "Preview - {n} {unit} drawn among {total}"},
            "region": " Regional description ",
            "target": {"parameters": ["target"], "template": "{target} to predict"},
            "lookLabel": "A look at the target, counted:",
            "rowKey": "row",
        },
        "specialFold": {"parameters": ["n", "value"], "template": 'The {n} rows with "{value}"'},
        "whySample": [" First sentence ", "Second sentence"],
        "chartsInPath": "The charts are filed under their steps in the path:",
    }
    changed = program["Source"](source.path, source.content.replace(b"|| 'rows'", b"|| 'items'"))
    with pytest.raises(ValueError, match="Unmapped Data drawer sample caption"):
        program["read_panel_copy"](changed)


def test_path_headlines_bind_only_available_regression_figures():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["headlines"]

    from hypotrail.ml.tabular.journey import (
        path_citable_headline,
        path_headline_line_fields,
        path_model_headline_fields,
        path_quality_headline_fields,
        path_quoted_decision_fields,
        path_target_headline_fields,
    )

    assert "precision" not in copy and "target_rate" not in copy
    quality = {"n_rows": 1234, "duplicates": {"n_rows": 0}}
    item = {"current": True, "integrity": "ok", "values": quality, "result_id": "quality-record"}
    assert path_citable_headline(item) == (quality, "quality-record")
    assert path_citable_headline({**item, "current": False}) is None
    assert path_citable_headline({**item, "integrity": "failed"}) is None
    assert copy["quality"].format_map(path_quality_headline_fields(quality)) == "1,234 development rows checked, 0 duplicated"
    assert path_quality_headline_fields({"n_rows": 1234}) is None
    assert path_quality_headline_fields({"n_rows": 1234, "duplicates": {"n_rows": True}}) is None
    assert copy["target_mean"].format_map(path_target_headline_fields({"mean": 0.0, "unit": "mpg"})) == (
        "mean target 0 mpg on the explored rows"
    )
    assert path_target_headline_fields({"mean": float("nan")}) is None
    models = {"models": {"fit.linear": {"mae": 1.2}, "fit.baseline": {"mae": 3}}, "unit": "mpg"}
    comparison = copy["against"].format_map(path_model_headline_fields(models, "fit.linear", copy["error"]))
    assert comparison == "mean absolute error 1.20 mpg against 3 mpg for the baseline"
    assert path_model_headline_fields(models, "fit.baseline", copy["error"]) is None
    assert path_model_headline_fields(models, "unknown", copy["error"]) is None
    assert copy["line"].format_map(path_headline_line_fields("the linear model", comparison, copy["join"])) == (
        "The linear model; mean absolute error 1.20 mpg against 3 mpg for the baseline."
    )
    assert copy["line"].format_map(path_headline_line_fields("the linear model", None, copy["join"])) == (
        "The linear model."
    )
    assert path_headline_line_fields(None, None, copy["join"]) is None
    assert copy["quoted_decision"].format_map(path_quoted_decision_fields('Before "dispatch"')) == '“Before "dispatch"”'
    assert copy["model_changed_after_validation"].endswith("It is recorded, not refused.")


def test_guide_options_note_preserves_recommendation_reason_and_neutral_choices():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    notes = catalog["data"]["python"]["guide"]["options_notes"]

    from hypotrail.ml.tabular.journey import guide_recommended_option_note

    assert notes["choice"] == "From the simplest to the most flexible; the order is not a recommendation."
    assert notes["none"] == "No recommendation."
    assert guide_recommended_option_note(notes["recommended"], "the linear model", "  It is the declared default.  ") == (
        "Recommended: the linear model. It is the declared default."
    )
    assert guide_recommended_option_note(notes["recommended"], "the linear model", None) == "Recommended: the linear model."


def test_full_card_keeps_observation_and_dictionary_lines_and_sample_branches():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    card = catalog["data"]["python"]["data_card_text"]
    assert card["observation"] == "{label}: {observation}"

    from hypotrail.ml.tabular.journey import (
        card_availability_fields,
        card_development_fields,
        card_dictionary_group_fields,
        card_observation_fields,
        card_sample_caption_fields,
        card_sample_caption_variant,
        card_sample_header,
        card_sample_row,
        card_special_fields,
        card_statistics_fields,
        data_drawer_partition_fields,
    )

    labels = card["labels"]
    assert card["observation"].format_map(card_observation_fields({}, labels)) == "One row: not stated by the case"
    unit = {"value": "row", "texts": {"en": "One observation"}}
    assert card["observation"].format_map(card_observation_fields(unit, labels)) == "One row: One observation"
    assert labels["development"].format_map(card_development_fields({"rows": 5, "columns": 2})) == (
        "Development rows: 5, columns: 2"
    )
    assert card["dictionary_group"].format_map(card_dictionary_group_fields({"group": " Measurements "})) == (
        "##  Measurements "
    )
    availability = {"value": "not_available", "status": "documented_fact", "source": "After dispatch"}
    assert card["availability"].format_map(card_availability_fields(availability, labels)) == (
        "    availability (case): not_available [documented_fact] - After dispatch"
    )
    special = {"value": "?", "meaning": "not measured", "n_rows": 1}
    assert card["special"].format_map(card_special_fields(special, labels)) == "    special value '?': not measured (1 rows)"
    assert card["statistics"].format_map(card_statistics_fields({"n_missing": 1, "n_distinct": 2, "examples": ["?", 3]})) == (
        "    missing 1, distinct 2, examples '?', 3"
    )
    assert card["sealed_partition"].format_map(data_drawer_partition_fields({"rows": 7})) == (
        "7 rows are set aside as the final test and stay sealed: nothing here reads them."
    )
    rows = {"n_rows": 1, "seed": "example", "target_shown": False}
    assert labels[card_sample_caption_variant(rows)].format_map(card_sample_caption_fields(rows)) == (
        "1 development rows drawn at random, seed example; their target is shown once a write records the look:"
    )
    assert card_sample_caption_variant({**rows, "exposure": {"withheld": "split_confirmed"}}) == "withheld"
    assert card_sample_caption_variant({**rows, "target_shown": True, "exposure": {"withheld": True}}) == "first"
    assert card_sample_header(["height", "width"], labels["row"], card["row_separator"]) == "row | height | width"
    synthetic_row = {"row_key": "demo", "values": {"width": 3, "height": "?"}}
    assert card_sample_row(synthetic_row, ["height", "width"], card["row_separator"]) == "demo | ? | 3"


def test_seeded_panel_sample_uses_the_original_optional_unit_default():
    from hypotrail.ml.tabular.journey import panel_sample_caption_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    caption = catalog["data"]["panel"]["page"]["sample"]["caption"]["template"]
    assert caption.format_map(panel_sample_caption_fields("8", "318", None)) == (
        "Preview · 8 rows drawn at random among the 318 development rows"
    )
    assert caption.format_map(panel_sample_caption_fields("8", "318", "observations")) == (
        "Preview · 8 observations drawn at random among the 318 development rows"
    )


def test_panel_keeps_method_diagrams_and_what_if_drawer_copy():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/figures.js",
        b"""HT.copy.figures = {
            diagrams: {
                partition: {title: ' Split ', methods: {quantile_stratified: 'Quantiles', temporal: 'Later'}},
                folds: {title: ordered => (ordered ? ' In order ' : ' In blocks '), block: i => `fold ${i}`},
                pipeline: {title: 'Preparation'}, oneSe: {band: 'best + one standard error'},
                ledger: {revision: r => `revision ${r}`}, ignored: unknown(),
            },
            whatif: {open: ' Open ', calm: 'Read only', whyBody: 'Mixed rule and model prose'},
        };""",
    )
    copy = program["read_panel_copy"](source)
    assert copy == {
        "diagrams": {
            "partition": {"title": " Split ", "methods": {"quantile_stratified": "Quantiles"}},
            "folds": {
                "title": {"parameters": ["ordered"], "variants": {"ordered": " In order ", "unordered": " In blocks "}},
                "block": {"parameters": ["i"], "template": "fold {i}"},
            },
            "pipeline": {"title": "Preparation"},
            "oneSe": {"band": "best + one standard error"},
            "ledger": {"revision": {"parameters": ["r"], "template": "revision {r}"}},
        },
        "whatif": {"open": " Open ", "calm": "Read only"},
    }


def test_refusal_and_ask_titles_bind_original_optional_parentheses():
    program = runpy.run_path(str(SCRIPT))
    core = program["Source"](
        "clients/vscode-companion/media/copy/core.js",
        b"""HT.copy.core = {
            refusedTitle: (code, reason) => ` Refusal ${code}${reason ? ' (' + reason + ')' : ''}`,
        };""",
    )
    learn = program["Source"](
        "clients/vscode-companion/media/copy/learn.js",
        b"""HT.copy.learn = {
            aboutLine: (kind, id, label) => `${kind} ${id}${label ? ` (${label})` : ''}`,
        };""",
    )
    assert program["read_panel_copy"](core)["refusedTitle"] == {
        "parameters": ["code", "reason"],
        "variants": {"with_reason": " Refusal {code} ({reason})", "without_reason": " Refusal {code}"},
    }
    assert program["read_panel_copy"](learn)["aboutLine"] == {
        "parameters": ["kind", "id", "label"],
        "variants": {"with_label": "{kind} {id} ({label})", "without_label": "{kind} {id}"},
    }
    changed = program["Source"](core.path, core.content.replace(b"' (' + reason", b"unreviewed(reason)"))
    with pytest.raises(ValueError, match="Unmapped compound"):
        program["read_panel_copy"](changed)


def test_method_diagram_and_notice_bindings_select_the_legacy_variants():
    from hypotrail.ml.tabular.journey import (
        panel_about_line_variant,
        panel_folds_title_variant,
        panel_refused_title_variant,
    )

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["panel"]
    assert copy["figures"]["whatif"] == {
        "calm": "A preview on figures already computed: nothing is recorded.",
        "open": "Open What if? in a wide tab",
        "residualTitle": "Residual explorer",
        "largestTitle": {"template": "The largest errors · {model}", "parameters": ["model"]},
        "largestColumns": {"row": "row", "observed": "observed", "predicted": "predicted", "residual": "residual"},
        "configuration": "Configuration",
        "noDiagnostics": "No diagnostics registered yet: the residual explorer appears once the models are diagnosed.",
        "byYearMissing": "No chart by model year: the diagnostics register no residual by that column.",
    }
    folds = copy["figures"]["diagrams"]["folds"]["title"]["variants"]
    refusal = copy["core"]["refusedTitle"]["variants"]
    about = copy["learn"]["aboutLine"]["variants"]
    assert folds[panel_folds_title_variant(True)] == "Cross-validation: the development rows in time-ordered blocks"
    assert folds[panel_folds_title_variant(False)] == "Cross-validation: the development rows in blocks"
    assert refusal[panel_refused_title_variant("")].format(code="refused") == "The engine refused: refused"
    assert refusal[panel_refused_title_variant("reason")].format(code="refused", reason="reason") == (
        "The engine refused: refused (reason)"
    )
    assert about[panel_about_line_variant("")].format(kind="result", id="identifier") == "result identifier"
    assert about[panel_about_line_variant("label")].format(kind="result", id="identifier", label="label") == (
        "result identifier (label)"
    )


def test_decision_history_preserves_provenance_and_proposal_variants():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["panel"]["decisions"]
    assert copy["basis"]["variants"] == {
        "standing": "delegated (standing)",
        "this_decision": "delegated (this decision)",
        "delegated": "delegated",
        "explicit": "explicit",
        "other": "{basis}",
    }

    from hypotrail.ml.tabular.journey import (
        panel_decision_basis_variant,
        panel_proposal_status_fields,
        panel_proposal_status_variant,
        panel_superseded_variant,
    )

    basis = copy["basis"]["variants"]
    assert basis[panel_decision_basis_variant("delegated_default", None)] == "delegated"
    assert basis[panel_decision_basis_variant("delegated_default", "this_decision")] == "delegated (this decision)"
    assert basis[panel_decision_basis_variant("endorsed", None)].format(basis="endorsed") == "endorsed"
    assert copy["channelWords"]["variants"]["choice"] == "chosen as an option in the chat"
    assert copy["channelWords"]["fallback"].format(channel="api") == "api"
    assert copy["decisionNames"]["success_criterion"] == "the success criterion"
    assert "policy" not in copy["decisionNames"]
    assert copy["correction"] == "Your later correction, in your words: "
    assert copy["supersededAt"]["variants"][panel_superseded_variant(None)] == "superseded"
    assert copy["supersededAt"]["variants"][panel_superseded_variant(0)].format(rev=0) == "superseded at revision 0"
    status = copy["proposalStatus"]["variants"]
    for reason in (None, "", "closed"):
        assert status[panel_proposal_status_variant("closed", reason)] == "{status}"
    reason = "another_proposal_adopted"
    assert status[panel_proposal_status_variant("closed", reason)].format_map(
        panel_proposal_status_fields("closed", reason),
    ) == "closed · another proposal adopted"


def test_final_evidence_copy_preserves_the_regression_preparation_and_result_words():
    from hypotrail.ml.tabular.journey import final_evidence_opened_variant

    program = runpy.run_path(str(SCRIPT))
    path = "clients/vscode-companion/media/copy/evidence.js"
    blob = (
        b"HT.copy.evidence = {"
        b"finalLead: {sealed: ' Shared wording ', opened: 'The final test was opened once.'},"
        b"before: 'Before it can be opened:', beforeItem: {"
        b"choice: task => (task === 'regression' ? 'the model choice confirmed' : 'the decision rule confirmed'),"
        b"model_variant: 'the variant compared', success_criterion: 'the success criterion confirmed'},"
        b"openInChat: 'Opening it is a chat act:', openInChatTraining: 'Training only', "
        b"openedAt: (rev, time) => `Opened at revision ${rev}${time ? `, ${time}` : ''}, in your words:`,"
        b"evaluated: (what, n, refit) => `It measured ${what}, on ${n} final-test rows, refitted on ${refit} development rows.`,"
        b"finalEvidenceTitle: 'Final evidence \xc2\xb7 measured once', "
        b"finalModels: (metric, n) => `${metric} on the ${n} final-test rows`,"
        b"finalCriterion: 'Success criterion judged on the final test: ',"
        b"criterionStatus: {met: 'met', uncertain: 'uncertain'}, points: ' points'"
        b"};\n"
    )

    copy = program["read_panel_copy"](program["Source"](path, blob))
    assert copy["finalLead"] == {"sealed": " Shared wording ", "opened": "The final test was opened once."}
    assert copy["beforeItem"] == {
        "choice": "the model choice confirmed",
        "model_variant": "the variant compared",
        "success_criterion": "the success criterion confirmed",
    }
    assert "openInChatTraining" not in copy and "points" not in copy
    assert copy["openedAt"]["parameters"] == ["rev", "time"]
    opened_at = copy["openedAt"]["variants"]
    assert opened_at[final_evidence_opened_variant(None)].format(rev=5) == "Opened at revision 5, in your words:"
    assert opened_at[final_evidence_opened_variant("")].format(rev=5) == "Opened at revision 5, in your words:"
    assert opened_at[final_evidence_opened_variant("Today")].format(rev=5, time="Today") == (
        "Opened at revision 5, Today, in your words:"
    )
    assert copy["evaluated"]["template"].format(what="the linear model", n=4, refit=5) == (
        "It measured the linear model, on 4 final-test rows, refitted on 5 development rows."
    )
    assert copy["finalModels"]["template"] == "{metric} on the {n} final-test rows"
    assert copy["finalCriterion"] == "Success criterion judged on the final test: "
    assert copy["criterionStatus"] == {"met": "met", "uncertain": "uncertain"}

    changed = blob.replace(b"task === 'regression'", b"task !== 'regression'")
    with pytest.raises(ValueError, match="Unmapped final-test choice"):
        program["read_panel_copy"](program["Source"](path, changed))


def test_sealed_final_test_keeps_the_recorded_method_and_absence_branches():
    from hypotrail.ml.tabular.journey import sealed_final_test_variant

    program = runpy.run_path(str(SCRIPT))
    path = "clients/vscode-companion/media/copy/junior.js"
    blob = (
        b"const METHOD = {stratified: 'Scoring copy', temporal: 'Alternative',"
        b"quantile_stratified: 'the same share of each range of the target'}; "
        b"const finalTestCopy = {"
        b"sealed: (rows, method) => `${rows} rows were set aside when the study was created${METHOD[method] "
        b"? `, ${METHOD[method]}` : ''}. Nobody has read them: no chart, fit or evaluation uses them.`,"
        b"sealedNext: 'Existing mixed wording not used here'}; "
        b"HT.copy.junior = {finalTest: finalTestCopy};\n"
    )

    copy = program["read_panel_copy"](program["Source"](path, blob))["finalTest"]
    assert "sealedNext" not in copy
    assert copy["sealed"]["parameters"] == ["rows", "method"]
    sealed = copy["sealed"]["variants"]
    assert sealed[sealed_final_test_variant("quantile_stratified")].format(rows=5) == (
        "5 rows were set aside when the study was created, the same share of each range of the target. "
        "Nobody has read them: no chart, fit or evaluation uses them."
    )
    assert sealed[sealed_final_test_variant(None)].format(rows=5) == (
        "5 rows were set aside when the study was created. Nobody has read them: no chart, fit or evaluation uses them."
    )
    assert set(sealed) == {"quantile_stratified", "without_method"}

    changed = blob.replace(b"${METHOD[method]}`", b"${OTHERMETHOD[method]}`")
    with pytest.raises(ValueError, match="Unmapped compound sealed final test"):
        program["read_panel_copy"](program["Source"](path, changed))


def test_development_evidence_ports_cv_and_variant_wording_for_regression():
    from hypotrail.ml.tabular.journey import development_variant_description

    program = runpy.run_path(str(SCRIPT))
    path = "clients/vscode-companion/media/copy/evidence.js"
    blob = (
        b"HT.copy.evidence = {"
        b"developmentTitle: 'Development evidence used to choose',"
        b"scheme: {kfold_stratified: k => `Scoring ${k}`,"
        b"  kfold_quantile: k => `Cross-validation in ${k} folds by target range.`,"
        b"  temporal_folds: k => `Cross-validation in ${k} folds in time order.`},"
        b"schemeSplit: 'Legacy single split', sharedGroups: (n, column) => `${n} values of ${column}`,"
        b"measures: {roc_auc: 'AUC', average_precision: 'Average precision', mae: 'MAE', rmse: 'RMSE'},"
        b"variantKind: (kind, strength, group) => (kind === 'regularisation'"
        b"  ? `The variant is the candidate ${strength === 'weak' ? 'with less regularisation' : 'with more regularisation'}.`"
        b"  : kind === 'drop_group' ? `The variant is the candidate without the group of variables \"${group}\".`"
        b"  : 'The variant changes one thing in the candidate.'),"
        b"variantDifference: (metric, rule) => `${metric}: variant minus candidate${rule ? ` \xc2\xb7 ${rule}` : ''}`,"
        b"variantModels: (metric, rule) => `${metric} of each model on the same rows${rule ? ` \xc2\xb7 ${rule}` : ''}`,"
        b"rankingTitle: 'Ranking quality (AUC) on the same rows'"
        b"};\n"
    )
    copy = program["read_panel_copy"](program["Source"](path, blob))
    assert copy["developmentTitle"] == "Development evidence used to choose"
    assert copy["scheme"] == {
        "kfold_quantile": {
            "template": "Cross-validation in {k} folds by target range.", "parameters": ["k"],
        },
        "temporal_folds": {
            "template": "Cross-validation in {k} folds in time order.", "parameters": ["k"],
        },
    }
    assert "schemeSplit" not in copy and "rankingTitle" not in copy
    assert copy["measures"] == {"mae": "MAE", "rmse": "RMSE"}
    assert copy["sharedGroups"] == {"template": "{n} values of {column}", "parameters": ["n", "column"]}
    variant = copy["variantKind"]
    assert variant["parameters"] == ["kind", "strength", "group"]
    assert variant["variants"][development_variant_description("regularisation", "weak")] == (
        "The variant is the candidate with less regularisation."
    )
    assert variant["variants"][development_variant_description("regularisation", "strong")] == (
        "The variant is the candidate with more regularisation."
    )
    assert variant["variants"][development_variant_description("drop_group", None)].format(group="vehicles") == (
        'The variant is the candidate without the group of variables "vehicles".'
    )
    assert variant["variants"][development_variant_description("tuned", None)] == (
        "The variant changes one thing in the candidate."
    )
    assert copy["variantDifference"] == {"template": "{metric}: variant minus candidate", "parameters": ["metric"]}
    assert copy["variantModels"] == {"template": "{metric} of each model on the same rows", "parameters": ["metric"]}

    changed = blob.replace(b"kind === 'drop_group'", b"kind !== 'drop_group'")
    with pytest.raises(ValueError, match="Unmapped development evidence variant"):
        program["read_panel_copy"](program["Source"](path, changed))


def test_panel_variant_cards_keep_the_regression_changes_and_family_words():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    variants = catalog["data"]["panel"]["evidence"]["variants"]

    from hypotrail.ml.tabular.journey import panel_variant_card_description

    card = variants["card"]["changes"]
    assert card["parameters"] == ["kind", "strength", "group", "name"]
    words = card["variants"]
    assert words[panel_variant_card_description("regularisation", "weak")] == (
        "The candidate with less regularisation: a weaker penalty on its coefficients."
    )
    assert words[panel_variant_card_description("regularisation", "strong")] == (
        "The candidate with more regularisation: a stronger penalty on its coefficients."
    )
    assert words[panel_variant_card_description("drop_group", None)].format(group="Mass") == (
        'The candidate without the group of variables "Mass".'
    )
    assert words[panel_variant_card_description("tuned", None)] == (
        "The candidate with its penalty chosen inside each fold by an inner cross-validation "
        "(nested cross-validation)."
    )
    assert words[panel_variant_card_description("family", None)].format(name="Explainable boosting") == (
        "Another model family: Explainable boosting."
    )
    assert words[panel_variant_card_description(None, None)] == "The variant changes one thing in the candidate."
    assert variants["families"]["flag"]["nonlinearity"]["template"] == "A curved shape in {feature} ({p})"
    assert variants["family"]["shapeTitle"]["template"] == "Shape of {term}: score added along its values"
    assert "budgetLegacy" not in variants and "budgetWhy" not in variants
    assert "C" not in variants["card"]["tuningParams"]


def test_panel_variant_cards_refuse_an_unmapped_kind_condition():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/evidence.js",
        b"HT.copy.evidence = {variants: {card: {changes: (kind, strength, group, name) => "
        b"kind === 'another_kind' ? 'Unreviewed case' : 'Fallback'}}};",
    )
    with pytest.raises(ValueError, match="Unmapped variant card kind condition"):
        program["read_panel_copy"](source)


def test_diagnostics_copy_keeps_shared_text_and_regression_readings_without_scoring():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/evidence.js",
        b"HT.copy.evidence = {diagnosticsTitle: 'Diagnostics', diagnosticsLead: ' Shared scoring and regression wording ',"
        b"diagnosticsWhere: {development: 'Development evidence', final: 'Final evidence'}, diag: {"
        b"rows: {out_of_fold: n => `On ${n} out-of-fold rows.`, validation: n => `Validation ${n}.`,"
        b"final_test: n => `On ${n} final-test rows.`},"
        b"segments: {small: 'small', notDefined: 'Scoring only'},"
        b"modelTitle: name => `The ${name}`, atRule: rule => unmapped(rule),"
        b"confusion: {question: 'Scoring only'}, calibration: {question: 'Scoring only'},"
        b"coefficients: {caption: (k, n) => `The ${k} largest of ${n} coefficients`, excludes: 'excludes zero'},"
        b"regression: {mae: 'Mean absolute error ', byFeature: column => `Mean residual by ${column}`}"
        b"}};\n",
    )
    copy = program["read_panel_copy"](source)
    assert copy["diagnosticsLead"] == " Shared scoring and regression wording "
    assert copy["diagnosticsWhere"] == {"development": "Development evidence", "final": "Final evidence"}
    diag = copy["diag"]
    assert set(diag) == {"rows", "segments", "modelTitle", "coefficients", "regression"}
    assert diag["rows"] == {
        "out_of_fold": {"template": "On {n} out-of-fold rows.", "parameters": ["n"]},
        "final_test": {"template": "On {n} final-test rows.", "parameters": ["n"]},
    }
    assert diag["segments"] == {"small": "small"}
    assert diag["coefficients"]["excludes"] == "excludes zero"
    assert diag["regression"] == {
        "mae": "Mean absolute error ",
        "byFeature": {"template": "Mean residual by {column}", "parameters": ["column"]},
    }


def test_guide_data_card_and_structure_limits_keep_the_original_distinctions():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    intro = copy["audience"]["guide_status"]["show_data_card"]
    assert intro.format(sample_rows_in_words="eight") == (
        "First, look at the data with the assistant: what one row describes, the columns and what each one means, "
        "and eight rows drawn at random. Nothing is decided at this step."
    )
    structure = copy["defensibility"]["limits"]["missing_structure"]
    assert structure["entity"] == (
        "The data have no entity identifier, so the study cannot check whether the same entity appears in several partitions."
    )
    assert "cannot check drift over time" in structure["time"]


def test_guide_reconfirmation_keeps_the_distinct_changes_and_limits():
    from hypotrail.ml.tabular.journey import guide_decision_reason_fields, guide_reconfirmation_text, remedy_activity_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    audience = copy["audience"]
    reasons = audience["guide_status"]["reconfirmation_reasons"]
    assert guide_reconfirmation_text(reasons["decision"], guide_decision_reason_fields(
        "conclusion", " after review", audience,
    )) == "The conclusion changed after review"
    assert guide_reconfirmation_text(
        reasons["activity"], remedy_activity_fields("fit.linear", audience),
    ) == "The code of the linear model changed"
    assert copy["defensibility"]["limits"]["no_causality"] == (
        "Associations in observational data do not show that acting on a variable would change the outcome."
    )


def test_state_limits_keep_the_original_out_of_fold_warning():
    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    limits = catalog["data"]["python"]["defensibility"]["limits"]
    assert limits["validation_is_not_independent"] == (
        "Out-of-fold predictions on the development rows are used to compare the models and the variant, so "
        "they are development evidence, not independent evidence of future performance. Only the sealed final "
        "test, opened once, is."
    )


def test_guide_recovery_explains_interruption_and_reconfirmation():
    from hypotrail.ml.tabular.journey import guide_interruption_fields, guide_limit_fields, remedy_decision_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    audience = catalog["data"]["python"]["audience"]
    status = audience["guide_status"]
    interruption = status["outcome_unknown"].format_map(guide_interruption_fields({"activity": "fit.linear"}, audience))
    assert interruption.startswith("A " "run of the linear model stopped before it finished, and its outcome is unknown.")
    assert status["reconfirm"].format_map(remedy_decision_fields("conclusion", audience)) == (
        "Your answer on the conclusion must be confirmed again: something it depends on changed after you confirmed it."
    )
    assert status["unconfirmed"].format_map(guide_limit_fields(
        {"decisions": ["split", "conclusion"]}, audience,
    )) == "Not confirmed by you yet: the split and the conclusion."
    assert status["sealed_reconfirmation"].startswith("The final test is still sealed: none of its rows was read.")


def test_full_data_card_keeps_the_structural_warnings_and_group_counts():
    from hypotrail.ml.tabular.journey import card_group_fields, card_twins_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    card = catalog["data"]["python"]["data_card_text"]
    assert card["labels"]["development"].format(rows=300, columns=8) == "Development rows: 300, columns: 8"
    assert card["identical_features"].format_map(card_twins_fields({"identical_feature_rows": 2})) == (
        "2 development rows are identical to another row on every column that describes them (their target may "
        "differ): split apart, a row is predicted from its twin."
    )
    assert card["declared_group"].format_map(card_group_fields(
        {"column": "production year", "groups": 12, "rows_in_repeated_groups": 295},
    )) == "production year: 12 distinct values; 295 rows share their value with another row, so the folds can put a group on both sides."


def test_full_data_card_keeps_target_and_variable_description_layout():
    from hypotrail.ml.tabular.journey import card_target_fields, card_variable_fields

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    card = catalog["data"]["python"]["data_card_text"]
    target = {"column": "mpg", "unit": "mpg", "description": "Fuel economy"}
    assert card["target"].format_map(card_target_fields(target, card["labels"])) == "Target: mpg (in mpg): Fuel economy"
    fields = {"name": "weight", "type": "number", "unit": "lb", "role": "feature", "description": "Vehicle weight"}
    assert card["variable"].format_map(card_variable_fields(fields)) == "- weight (number, lb, feature): Vehicle weight"


def test_automatic_model_explanation_preserves_the_two_distinct_model_names():
    from hypotrail.ml.tabular.journey import automatic_comparison_fields, automatic_one_se_fields, automatic_one_se_variant

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]
    auto = copy["automation"]
    one_se = {"pick": "fit.baseline", "best": "fit.linear"}
    assert auto["selection_rule"][automatic_one_se_variant(one_se)].format_map(
        automatic_one_se_fields(one_se, copy["audience"]),
    ) == " The one-standard-error rule keeps the mean baseline; the best on average is the linear model."
    assert auto["comparison_item"].format_map(automatic_comparison_fields(
        {"mae": 2.5}, {"unit": "mpg"}, "The second variant · EBM",
    )) == "2.50 mpg for the second variant, EBM"


def test_automatic_computation_text_reads_counts_from_the_result_fields():
    from hypotrail.ml.tabular.journey import (
        automatic_fold_range_fields,
        automatic_missing_fields,
        automatic_outside_fields,
        automatic_quality_row_fields,
        automatic_sealed_count_fields,
        automatic_split_count_fields,
    )

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["automation"]
    sealed = copy["sealed_count"].format_map(automatic_sealed_count_fields({"rows": 1_025}))
    each = copy["fold_range"].format_map(automatic_fold_range_fields(924, 1_010))
    assert copy["fold_summary"].format_map(automatic_split_count_fields(
        3, copy["fold_kinds"]["kfold_quantile"], each, 2_925, sealed,
    )) == (
        "3 folds stratified on target quantiles, 924 to 1,010 rows each, on 2,925 development rows"
        "; the final test stays sealed (1,025 rows)."
    )
    assert copy["missing_cells"].format_map(automatic_missing_fields(3, 1_221, ["A", "B"], copy)) == (
        "3 of 1,221 rows with a missing value (A and B)"
    )
    assert copy["no_missing_cells"].format_map(automatic_quality_row_fields(1, copy)) == "no missing value in 1 row"
    assert copy["repeated_rows"].format_map(automatic_quality_row_fields(2, copy)) == "2 rows repeated"
    assert copy["outside_ranges"].format_map(automatic_outside_fields(1_016)) == (
        "1,016 values outside the declared ranges"
    )


def test_automatic_text_counts_the_diagnostics_and_recorded_actions():
    from hypotrail.ml.tabular.journey import (
        automatic_diagnostic_fields,
        automatic_refusal_fields,
        automatic_review_queue_fields,
        automatic_run_count_fields,
    )

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["automation"]
    audience = catalog["data"]["python"]["audience"]
    assert copy["diagnostic_result"].format_map(automatic_diagnostic_fields(
        [{"check": "bias"}], ["Bias"], copy,
    )) == "1 flag: Bias. A flag is a hint that another model family may follow the data more closely, not a proof."
    assert copy["diagnostic_result"].format_map(automatic_diagnostic_fields(
        [{"check": "bias"}, {"check": "variance"}], ["Bias", "Variance"], copy,
    )).startswith("2 flags: Bias; Variance.")
    assert copy["refused_at"].format_map(automatic_refusal_fields("fixture_step", audience)) == "Refused at: fixture step."
    queue = [{"decision_id": "first_fixture_step"}, {"decision_id": "second_fixture_step"}]
    assert copy["review_queue"].format_map(automatic_review_queue_fields(queue, audience)) == (
        "Decisions to review (2): first fixture step and second fixture step."
    )
    steps = [{"kind": "run"}, {"kind": "await_user_words"}, {"kind": "unrelated"}, {"kind": "run"}]
    assert copy["run_counts"].format_map(automatic_run_count_fields(steps)) == (
        "This " "run: 1 decisions recorded, 2 computations."
    )


def test_panel_check_counts_keep_both_original_word_forms():
    program = runpy.run_path(str(SCRIPT))
    read = program["read_panel_copy"]
    source = program["Source"]
    root = "clients/vscode-companion/media/copy"
    overview = read(source(
        f"{root}/overview.js",
        b"HT.copy.overview = {checksErrors: n => (n === 1 ? `${n} error` : `${n} errors`),"
        b"checksWarnings: n => (n === 1 ? `${n} warning` : `${n} warnings`)};",
    ))
    assert overview == {
        "checksErrors": {"parameters": ["n"], "variants": {"one": "{n} error", "several": "{n} errors"}},
        "checksWarnings": {"parameters": ["n"], "variants": {"one": "{n} warning", "several": "{n} warnings"}},
    }


def test_panel_chart_legend_and_eda_outcome_keep_the_original_words():
    program = runpy.run_path(str(SCRIPT))
    core = program["read_panel_copy"](program["Source"](
        "clients/vscode-companion/media/copy/core.js",
        b"HT.copy.core = {legendBand: 'what chance alone draws', done: {W4: 'Ran on training rows.',"
        b"W5: 'Regenerated the report and notebook.', W7: 'Exported the handoff pack.'}};",
    ))
    assert core == {"legendBand": "what chance alone draws", "done": {"W4": "Ran on training rows."}}


def test_panel_chart_findings_and_data_headline_keep_both_original_branches():
    program = runpy.run_path(str(SCRIPT))
    figures = program["read_panel_copy"](program["Source"](
        "clients/vscode-companion/media/copy/figures.js",
        b"HT.copy.figures = {quality: {concl: (changed, n) => "
        b"(changed ? `The draft changes ${changed}; the other ${n} columns keep the fixed preparation,"
        b" on the same figures.` : `No column is changed: the ${n} columns keep the fixed preparation,"
        b" on the same figures.`)}, fallbackHeadlines: {discover_data: (rows, dev, sealed) => "
        b"(rows ? `${rows} rows read: ${dev} to develop, ${sealed} sealed for the final test.`"
        b" : 'The data card was read.')}};",
    ))
    assert figures["quality"]["concl"] == {
        "parameters": ["changed", "n"],
        "variants": {
            "with_changes": "The draft changes {changed}; the other {n} columns keep the fixed preparation,"
                            " on the same figures.",
            "without_changes": "No column is changed: the {n} columns keep the fixed preparation, on the same figures.",
        },
    }
    assert figures["fallbackHeadlines"]["discover_data"] == {
        "parameters": ["rows", "dev", "sealed"],
        "variants": {
            "with_rows": "{rows} rows read: {dev} to develop, {sealed} sealed for the final test.",
            "without_rows": "The data card was read.",
        },
    }


def test_page_keeps_the_review_recovery_and_end_labels():
    program = runpy.run_path(str(SCRIPT))
    source = program["Source"](
        "clients/vscode-companion/media/copy/page.js",
        b"HT.copy.page = {"
        b" reviewCard: 'Automatic decision \xc2\xb7 to review',"
        b" notByYou: 'Chosen by the automatic mode, not by you.',"
        b" valueLine: 'Value: ', toJudge: 'To judge: ',"
        b" reopenedCard: 'Why we come back to it', setAside: 'Your answer was set aside',"
        b" holdCard: 'On hold in your words',"
        b" holdNote: 'Nothing on hold is confirmed until you resolve it, in the chat.',"
        b" executionCard: 'First, the interrupted " b"run',"
        b" executionBody: 'A " b"run stopped before it finished. It is listed under To handle;"
        b" say in the chat, in your own words, that you know its outcome is unknown.',"
        b" after: 'And after', exportPlanInChat: 'Azure ML export',"
        b" deliverablesBody: (from, now) => `The study is at revision ${now}.`"
        b"};",
    )
    assert program["read_panel_copy"](source) == {
        "reviewCard": "Automatic decision · to review",
        "notByYou": "Chosen by the automatic mode, not by you.",
        "valueLine": "Value: ",
        "toJudge": "To judge: ",
        "reopenedCard": "Why we come back to it",
        "setAside": "Your answer was set aside",
        "holdCard": "On hold in your words",
        "holdNote": "Nothing on hold is confirmed until you resolve it, in the chat.",
        "executionCard": "First, the interrupted " "run",
        "executionBody": "A " "run stopped before it finished. It is listed under To handle;"
                         " say in the chat, in your own words, that you know its outcome is unknown.",
        "after": "And after",
    }


def test_automatic_review_preserves_recorded_availability_wording():
    from hypotrail.ml.tabular.journey import (
        automatic_availability_fields,
        automatic_availability_reason_fields,
    )

    catalog = json.loads((SCRIPT.parents[2] / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())
    copy = catalog["data"]["python"]["automation"]
    wording = copy["availability"]
    reasons = copy["availability_reasons"]
    excluded = [
        wording["reason"].format_map(automatic_availability_reason_fields("Late", "not_available", reasons)),
        wording["reason"].format_map(automatic_availability_reason_fields("Other", "new_status", reasons)),
    ]
    fields = automatic_availability_fields(["Alpha", "Beta"], excluded)
    assert wording["separator"].join(wording[key].format_map(fields) for key in ("kept", "excluded")) == (
        "keep Alpha and Beta; exclude Late (known only after the prediction moment) and Other (new_status)"
    )


def test_preparation_and_variant_proposals_reproduce_the_approved_english_pauses():
    root = SCRIPT.parents[2]
    catalog = json.loads((root / "src/hypotrail/ml/tabular/journey/texts.json").read_bytes())["data"]["python"]
    references = root / "tests/fixtures/parity/reference-en"
    for group, template, filename, slots in (
        ("preparation", "signed_log_proposal", "08-preprocessing-pause.json", {"feature": "horsepower"}),
        ("trials", "tuned_ebm_proposal", "12-model_variant-pause.json", {"features": "horsepower and weight"}),
    ):
        capture = json.loads((references / filename).read_bytes())
        expected = capture["summary"]["next_action"]["pause"]["proposal_text"]
        assert catalog[group][template].format_map(slots) == expected
