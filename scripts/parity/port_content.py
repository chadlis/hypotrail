"""Read the pinned legacy sources for the Parity v1 journey content port."""

import argparse
import ast
from dataclasses import dataclass
import hashlib
from itertools import count
import json
from pathlib import Path, PurePosixPath
import re
import subprocess


LEGACY_COMMIT = "4ef4925af0568dbf57ec02ed872a1af2b1f00b14"
_CONTENT = "framework/mlkit/study/content"
_COPY = "clients/vscode-companion/media/copy"
_ENGINE = "framework/mlkit/study"
_COMMIT = re.compile(r"[0-9a-f]{40}")
_LOCALE = re.compile(rb"\b_t\s*\(|\bEN:|['\"]en['\"]")


@dataclass(frozen=True)
class Source:
    path: str
    content: bytes

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


def _git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(root), *args],
        input=data, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    return result.stdout


def _source_kind(name: str) -> str | None:
    path = PurePosixPath(name)
    if path.parent.as_posix() == _CONTENT and path.suffix == ".yaml":
        return "yaml"
    if path.parent.as_posix() == _COPY and path.suffix == ".js":
        return "javascript"
    if path.is_relative_to(_ENGINE) and path.suffix == ".py":
        return "python"
    return None


def _source_objects(root: Path, revision: str) -> list[tuple[str, str, str]]:
    output = _git(root, "ls-tree", "-rz", revision, "--", _ENGINE, _COPY)
    found = []
    for row in output.split(b"\0"):
        if not row:
            continue
        header, raw_name = row.split(b"\t", 1)
        mode, object_type, oid = header.decode("ascii").split()
        name = raw_name.decode()
        kind = _source_kind(name)
        if kind is None:
            continue
        if object_type != "blob" or mode not in ("100644", "100755"):
            raise ValueError("A journey source must be a regular Git blob.")
        found.append((name, kind, oid))
    return sorted(found)


def read_sources(root: Path, revision: str = LEGACY_COMMIT) -> list[Source]:
    """Read source blobs from a full commit while ignoring checkout contents."""
    if not _COMMIT.fullmatch(revision) or _git(root, "cat-file", "-t", revision).strip() != b"commit":
        raise ValueError("Give the full commit for the pinned journey sources.")
    objects = _source_objects(root, revision)
    data = b"".join((oid + "\n").encode("ascii") for _, _, oid in objects)
    blobs = _git(root, "cat-file", "--batch", data=data)
    sources = []
    offset = 0
    for name, kind, oid in objects:
        end = blobs.index(b"\n", offset)
        actual, object_type, size = blobs[offset:end].decode("ascii").split()
        first = end + 1
        offset = first + int(size) + 1
        if actual != oid or object_type != "blob" or blobs[offset - 1:offset] != b"\n":
            raise ValueError("The pinned journey source blob could not be verified.")
        content = blobs[first:offset - 1]
        if kind != "python" or _LOCALE.search(content):
            sources.append(Source(name, content))
    if offset != len(blobs):
        raise ValueError("Git returned unexpected journey source bytes.")
    return sources


def read_english_yaml(source: Source) -> dict | None:
    """Select English YAML fields while retaining their decoded string values."""
    import yaml

    if _source_kind(source.path) != "yaml":
        raise ValueError("Give a pinned journey YAML catalog.")
    if PurePosixPath(source.path).stem.endswith("_fr"):
        return None
    document = yaml.safe_load(source.content)
    if not isinstance(document, dict):
        raise ValueError("A journey YAML catalog must be an object.")
    return _without_french(document)


