"""Source provenance for Parity v1 journey content."""

from hashlib import sha256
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
        b"binary: {ui: {title: {en: Binary}}}\n",
    )
    report = program["Source"](
        "framework/mlkit/study/content/report.yaml",
        b"summary: {title: Base, body: Base}\n"
        b"cross_validation: {summary: {title: CV, foot: CV}}\n"
        b"regression:\n  summary: {title: Regression, body: '  Regression  '}\n"
        b"  cross_validation: {summary: {title: '  Regression CV  '}}\n",
    )
    assert program["lesson_catalog"](lesson, report)["data"] == {
        "lesson": {"ui": {"title": {"en": "  Regression  "}, "subtitle": "Shared"}},
        "report": {"summary": {"title": "  Regression CV  ", "body": "  Regression  ", "foot": "CV"}},
    }