def _without_french(node):
    if isinstance(node, list):
        return [_without_french(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {
        key: _without_french(value)
        for key, value in node.items()
        if not isinstance(key, str) or (key != "fr" and not key.startswith("fr_") and not key.endswith("_fr"))
    }


def _english(node: ast.expr, source: str) -> dict:
    names = count(1)

    def segment(expr):
        text = ast.get_source_segment(source, expr)
        if text is None:
            raise ValueError(f"missing source span at line {expr.lineno}")
        return text

    def hole(value, conversion=None, format_spec=None):
        return {
            "kind": "hole",
            "name": f"value_{next(names)}",
            "expression": segment(value),
            "conversion": conversion,
            "format": visit(format_spec) if format_spec is not None else None,
        }

    def visit(expr):
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return {"kind": "literal", "value": expr.value}
        if isinstance(expr, ast.JoinedStr):
            return {"kind": "template", "parts": [visit(part) for part in expr.values]}
        if isinstance(expr, ast.FormattedValue):
            conversion = None if expr.conversion == -1 else chr(expr.conversion)
            return hole(expr.value, conversion, expr.format_spec)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            return {"kind": "add", "left": visit(expr.left), "right": visit(expr.right)}
        if isinstance(expr, ast.IfExp):
            return {"kind": "if", "condition": segment(expr.test),
                    "then": visit(expr.body), "else": visit(expr.orelse)}
        return hole(expr)

    return visit(node)


def read_english_python(source: Source) -> list[dict]:
    """Read English _t arguments as syntax, without importing the legacy module."""
    if _source_kind(source.path) != "python":
        raise ValueError("Give a pinned journey Python source.")
    text = source.content.decode("utf-8")
    tree = ast.parse(text, source.path)
    calls = sorted(
        (node for node in ast.walk(tree)
         if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
         and node.func.id == "_t"),
        key=lambda node: (node.lineno, node.col_offset),
    )
    records = []
    for call in calls:
        if len(call.args) != 3 or call.keywords:
            raise ValueError(f"{source.path}:{call.lineno}: expected _t(lang, en, fr)")
        english = call.args[1]
        records.append({"line": call.lineno, "column": call.col_offset,
                        "english": _english(english, text)})
    return records


def read_english_javascript(source: Source) -> dict:
    """Parse the panel copy without loading it as a JavaScript program."""
    if _source_kind(source.path) != "javascript":
        raise ValueError("Give a pinned journey panel copy source.")
    result = subprocess.run(
        ["node", str(Path(__file__).with_name("read_copy.cjs")), source.path],
        input=source.content, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    catalog = json.loads(result.stdout)
    if catalog["file"] != source.path or catalog["sha256"] != source.digest:
        raise ValueError("The panel copy parser returned a different source identity.")
    return catalog


_STATIC_FILES = ("glossary", "learn", "step_cards", "steps")


def _overlay(base: dict, override: dict) -> dict:
    merged = dict(base)
    for name, value in override.items():
        original = merged.get(name)
        merged[name] = _overlay(original, value) if isinstance(original, dict) and isinstance(value, dict) else value
    return merged


def static_catalog(source: Source) -> dict:
    """Copy a regression catalog using the legacy selectors for that catalog."""
    kind = PurePosixPath(source.path).stem
    if kind not in _STATIC_FILES:
        raise ValueError("The catalog does not have a reviewed static port.")
    document = read_english_yaml(source)
    data = {name: value for name, value in document.items() if name != "schema"}
    if kind == "learn":
        data["predictions"] = [entry for entry in data["predictions"] if entry["task"] == "regression"]
    if kind == "glossary":
        binary_only = set(data["binary_only"])
        terms = {name: value for name, value in data["terms"].items() if name not in binary_only}
        terms.update(data["regression_terms"])
        cv = _overlay(data["cv_terms"], data["regression_cv_terms"])
        data = {"terms": {name: _overlay(entry, cv.get(name, {})) for name, entry in terms.items()}}
    if kind == "steps":
        steps = {**data["steps"], **data["regression_steps"]}
        steps.pop("policy", None)
        cv = {**data["cv_steps"], **data["regression_cv_steps"]}
        data = {
            "steps": {name: _overlay(entry, cv.get(name, {})) for name, entry in steps.items()},
            "moments": [{"id": moment["id"], "title": moment["title"]} for moment in data["moments"]],
            "pending": data["pending"],
            "stale": data["stale"],
        }
    return {"schema_version": "journey-content/1", "language": "en", "kind": kind, "data": data}


def lesson_catalog(lesson_source: Source, report_source: Source) -> dict:
    """Copy the lesson page's two English catalogs with their regression overlays."""
    lesson = read_english_yaml(lesson_source)
    report = read_english_yaml(report_source)
    lesson_base = {name: value for name, value in lesson.items() if name not in {"schema", "regression", "binary"}}
    report_base = {name: value for name, value in report.items() if name not in {"schema", "regression", "cross_validation"}}
    report_regression = {name: value for name, value in report["regression"].items() if name != "cross_validation"}
    report_cv = _overlay(_overlay(report_base, report_regression), report["cross_validation"])
    return {
        "schema_version": "journey-content/1",
        "language": "en",
        "kind": "lesson",
        "data": {
            "lesson": _overlay(lesson_base, lesson["regression"]),
            "report": _overlay(report_cv, report["regression"].get("cross_validation", {})),
        },
    }


def static_catalogs(old: Path) -> dict[str, dict]:
    sources = {source.path: source for source in read_sources(old)}
    catalogs = {kind: static_catalog(sources[f"{_CONTENT}/{kind}.yaml"]) for kind in _STATIC_FILES}
    catalogs["lesson"] = lesson_catalog(sources[f"{_CONTENT}/lesson.yaml"], sources[f"{_CONTENT}/report.yaml"])
    return catalogs


def main() -> int:
    """Regenerate or check the currently implemented static T06 catalogs."""
    from jsonschema import Draft202012Validator

    parser = argparse.ArgumentParser(description=main.__doc__, allow_abbrev=False)
    parser.add_argument("--old-hypotrail", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    old = args.old_hypotrail.resolve()
    output = args.output.resolve()
    if output.is_relative_to(old):
        parser.error("The pinned legacy repository is read-only.")
    schema = Path(__file__).resolve().parents[2] / "src/hypotrail/core/journey.schema.json"
    validator = Draft202012Validator(json.loads(schema.read_bytes()))
    catalogs = static_catalogs(old)
    for catalog in catalogs.values():
        validator.validate(catalog)
    if not args.check:
        output.mkdir(parents=True, exist_ok=True)
    for kind, catalog in catalogs.items():
        destination = output / f"{kind}.json"
        if destination.resolve().is_relative_to(old):
            parser.error("The pinned legacy repository is read-only.")
        encoded = (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode()
        if args.check:
            if not destination.is_file() or destination.read_bytes() != encoded:
                parser.error(f"Generated {kind}.json differs from the pinned source port.")
        else:
            destination.write_bytes(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
