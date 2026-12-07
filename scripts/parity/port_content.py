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


def source_manifest(sources: list[Source], dispositions: dict, revision: str = LEGACY_COMMIT) -> dict:
    """Bind the reviewed release dispositions to each pinned source's bytes."""
    paths = {source.path for source in sources}
    if paths != dispositions.keys():
        raise ValueError("Every pinned source must have one disposition.")
    entries = []
    for source in sorted(sources, key=lambda entry: entry.path):
        status, reason = dispositions[source.path]
        if status not in {"ported", "not in v1"} or not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"Unresolved release disposition for {source.path}.")
        entries.append({"path": source.path, "sha256": source.digest, "status": status, "reason": reason})
    return {"source_commit": revision, "sources": entries}


def manifest_dispositions(manifest: dict) -> dict[str, tuple[str, str]]:
    """Read the authored dispositions without trusting the manifest's digests."""
    dispositions = {}
    for entry in manifest["sources"]:
        path = entry["path"]
        if path in dispositions:
            raise ValueError(f"Duplicate source disposition for {path}.")
        dispositions[path] = (entry["status"], entry["reason"])
    return dispositions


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


def read_selected_python_literals(source: Source, selection: dict[int, str]) -> dict[str, str]:
    """Read literal English arguments for explicitly reviewed source locations."""
    result = {}
    for entry in read_english_python(source):
        line = entry["line"]
        if line not in selection or entry["english"]["kind"] != "literal":
            continue
        name = selection[line]
        if name in result:
            raise ValueError(f"Ambiguous pinned literal at {source.path}:{line}.")
        result[name] = entry["english"]["value"]
    if result.keys() != set(selection.values()):
        raise ValueError(f"Pinned literal not found in {source.path}.")
    return result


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
    if any(issue["kind"] == "parse-error" for issue in catalog["issues"]):
        raise ValueError(f"Invalid pinned JavaScript in {source.path}.")
    return catalog


_STEP_CARD_COPY = {
    "nowHeading", "blocks", "more", "waits", "see", "conclude", "cannot", "cited",
    "citedNone", "how", "trap", "others", "showChart", "noChart", "stale", "pending",
    "notComputed", "failed", "unavailable", "reading", "frames", "pause", "budget",
    "budgetTitle", "decided", "who", "noDecision", "inProgress", "waitsYou", "marks",
    "brief", "pictures", "timeline", "board", "strata", "folds", "metric", "criterionExample",
    "bars", "sample", "structure", "verdicts", "summary", "trend", "corr", "dots", "measures",
    "obsPred", "resid", "bias", "paired", "oneSe", "devFinal", "gauge", "distribution",
}
_PAGE_COPY = {
    "askQuestions",
    "waiting", "staleBecause", "unknownRun", "figureQuestion", "deliverablesBodyUnknown",
    "conclusion", "journey", "effects", "effectsReview", "effectsReopened", "effectsReading",
    "title", "anchors", "contents", "todoKinds", "drawers", "reading", "theme", "more",
    "language", "languageNames", "refreshLine", "ageNow", "ageSeconds", "ageMinutes",
    "switchStudy", "howItWorks", "tasks", "seal", "defensible", "reviewer", "activities",
    "todo", "run", "sources", "integrity", "checks", "details", "since", "fromPanel",
    "now", "nowReview", "claim", "waitsFor", "toAnswer", "path", "tools",
    "dataCard", "frame", "facts", "sample", "anomaly", "columnsFold", "specialFold", "specialRegion",
    "specialNote", "specialTruncated", "whySampleFold", "whySample", "dataDrawerAtStep1",
    "chartsInPath", "seeInPathLink", "anotherChartLater", "anotherChartFiled",
    "progress", "sinceCount", "nowFirst", "optionsLead", "copy", "copyTitle", "copied",
    "marks", "flags", "badges", "phaseDone", "basis", "inProgress", "yourWords", "noReason",
    "reasonGiven", "source", "history", "seeFigure", "resultLine", "fitLine", "whereFrom",
    "fromPanelLine", "computedLine", "noFigure", "askStep",
    "delegatedScope", "sourceResults", "staleResult", "staleBadge", "devColumn", "finalColumn",
    "notionsIntro", "notionsNone", "notionsReading", "conceptCards", "inYourStudy",
    "deliverablesOne", "deliverablesFailedOne", "notGeneratedYet", "regenerate", "askInChat",
    "reviewCard", "notByYou", "valueLine", "toJudge", "reopenedCard", "setAside", "holdCard",
    "holdNote", "executionCard", "executionBody", "after",
    "automation", "ledger",
}
_LEARN_COPY = {
    "title", "layerTitle", "layerIntro", "layerIntroTerm", "layerIntroEnd", "layerReading",
    "layerError", "retry", "cardLabel", "cardStep", "cardMissing", "showConcept",
    "hideConcept", "hideCards", "showCards", "cardsHidden", "noCards", "exampleNeeded",
    "predictTag", "predictionsTitle", "yourAnswer", "revealTitle", "revealLater", "keptLocal",
    "resetAnswers", "noPredictions", "ask", "askTitle", "askAbout", "askQuestion",
    "askHint", "askCopy", "aboutLine", "handoffTitle", "handoffIntro", "exportButton",
    "exportFolder", "exportFiles", "exportFile", "exportOut", "exportIncomplete",
    "exportStaleReport", "openFolder", "afterStudyTitle", "reviewerLine",
}
_LESSON_COPY = {
    "atThisStep", "inThisStudy", "keep", "defSep", "learnMore", "next", "andThen", "tags",
    "folds", "guide", "frames", "none", "rowsOf", "developmentRows", "finalRows",
    "read", "whatifBias", "steps", "concl", "copyQuestion", "inTheChat",
}
_CORE_COPY = {
    "why", "sourceWord", "legendInterval", "legendBand", "legendSmall", "binFrom", "binTo", "rowsWord",
    "reading", "updating", "loadErrorTitle", "loadErrorDetail", "loadErrorNext", "retry",
    "lastRead", "viewError", "engineVerbatim", "failedTitle", "invalidTitle", "cancelledTitle",
    "problemsTitle", "notPromotedTitle", "recordedWords", "modalCancel", "close", "showValues",
    "hideValues", "small", "working", "refusedTitle", "done",
}
_FIGURES_COPY = {
    "lookAt", "figuresOf", "noChart", "reading", "frames", "quality", "residuals", "budget",
    "perFold", "intervalKind", "devFinal", "conclusionParts", "after", "running", "runningWhat",
    "limits", "fallbackHeadlines", "decidedBy", "decision", "figuresInPath", "diagrams", "whatif",
}
_EVIDENCE_COPY = {
    "resultsTitle", "filterLabel", "filters", "staleBadge", "integrityBadge", "notCited",
    "empty", "truncated", "more", "detailTitle", "choose", "readingDetail", "reading",
    "updating", "loadError", "showList", "retry", "fullId", "copyId", "copyFallback", "facts",
    "rows", "fingerprintMatches", "codeChangedSince", "showInReport", "notInReport", "askAgent",
    "staleTitle", "codeChanged", "upstreamNotCurrent", "sourcesChanged", "uncertaintyTitle",
    "oneSide", "includesZero", "bootstrap", "differenceTitle", "difference", "metrics", "fits",
    "reference", "lineageTitle", "lineageIntro", "lineageChoose", "lineageLabel", "kinds",
    "status", "yourDecision", "noImpact", "showTable", "hideTable", "nodesCaption",
    "edgesCaption", "nodeColumns", "edgeColumns", "ledgerTitle", "ledgerColumns",
    "ledgerEmpty", "purposes", "purposeWords", "partitions",
    "finalTitle", "finalLead", "sealedRows", "developmentRows", "finalRows", "openInChat",
    "before", "beforeItem", "done", "notYet", "openedAt", "evaluated", "changedAfter",
    "trials", "trialsWhy", "finalEvidenceTitle", "finalNotYet", "finalAbsent", "finalStale",
    "finalModels", "finalCriterion", "criterionStatus", "interval", "to", "close",
    "idLine", "fullId", "copyId", "copyFallback", "sourceStatus", "impact", "exposure", "intervalTitle", "features",
    "developmentTitle", "scheme", "schemeWhy", "grouped", "sharedGroups",
    "spreadTitle", "spreadColumns", "spreadWhy", "measures", "variantTitle",
    "variantKind", "variantDifference", "variantModels", "variantSentence", "variants",
    "diagnosticsTitle", "diagnosticsLead", "diagnosticsWhere", "diag",
}
_DECISIONS_COPY = {
    "trialsTitle", "proposedValue", "details", "availability", "evidenceChip", "slotWords",
    "effectsTitle", "effectsTitleOpening", "effectsLoading", "effectsUpdating", "effectsNothing",
    "effectsFirst", "kept", "keptFits", "toConfirmAgain", "regenerated", "becomesStale", "refitted",
    "nothing", "artefactNames", "and", "supersedesOpen", "blockedTitle", "effectsMissing",
    "historyTitle", "historyCaption", "columns", "basis", "basisChannel", "basisChip", "basisHelp",
    "channelWords", "decisionNames", "noReason", "concern", "correction", "atRevision", "superseded",
    "supersededAt", "noHistory", "notAuthenticated", "unconfirmedTitle", "proposalStatus", "historyError", "retry",
}
_OVERVIEW_COPY = {
    "noDigest", "sinceStart", "thisSession", "sinceTime", "optionBoundary", "optionStart",
    "showSince", "updating", "keptFits", "showAll", "truncated", "engineRecord", "nothingChanged",
    "deliverableLabel", "deliverable", "openInBrowser", "openReportName", "openFile", "statusChip",
    "statusText", "nothingRendered", "working", "regeneratedProblems", "checksTitle", "checksClean",
    "checksErrors", "checksWarnings", "checksNone", "checksFailed", "retry", "checksRunning",
    "open", "openFinding", "journeyLabels",
    "criterion",
}
_EDA_REGRESSION_COPY = {
    "meanIntervalLine", "bandOutside", "bandInside", "targetTitle", "summaryChart",
    "summaryTerm", "summaryLine", "byTitle", "byChart", "byChartLabel", "measureHead",
    "extraHead", "overallLine", "hatch", "specialMeasureHead", "nonCausal",
}
_JUNIOR_STATIC_BINDINGS = {
    "limitText": "limitText",
    "groups": "groups",
    "GROUP_OF_KIND": "GROUP_OF_KIND",
    "GROUP_ORDER": "GROUP_ORDER",
    "nextMove": "nextMove",
    "finalTest": "finalTestCopy",
}
_PANEL_COPY = {
    "stepcard": _STEP_CARD_COPY,
    "page": _PAGE_COPY,
    "learn": _LEARN_COPY,
    "lesson": _LESSON_COPY,
    "core": _CORE_COPY,
    "figures": _FIGURES_COPY,
    "evidence": _EVIDENCE_COPY,
    "decisions": _DECISIONS_COPY,
    "whatif": {"common", "regression"},
    "overview": _OVERVIEW_COPY,
    "eda": {"regression"},
    "junior": {*_JUNIOR_STATIC_BINDINGS, "digestFallback"},
}
_PANEL_EXCLUSIONS = {
    "page": {
        "askQuestions": {"policy"},
        "figureQuestion": {"policy"},
        "languageNames": {"fr"},
        "contents": {"answer_rules"},
        "tasks": {"binary"},
        "activities": {"fit.logistic", "policy.evaluation"},
        "frame": {"training", "development", "sandbox", "afterFinal"},
        "deliverablesOne": {"notebook"},
        "deliverablesFailedOne": {"notebook"},
        "facts": {"rows"},
        "sample": {"firstRows", "look"},
        "automation": {"demo"},
    },
    "stepcard": {
        "brief": {"pending", "fromPdf", "pages"},
    },
    "lesson": {"read": {"curve"}},
    "figures": {
        "after": {
            "azureTitle", "azureLead", "azureFiles", "azureKinds", "azureFamilies", "azureModel",
            "azureTemplate", "azureStatus", "azureMissing", "azureCloud", "azureFilesFold",
            "azureButton", "azureHint", "azureNotSupported", "azureReading", "azureOut",
            "azureDone", "exportPlanLater",
        },
    },
    "evidence": {
        "fits": {"fit.logistic"},
        "reference": {"binary"},
        "purposes": {"validation_policy_selection", "out_of_fold_policy_selection"},
        "purposeWords": {"validation_policy_selection", "out_of_fold_policy_selection"},
        "scheme": {"kfold_stratified"},
        "measures": {"roc_auc", "average_precision"},
        "variants": {"budgetLegacy", "budgetWhy"},
    },
    "decisions": {
        "slotWords": {"policy.evaluation"},
        "decisionNames": {"policy"},
        "artefactNames": {"notebook", "editable", "workbench"},
    },
    "overview": {
        "deliverable": {"notebook", "editable", "workbench"},
        "statusChip": {"edited", "yours"},
        "statusText": {"edited"},
        "journeyLabels": {"policy"},
        "criterion": {"title", "status", "why", "gain", "points", "contradicts"},
    },
    "whatif": {
        "regression": {"ordinal", "extrapolationTerm", "extrapolationRest", "splitLimitsTitle", "splitLimits"},
    },
    "junior": {
        "limitText": {
            "adopted_rule_not_evaluated", "capacity_exceeds_validation", "capacity_assumed_for_exercise",
            "workbench_not_tracked", "delayed_labels_excluded",
        },
        "finalTest": {"sealedNext", "measured"},
    },
}
_PANEL_SUBSECTIONS = {
    ("core", "done"): {"W4"},
    ("evidence", "diag"): {
        "noneDevelopment", "rows", "finalSealed", "finalPending", "afterOpening", "modelTitle",
        "also", "segments", "coefficients", "regression",
    },
    ("evidence", "diag", "rows"): {"out_of_fold", "final_test"},
    ("evidence", "diag", "segments"): {"small"},
    ("evidence", "variants", "card", "tuningParams"): {"alpha", "interactions", "max_depth", "other"},
    ("figures", "whatif"): {
        "calm", "open", "residualTitle", "largestTitle", "largestColumns", "configuration", "noDiagnostics", "byYearMissing",
    },
    ("figures", "diagrams"): {"partition", "folds", "pipeline", "oneSe", "ledger"},
    ("figures", "diagrams", "partition", "methods"): {"quantile_stratified"},
}


_COMPOUND_PANEL_TEMPLATES = {
    ("page", "progress", "step"): (
        ("i", "n", "moment"), "moment", ("with_phase", "without_phase"),
    ),
    ("page", "progress", "stepSr"): (
        ("i", "n", "moment"), "moment", ("with_phase", "without_phase"),
    ),
    ("page", "sinceCount"): (
        ("n", "shown"), ("===", "n", ("number", "1")), ("one", "several"),
    ),
    ("page", "sourceResults"): (
        ("n", "shown"), ("===", "n", ("number", "1")), ("one", "several"),
    ),
    ("page", "staleResult"): (
        ("slot", "reason"), "reason", ("with_reason", "without_reason"),
    ),
    ("page", "ledger", "looks"): (
        ("n", "shown"), ("===", "n", ("number", "1")), ("one", "several"),
    ),
    ("stepcard", "folds", "aria"): (
        ("k", "n", "col", "sealed"), "sealed", ("with_sealed", "without_sealed"),
    ),
    ("stepcard", "summary", "axis"): (
        ("target", "unit", "n"), ("&&", "unit", ("!==", "unit", "target")),
        ("with_unit", "without_unit"),
    ),
    ("stepcard", "trend", "axis"): (
        ("col", "k"), "k", ("with_bins", "without_bins"),
    ),
    ("eda", "regression", "quality", "chipRare"): (
        ("n",), ("===", "n", ("string", "1")), ("one", "several"),
    ),
    ("eda", "regression", "requestQuestion"): (
        ("activity", "column"), ("===", "activity", ("string", "eda.distribution")),
        ("distribution", "mean_by"),
    ),
    ("overview", "checksErrors"): (
        ("n",), ("===", "n", ("number", "1")), ("one", "several"),
    ),
    ("overview", "checksWarnings"): (
        ("n",), ("===", "n", ("number", "1")), ("one", "several"),
    ),
    ("figures", "quality", "concl"): (
        ("changed", "n"), "changed", ("with_changes", "without_changes"),
    ),
    ("figures", "fallbackHeadlines", "discover_data"): (
        ("rows", "dev", "sealed"), "rows", ("with_rows", "without_rows"),
    ),
    ("figures", "diagrams", "folds", "title"): (
        ("ordered",), "ordered", ("ordered", "unordered"),
    ),
    ("core", "refusedTitle"): (
        ("code", "reason"), "reason", ("with_reason", "without_reason"),
    ),
    ("learn", "aboutLine"): (
        ("kind", "id", "label"), "label", ("with_label", "without_label"),
    ),
    ("decisions", "supersededAt"): (
        ("rev",), ("||", ("===", "rev", "null"), ("===", "rev", "undefined")),
        ("without_revision", "with_revision"),
    ),
    ("evidence", "openedAt"): (
        ("rev", "time"), "time", ("with_time", "without_time"),
    ),
    ("evidence", "idLine"): (
        ("rid8", "current"), "current", ("current", "stale"),
    ),
    ("evidence", "sourceStatus"): (
        ("label", "matches"), "matches", ("current", "stale"),
    ),
    ("evidence", "impact"): (
        ("title", "change", "stale", "kept"), "kept", ("with_kept", "without_kept"),
    ),
    ("evidence", "intervalTitle"): (
        ("metric", "level"), "level", ("with_level", "without_level"),
    ),
    ("evidence", "variantKind"): (
        ("kind", "strength", "group"), ("===", "strength", ("string", "weak")),
        ("weaker_penalty", "stronger_penalty"),
    ),
    ("evidence", "variants", "card", "changes", "regularisation"): (
        ("kind", "strength", "group", "name"), ("===", "strength", ("string", "weak")),
        ("weaker_penalty", "stronger_penalty"),
    ),
    ("evidence", "variantDifference"): (
        ("metric", "rule"), "rule", ("with_rule", "without_rule"),
    ),
    ("evidence", "variantModels"): (
        ("metric", "rule"), "rule", ("with_rule", "without_rule"),
    ),
    ("junior", "finalTest", "sealed"): (
        ("rows", "method"), ("lookup", "METHOD", "method"),
        ("quantile_stratified", "without_method"),
    ),
}
_OPERATORS = {
    "AmpersandAmpersandToken": "&&", "ExclamationEqualsEqualsToken": "!==", "EqualsEqualsEqualsToken": "===",
    "BarBarToken": "||",
}


def _ungroup(node):
    while node["kind"] == "group":
        node = node["inner"]
    return node


def _condition(node, label):
    node = _ungroup(node)
    if node["kind"] == "reference":
        return node["name"]
    if node["kind"] == "string":
        return "string", node["value"]
    if node["kind"] == "number":
        return "number", node["value"]
    if node.get("type") == "NullKeyword":
        return "null"
    if node.get("type") == "ElementAccessExpression":
        target, index = node["children"]
        return "lookup", _condition(target, label), _condition(index, label)
    if node.get("type") == "BinaryExpression":
        left, operator, right = node["children"]
        name = _OPERATORS.get(operator.get("type"))
        if name is not None:
            return name, _condition(left, label), _condition(right, label)
    raise ValueError(f"Unmapped compound {label} condition.")


def read_compound_panel_template(path, node, *, method_words=None):
    """Compile the two text variants from one verified conditional AST."""
    parameters, condition, variants = _COMPOUND_PANEL_TEMPLATES[path]
    label = {
        "stepcard": "Step Card", "eda": "EDA", "decisions": "Decision history",
        "evidence": "evidence", "junior": "sealed final test",
    }.get(path[0], "panel")
    if node["kind"] != "function" or tuple(node["parameters"]) != parameters:
        raise ValueError(f"Unmapped compound {label} template signature.")

    def text(node, branch, *, conditional_allowed=True):
        node = _ungroup(node)
        kind = node["kind"]
        if kind in ("string", "text"):
            return node["value"].replace("{", "{{").replace("}", "}}")
        if kind == "reference" and node["name"] in parameters:
            return "{" + node["name"] + "}"
        if kind == "template":
            return "".join(text(part, branch, conditional_allowed=conditional_allowed)
                           for part in node["parts"])
        if kind == "slot":
            syntax = node["syntax"]
            if (method_words is not None and syntax.get("type") == "ElementAccessExpression"
                    and _condition(syntax, label) == condition):
                lookups.append(1)
                return method_words.replace("{", "{{").replace("}", "}}")
            return text(syntax, branch, conditional_allowed=conditional_allowed)
        if node.get("type") == "BinaryExpression":
            left, operator, right = node["children"]
            if operator.get("type") == "PlusToken":
                return (
                    text(left, branch, conditional_allowed=conditional_allowed)
                    + text(right, branch, conditional_allowed=conditional_allowed)
                )
        if kind == "conditional" and conditional_allowed and _condition(node["condition"], label) == condition:
            visited.append(1)
            return text(node[branch], branch, conditional_allowed=False)
        raise ValueError(f"Unmapped compound {label} template expression.")

    outputs = {}
    body = _ungroup(node["body"])
    for branch, variant in zip(("yes", "no"), variants, strict=True):
        visited = []
        lookups = []
        outputs[variant] = ([text(item, branch) for item in body["items"]]
                            if body["kind"] == "array" else text(body, branch))
        if len(visited) != 1:
            raise ValueError(f"Unmapped compound {label} conditional branch.")
        if len(lookups) != (method_words is not None and branch == "yes"):
            raise ValueError(f"Unmapped compound {label} text lookup.")
    return {"parameters": list(parameters), "variants": outputs}


_EDA_COMMON_COPY = {
    "eyebrows", "requestEyebrow", "bannerWhy", "otherLabel", "targetOf", "stats", "statTerms",
    "zeroLabel", "zeroRows", "zeroFinding", "logAxis", "linearAxis", "logWhy", "missingLabel",
    "specialsChart", "roles", "corr", "explorationTitle", "qualityTitle", "sealedRows", "noFinalTest",
    "intervalHead", "intervalLegend", "answers", "signalTitle", "signalR2", "signalChart", "level",
    "signalExcluded", "leakTitle", "availabilityWords", "noDecision", "leakExcluded", "leakKept",
    "leakUndecided", "bannerLead", "bannerText", "rowsSeen", "train", "validation", "development",
    "validationModels", "loading", "loadError", "loadErrorDetail", "retry", "updating", "empty",
    "stale", "chipLabel", "specialTitle", "specialTable", "columnHead", "codeHead", "meaningHead",
    "rowsHead", "shareHead", "groupHead", "smallHead", "countsSummary", "other", "small", "rows",
    "overall", "distributionTitle", "distributionChart", "groupsChart", "numericLine", "specialsLine",
    "distributionHatch", "requestTitle", "variable", "chart", "run", "working", "showIt",
    "notAvailable", "notAtPrediction", "nothingToRequest", "recorded", "distribution",
    "distributionOnTrain", "signalLegend", "leakLine", "noLeak", "together", "notAtPredictionHint",
}
_EDA_CV_COPY = {
    "eyebrows", "targetOf", "explorationTitle", "bannerLead", "validationModels", "run",
    "distributionOnTrain", "requestQuestion",
}
_EDA_EYEBROWS = {
    "targetSummary", "special", "meanBy", "signal", "correlation", "distribution",
}
_EDA_DATA_COPY = {
    "eyebrow", "structural", "oneRowIs", "notStated", "developmentRows", "allRowsLabel",
    "columnsLabel", "finalTestLabel", "sealedWord", "targetLead", "targetLater", "sealed",
    "missingCell", "excludedTitle", "excludedLegend", "dictionaryTitle", "dictionaryCaption",
    "columns", "examples", "special", "rows", "values", "types", "availability", "yourDecision",
    "notDocumented", "factStatus", "target", "loading", "loadError",
}
_EDA_QUALITY_COPY = {
    "eyebrow", "chipMissing", "chipDuplicates", "chipRare", "chipNoMissing", "chipNoRepeat", "chipNoRare",
    "chipOutside", "chipInRange", "read", "missingSome", "together", "duplicatesSome", "rareSome",
    "rareMore", "rangesTitle", "rangesCaption", "lowest", "highest", "outside", "noneOutside",
    "outsideCounts",
}
_EDA_TARGET_COPY = {
    "looksLead", "looksText", "bandHead", "bandLegend", "leakQuestion", "oneMoreLook",
}


def _eda_selected(node: dict, fields: set[str]) -> dict:
    if node["kind"] != "object":
        raise ValueError("Unmapped EDA copy object.")
    entries = [entry for entry in node["entries"] if entry.get("key") in fields]
    result = {entry["key"]: entry["value"] for entry in entries}
    if len(result) != len(entries):
        raise ValueError("Duplicate selected EDA copy field.")
    return result


def _eda_object(fields: dict) -> dict:
    return {"kind": "object", "entries": [{"key": key, "value": value} for key, value in fields.items()]}


def _eda_reference(node: dict, name: str) -> bool:
    return node["kind"] == "reference" and node["name"] == name


def _eda_string(node: dict, text: str) -> bool:
    return node["kind"] == "string" and node["value"] == text


def _eda_call_arguments(node: dict, name: str) -> list[dict]:
    if node.get("type") == "CallExpression":
        function, *arguments = node["children"]
        if _eda_reference(function, name):
            return arguments
    return []


def _eda_factory_body(bindings: dict, name: str, argument: str) -> dict:
    factory = bindings[name]
    if factory["kind"] != "function" or factory["parameters"] != [argument]:
        raise ValueError(f"Unmapped EDA {name} copy factory.")
    body = factory["body"]
    if body["kind"] == "group":
        body = body["inner"]
    return body


def _eda_target_phrase(node: dict) -> dict:
    if node["kind"] != "template":
        raise ValueError("Unmapped EDA target wording.")
    parts = []
    for part in node["parts"]:
        if part["kind"] == "text":
            parts.append(part["value"])
        elif part["kind"] == "slot" and _eda_reference(part["syntax"], "word"):
            parts.append("target")
        else:
            raise ValueError("Unmapped EDA target wording.")
    return {"kind": "string", "value": "".join(parts)}


def _eda_data_copy(bindings: dict) -> dict:
    fields = _eda_selected(_eda_factory_body(bindings, "data", "task"), _EDA_DATA_COPY)
    for key in ("structural", "targetLater"):
        if key not in fields:
            continue
        variant = fields[key]
        if (variant["kind"] != "conditional"
                or variant["condition"].get("type") != "BinaryExpression"):
            raise ValueError("Unmapped EDA regression text condition.")
        task, operator, regression = variant["condition"]["children"]
        if (not _eda_reference(task, "task") or operator.get("type") != "EqualsEqualsEqualsToken"
                or not _eda_string(regression, "regression")):
            raise ValueError("Unmapped EDA regression text condition.")
        fields[key] = variant["yes"]
    if "availability" in fields:
        if not _eda_reference(fields["availability"], "AVAILABILITY"):
            raise ValueError("Unmapped EDA data availability copy.")
        fields["availability"] = bindings["AVAILABILITY"]
    return _eda_object(fields)


def _eda_named_copy(bindings: dict) -> dict:
    named = _eda_selected(_eda_factory_body(bindings, "named", "word"), _EDA_TARGET_COPY | {"quality"})
    arguments = _eda_call_arguments(named.pop("quality"), "quality")
    if len(arguments) != 1 or not _eda_reference(arguments[0], "word"):
        raise ValueError("Unmapped EDA quality copy composition.")
    quality = _eda_selected(_eda_factory_body(bindings, "quality", "word"), _EDA_QUALITY_COPY)
    if "eyebrow" in quality:
        quality["eyebrow"] = _eda_target_phrase(quality["eyebrow"])
    return {"quality": _eda_object(quality), **{key: _eda_target_phrase(value) for key, value in named.items()}}


def _eda_cv_copy(common: dict, cv: dict) -> dict:
    if cv["kind"] != "object":
        raise ValueError("Unmapped EDA CV copy object.")
    spreads = [entry["spread"] for entry in cv["entries"] if "spread" in entry]
    if (len(spreads) != 1 or "spread" not in cv["entries"][0]
            or spreads[0].get("type") != "PropertyAccessExpression"):
        raise ValueError("Unmapped EDA CV copy composition.")
    base, member = spreads[0]["children"]
    if not _eda_reference(base, "common") or not _eda_reference(member, "cv"):
        raise ValueError("Unmapped EDA CV copy composition.")
    shared_cv = _eda_selected(common, {"cv"})["cv"]
    return _eda_selected(shared_cv, _EDA_CV_COPY) | _eda_selected(cv, _EDA_CV_COPY)


def compose_eda_regression(node: dict, bindings: dict, direct_fields: set[str]) -> list[dict]:
    """Apply the pinned regression spread order and its effective CV overlay."""
    direct = _eda_selected(node, direct_fields)
    spreads = [entry["spread"] for entry in node["entries"] if "spread" in entry]
    if not any(_eda_reference(spread, "common") or _eda_call_arguments(spread, "named") for spread in spreads):
        return _eda_object(direct)["entries"]
    if len(spreads) != 2 or not _eda_reference(spreads[0], "common"):
        raise ValueError("Unmapped EDA regression copy spreads.")
    named_arguments = _eda_call_arguments(spreads[1], "named")
    if len(named_arguments) != 1 or not _eda_string(named_arguments[0], "target"):
        raise ValueError("Unmapped EDA regression target copy.")
    if not all("spread" in entry for entry in node["entries"][:2]):
        raise ValueError("Unmapped EDA regression copy order.")
    reviewed = _eda_selected(node, {"data", "cv"})
    data_arguments = _eda_call_arguments(reviewed["data"], "data")
    if len(data_arguments) != 1 or not _eda_string(data_arguments[0], "regression"):
        raise ValueError("Unmapped EDA regression data-card copy.")

    common = bindings["common"]
    base = _eda_selected(common, _EDA_COMMON_COPY) | _eda_named_copy(bindings) | direct
    if "availabilityWords" in base:
        if not _eda_reference(base["availabilityWords"], "AVAILABILITY"):
            raise ValueError("Unmapped EDA availability words.")
        base["availabilityWords"] = bindings["AVAILABILITY"]
    cv = _eda_cv_copy(common, reviewed["cv"])
    base_eyebrows = base.pop("eyebrows", _eda_object({}))
    cv_eyebrows = cv.pop("eyebrows", _eda_object({}))
    eyebrows = _eda_selected(base_eyebrows, _EDA_EYEBROWS) | _eda_selected(cv_eyebrows, _EDA_EYEBROWS)
    fields = base | cv | {"eyebrows": _eda_object(eyebrows), "data": _eda_data_copy(bindings)}
    return _eda_object(fields)["entries"]


def _panel_template_text(node, parameters, *, regression_metric=False):
    node = _ungroup(node)
    kind = node["kind"]
    if kind in {"text", "string"}:
        return node["value"].replace("{", "{{").replace("}", "}}")
    if kind == "template":
        return "".join(_panel_template_text(part, parameters, regression_metric=regression_metric)
                       for part in node["parts"])
    if kind == "slot":
        expression = node["syntax"]
        if expression["kind"] == "reference" and expression["name"] in parameters:
            return "{" + expression["name"] + "}"
        if (regression_metric and expression["kind"] == "conditional"
                and _condition(expression["condition"], "EDA") == ("===", "metric", ("string", "AUC"))):
            return _panel_template_text(expression["no"], parameters)
        raise ValueError("Unmapped panel template expression.")
    if node.get("type") == "BinaryExpression":
        left, operator, right = node["children"]
        if operator.get("type") == "PlusToken":
            return _panel_template_text(left, parameters) + _panel_template_text(right, parameters)
    raise ValueError("Unmapped panel template syntax.")


def _panel_template_segment(node, parameters, *, regression_metric=False):
    node = _ungroup(node)
    if node["kind"] == "reference" and node["name"] in parameters:
        return {"parameter": node["name"]}
    return _panel_template_text(node, parameters, regression_metric=regression_metric)


def _decision_history_choice(node: dict, condition: tuple) -> tuple[dict, dict]:
    node = _ungroup(node)
    if node["kind"] != "conditional" or _condition(node["condition"], "Decision history") != condition:
        raise ValueError("Unmapped Decision history condition.")
    return node["yes"], node["no"]


def _decision_history_labels(node: dict, parameter: str, choices: tuple[str, ...]) -> tuple[dict, dict]:
    labels = {}
    for choice in choices:
        option, node = _decision_history_choice(node, ("===", parameter, ("string", choice)))
        labels[choice] = _panel_template_text(option, [])
    return labels, node


def read_decision_history_copy(key: str, node: dict) -> dict:
    """Keep the original history labels and separate the display branches."""
    parameters = {"basis": ["basis", "scope"], "channelWords": ["channel"],
                  "proposalStatus": ["status", "reason"]}[key]
    if node["kind"] != "function" or node["parameters"] != parameters:
        raise ValueError("Unmapped Decision history label parameters.")
    body = _ungroup(node["body"])
    if key == "basis":
        delegated, personal = _decision_history_choice(body, ("===", "basis", ("string", "delegated_default")))
        scopes, default = _decision_history_labels(delegated, "scope", ("standing", "this_decision"))
        labels, other = _decision_history_labels(personal, "basis", ("explicit",))
        if other["kind"] != "reference" or other["name"] != "basis":
            raise ValueError("Unmapped Decision history basis fallback.")
        return {"parameters": parameters, "variants": {
            **scopes, "delegated": _panel_template_text(default, []), **labels, "other": "{basis}",
        }}
    if key == "channelWords":
        labels, other = _decision_history_labels(body, "channel", ("webview", "chat", "choice"))
        if other["kind"] != "reference" or other["name"] != "channel":
            raise ValueError("Unmapped Decision history channel fallback.")
        return {"parameters": parameters, "variants": labels, "fallback": "{channel}"}

    error = "Unmapped Decision history proposal status wording."
    if body["kind"] != "template" or len(body["parts"]) != 5 or body["parts"][3]["kind"] != "slot":
        raise ValueError(error)
    prefix, status, separator, reason, suffix = body["parts"]
    known, missing = _decision_history_choice(reason["syntax"], ("&&", "reason", ("!==", "reason", "status")))
    if known.get("type") != "BinaryExpression":
        raise ValueError(error)
    lead, operator, words = known["children"]
    if (operator.get("type") != "PlusToken" or words.get("source") != "String(reason).replace(/_/g, ' ')"
            or missing["kind"] != "string" or missing["value"]):
        raise ValueError(error)
    base = "".join(_panel_template_text(part, parameters) for part in (prefix, status, separator))
    end = _panel_template_text(suffix, parameters)
    return {"parameters": ["status", "reason_words"], "variants": {
        "with_reason": base + _panel_template_text(lead, []) + "{reason_words}" + end,
        "status_only": base + end,
    }}


def read_lesson_interval_conclusion(node: dict) -> dict:
    """Preserve the cited value segment and the exact side-specific suffix."""
    parameters = ["label", "v", "side"]
    error = "Unmapped lesson interval conclusion."
    if node["kind"] != "function" or node["parameters"] != parameters:
        raise ValueError(error)
    body = _ungroup(node["body"])
    if body["kind"] != "array" or len(body["items"]) != 4:
        raise ValueError(error)
    label, separator, value, final = body["items"]
    prefix = [_panel_template_segment(item, parameters) for item in (label, separator, value)]
    if prefix != [{"parameter": "label"}, ": ", {"parameter": "v"}]:
        raise ValueError(error)

    final = _ungroup(final)
    if final.get("type") != "BinaryExpression":
        raise ValueError(error)
    lookup, operator, fallback = final["children"]
    lookup = _ungroup(lookup)
    if (operator.get("type") != "BarBarToken" or lookup.get("type") != "ElementAccessExpression"
            or fallback["kind"] != "string"):
        raise ValueError(error)
    alternatives, selector = map(_ungroup, lookup["children"])
    if (alternatives["kind"] != "object" or selector["kind"] != "reference"
            or selector["name"] != "side"):
        raise ValueError(error)
    options = alternatives["entries"]
    if (len(options) != 4 or {entry.get("key") for entry in options} != {"above", "below", "across", "none"}
            or any(entry["value"]["kind"] != "string" for entry in options)):
        raise ValueError(error)

    otherwise = _panel_template_segment(fallback, parameters)
    return {
        "parameters": parameters,
        "selector": "side",
        "variants": {
            entry["key"]: [*prefix, _panel_template_segment(entry["value"], parameters) or otherwise]
            for entry in options
        },
        "fallback": [*prefix, otherwise],
    }


def read_seeded_panel_caption(node: dict) -> dict:
    """Port the seeded preview caption and verify its original row-unit fallback."""
    parameters = ["n", "total", "unit"]
    if node["kind"] != "function" or node["parameters"] != parameters:
        raise ValueError("Unmapped Data drawer sample caption parameters.")
    template = _ungroup(node["body"])
    if template["kind"] != "template":
        raise ValueError("Unmapped Data drawer sample caption body.")
    parts = []
    fallbacks = 0
    for part in template["parts"]:
        expression = part.get("syntax", {})
        if expression.get("type") == "BinaryExpression":
            left, operator, right = expression["children"]
            if (not _eda_reference(left, "unit") or operator.get("type") != "BarBarToken"
                    or not _eda_string(right, "rows")):
                raise ValueError("Unmapped Data drawer sample caption fallback.")
            part = {**part, "syntax": left}
            fallbacks += 1
        parts.append(part)
    fields = read_binding_fields(_JOURNEY_MODULE.read_bytes(), "panel_sample_caption_fields")
    expected = {
        ast.dump(ast.parse(expression, mode="eval").body): name
        for expression, name in (("n", "n"), ("total", "total"), ("unit or 'rows'", "unit"))
    }
    if fallbacks != 1 or fields != expected:
        raise ValueError("Unmapped Data drawer sample caption binding.")
    return {
        "parameters": parameters,
        "template": _panel_template_text({**template, "parts": parts}, parameters),
    }


def read_final_test_choice(node: dict) -> str:
    """Select the legacy prerequisite used when the task is regression."""
    if node["kind"] != "function" or node["parameters"] != ["task"]:
        raise ValueError("Unmapped final-test choice parameters.")
    body = _ungroup(node["body"])
    if (body["kind"] != "conditional"
            or _condition(body["condition"], "final-test choice") != ("===", "task", ("string", "regression"))
            or body["yes"]["kind"] != "string" or body["no"]["kind"] != "string"):
        raise ValueError("Unmapped final-test choice condition.")
    return body["yes"]["value"]


def read_sealed_final_test(node: dict, methods: dict) -> dict:
    """Resolve the retained quantile method from the pinned copy, without evaluating JavaScript."""
    if methods["kind"] != "object":
        raise ValueError("Unmapped sealed final-test method copy.")
    values = [entry["value"] for entry in methods["entries"] if entry.get("key") == "quantile_stratified"]
    if len(values) != 1 or values[0]["kind"] != "string" or not values[0]["value"]:
        raise ValueError("Unmapped sealed final-test quantile method.")
    return read_compound_panel_template(
        ("junior", "finalTest", "sealed"), node, method_words=values[0]["value"],
    )


def read_evidence_exposure(node: dict) -> dict[str, str]:
    """Check the old exposure field order and separator against its Track binding."""
    parameters = ["purpose", "partition", "rows"]
    if node["kind"] != "function" or node["parameters"] != parameters:
        raise ValueError("Unmapped evidence exposure fields.")
    body = _ungroup(node["body"])
    match = re.fullmatch(r"\[purpose, partition, rows\]\.filter\(Boolean\)\.join\('([^']+)'\)", body.get("source", ""))
    if body.get("type") != "CallExpression" or match is None:
        raise ValueError("Unmapped evidence exposure layout.")
    return {"separator": match[1]}


def read_evidence_features(node: dict) -> dict:
    """Check the original list condition and the exact feature-label composition."""
    error = "Unmapped evidence feature count."
    if node["kind"] != "function" or node["parameters"] != ["count", "excluded"]:
        raise ValueError(error)
    body = _ungroup(node["body"])
    if body["kind"] != "conditional" or body["condition"].get("source") != "excluded.length":
        raise ValueError(error)
    selected = _ungroup(body["yes"])
    if selected["kind"] != "template":
        raise ValueError(error)
    fields = read_binding_fields(_JOURNEY_MODULE.read_bytes(), "evidence_feature_count_fields")
    excluded = fields[ast.dump(ast.parse('\", \".join(excluded)', mode="eval").body)]
    parts = [
        {**part, "syntax": {"kind": "reference", "name": excluded}}
        if part.get("expression") == "excluded.join(', ')" else part
        for part in selected["parts"]
    ]
    parameters = ["count", excluded]
    with_exclusions = _panel_template_text({**selected, "parts": parts}, parameters)
    without_exclusions = _panel_template_text(body["no"], parameters)
    if with_exclusions.count("{" + excluded + "}") != 1 or without_exclusions != "{count}":
        raise ValueError(error)
    return {"parameters": parameters, "variants": {
        "with_exclusions": with_exclusions, "without_exclusions": without_exclusions,
    }}


def read_development_variant_kind(node: dict) -> dict:
    """Retain the old penalty, dropped-group, and fallback sentences."""
    error = "Unmapped development evidence variant kind."
    if node["kind"] != "function" or node["parameters"] != ["kind", "strength", "group"]:
        raise ValueError(error)

    def choose(branch, kind):
        branch = _ungroup(branch)
        if (branch["kind"] != "conditional"
                or _condition(branch["condition"], "development evidence") != ("===", "kind", ("string", kind))):
            raise ValueError(error)
        return branch["yes"], branch["no"]

    regularised, remaining = choose(node["body"], "regularisation")
    dropped, fallback = choose(remaining, "drop_group")
    result = read_compound_panel_template(("evidence", "variantKind"), {**node, "body": regularised})
    result["variants"]["without_group"] = _panel_template_text(dropped, ["group"])
    result["variants"]["other"] = _panel_template_text(fallback, [])
    return result


def read_variant_card_changes(path: tuple[str, ...], node: dict) -> dict:
    """Read each legacy variant card description after checking its condition."""
    parameters = ["kind", "strength", "group", "name"]
    if node["kind"] != "function" or node["parameters"] != parameters:
        raise ValueError("Unmapped variant card parameters.")

    def choose(expression: dict, kind: str) -> tuple[dict, dict]:
        expression = _ungroup(expression)
        expected = ("===", "kind", ("string", kind))
        if expression["kind"] != "conditional" or _condition(expression["condition"], "variant card") != expected:
            raise ValueError("Unmapped variant card kind condition.")
        return expression["yes"], expression["no"]

    regularised, remaining = choose(node["body"], "regularisation")
    description = read_compound_panel_template((*path, "regularisation"), {**node, "body": regularised})
    for kind, key in (("drop_group", "without_group"), ("tuned", "tuned"), ("family", "family")):
        choice, remaining = choose(remaining, kind)
        description["variants"][key] = _panel_template_text(choice, parameters)
    description["variants"]["other"] = _panel_template_text(remaining, parameters)
    return description


def read_regression_variant_heading(path: tuple[str, ...], node: dict) -> dict:
    """Select the heading for a regression comparison, whose rule is null."""
    template = read_compound_panel_template(path, node)["variants"]["without_rule"]
    if "{rule}" in template:
        raise ValueError("Unmapped development evidence regression heading.")
    return {"parameters": ["metric"], "template": template}


def read_junior_panel_words(bindings: dict) -> dict:
    """Select the reachable regression passages from the panel's own formatters."""
    located = {}

    def index(node):
        if isinstance(node, dict):
            if node.get("kind") in {"template", "string", "object"}:
                where = node["at"]
                located[where["line"], where["column"]] = node
            for child in node.values():
                index(child)
        elif isinstance(node, list):
            for child in node:
                index(child)

    for node in bindings.values():
        index(node)

    def literal(line, column):
        node = located[line, column]
        if node["kind"] != "string":
            raise ValueError("Unmapped junior panel literal.")
        return node["value"]

    def labels(node, excluded=()):
        return {
            member["key"]: member["value"]["value"] for member in node["entries"]
            if member["key"] not in excluded
        }

    def passage(line, source_column, **fields):
        node = located[line, source_column]
        if node["kind"] != "template":
            raise ValueError("Unmapped junior panel template.")
        parts = []
        parameters = []
        replacements = {expression: name for name, expression in fields.items()}
        for part in node["parts"]:
            if part["kind"] == "text":
                parts.append(_panel_template_text(part, ()))
                continue
            name = replacements.pop(part["expression"])
            if name != "scoring_only":
                parameters.append(name)
                parts.append("{" + name + "}")
        if replacements:
            raise ValueError("Unmapped junior panel binding.")
        return {"template": "".join(parts), "parameters": parameters}

    decisions = _ungroup(bindings["decisionName"]["body"])["children"][0]
    if decisions.get("type") != "ElementAccessExpression":
        raise ValueError("Unmapped junior panel Decision names.")

    digest = {
        "activities": labels(bindings["ACTIVITY"], {
            "eda.target_rate", "eda.rate_by", "fit.logistic", "policy.evaluate",
        }),
        "activity_fallback": literal(455, 97),
        "proposed": passage(465, 31, decision="cap(name)"),
        "confirmed": passage(467, 65, decision="name"),
        "delegated": passage(467, 11, decision="cap(name)"),
        "withdrawn": passage(468, 32, decision="name"),
        "hold_quote": passage(460, 44, words="note.userWords"),
        "hold_recorded": passage(469, 36, decision="name", condition="words || ' a condition of yours'"),
        "hold_default": literal(469, 72),
        "hold_resolved": passage(472, 11, decision="name"),
        "hold_resolved_words": passage(471, 11, decision="name", hold_words="words",
                                       resolution_words="note.resolutionWords"),
        "column_suffix": passage(462, 31, column="item.column"),
        "interruption_acknowledged": literal(477, 48),
    }
    for key, line, column in (
        ("result_added", 473, 35), ("result_replaced", 474, 38),
        ("run_failed", 475, 33), ("run_interrupted", 476, 38),
    ):
        digest[key] = passage(line, column, activity="activity(act, task)", column_suffix="col")

    return {
        "decisionName": labels(_ungroup(decisions["children"][0]), {"policy"}),
        "changedName": labels(bindings["SLOTS"], {"policy.evaluation", "fit.logistic"}),
        "modelName": {
            "known": labels(bindings["MODEL_NAMES"], {"fit.logistic"}),
            "baseline": literal(81, 27),
            "variant": passage(82, 28, description="variantShort(slot)"),
            "fallback": passage(83, 30, model=r"str(slot).replace(/^fit\./, '').replace(/_/g, ' ')"),
            "short": {
                "ridge": literal(73, 36), "ebm": literal(74, 44), "hgb": literal(74, 56),
                "weaker": literal(75, 69), "stronger": literal(75, 88),
                "without_group": passage(76, 41, group="str(v.group)"),
                "label": passage(79, 54, description="variantShort(slot)"),
            },
        },
        "limitFallback": passage(427, 31, label="cap(String(id || '').replace(/_/g, ' '))"),
        "digestText": digest,
        "value": {
            "feature_availability": {
                "available": passage(287, 24, count="g.available.length"),
                "uncertain_kept": passage(288, 46, count="g.uncertainIn.length",
                                          columns="g.uncertainIn.join(', ')"),
                "uncertain_excluded": passage(289, 47, count="g.uncertainOut.length",
                                              columns="g.uncertainOut.join(', ')"),
                "excluded": passage(290, 20, count="g.excluded.length",
                                    suffix="g.excluded.length ? ` (${g.excluded.join(', ')})` : ''"),
                "excluded_columns": passage(290, 72, columns="g.excluded.join(', ')"),
                "separator": literal(291, 27),
            },
            "division": {"folds": passage(261, 14, folds="v.folds")},
            "measure": {"mae": literal(211, 19), "rmse": literal(211, 58)},
            "criterion": passage(226, 14, percent="Math.round(100 * v.min_share)"),
            "preprocessing": {
                "indicator": literal(239, 46), "no_indicator": literal(239, 88),
                "indicator_columns": passage(237, 35, columns="flagged.join(', ')"),
                "rare_categories": passage(244, 34, column="c", minimum="v.rare_category_min_rows[c]"),
                "rare_categories_default": passage(245, 53, minimum="v.rare_category_min_rows"),
                "capped": passage(247, 30, columns="caps.join(', ')"), "no_capping": literal(247, 77),
                "log_scaled": passage(249, 30, columns="logs.join(', ')"), "no_log_scale": literal(249, 67),
                "data_contingent": passage(251, 32, preparation="text"),
                "separator": literal(250, 33),
            },
            "variant": {
                "families": labels(bindings["FAMILY_WORDS"]),
                "weaker": literal(181, 69), "stronger": literal(181, 100), "tuned": literal(183, 36),
                "without_group": passage(182, 41, group="str(v.group)"),
                "compare": passage(197, 18, variant="one"),
                "joined": passage(194, 62, earlier="words.slice(0, -1).join(', ')",
                                  last="words[words.length - 1]"),
            },
            "final_test": passage(204, 12, model="modelName(v.model, task)",
                                  scoring_only="r ? ` (${r.toLowerCase()})` : ''"),
            "model_choice": passage(300, 91, model="modelName(raw, task)"),
            "conclusion": labels(bindings["VERDICTS"], {"adopt_policy"}),
            "conclusion_separator": literal(306, 53),
        },
    }


_PANEL_REFERENCE_PATHS = {
    "page": (("sample", "look"), ("howIntro",), ("footer",), ("deliverablesBody",), ("deliverablesFailed",)),
    "eda": (("cv", "hint"),),
    "lesson": (("read", "curve"),),
}


def _panel_reference_node(root: dict, path: tuple[str, ...]) -> dict | None:
    node = root
    for key in path:
        if node["kind"] != "object":
            raise ValueError("Unmapped legacy panel reference path.")
        node = next((entry["value"] for entry in node["entries"] if entry.get("key") == key), None)
        if node is None:
            return None
    return node


def read_path_summary_copy(node: dict) -> dict:
    """Read the optional look count and opening clauses in the old Path recap."""
    parameters = ["steps", "own", "looks", "openings"]
    error = "Unmapped panel Path recap."
    if node["kind"] != "function" or node["parameters"] != parameters:
        raise ValueError(error)
    body = _ungroup(node["body"])
    if body["kind"] != "template":
        raise ValueError(error)
    conditional = {index: part["syntax"] for index, part in enumerate(body["parts"])
                   if part["kind"] == "slot" and part["syntax"]["kind"] == "conditional"}
    if len(conditional) != 2:
        raise ValueError(error)
    (look_index, look), (opening_index, opening) = conditional.items()
    if (_condition(look["condition"], "panel Path recap") != ("===", "looks", "null")
            or _condition(opening["condition"], "panel Path recap") != ("===", "openings", "null")
            or opening["no"]["kind"] != "conditional"
            or _condition(opening["no"]["condition"], "panel Path recap") != ("===", "openings", ("number", "1"))):
        raise ValueError(error)
    look_options = {"without_looks": look["yes"], "with_looks": look["no"]}
    opening_options = {"without_openings": opening["yes"], "opened_once": opening["no"]["yes"],
                       "not_opened": opening["no"]["no"]}
    variants = {}
    for look_name, look_part in look_options.items():
        for opening_name, opening_part in opening_options.items():
            parts = list(body["parts"])
            parts[look_index], parts[opening_index] = look_part, opening_part
            variants[f"{look_name}_{opening_name}"] = _panel_template_text({**body, "parts": parts}, parameters)
    return {"parameters": parameters, "variants": variants}


def read_panel_copy(source: Source, *, include_reference_copy: bool = False) -> dict:
    """Port the selected panel copy and templates driven by plain parameters."""
    name = PurePosixPath(source.path).stem
    catalog = read_english_javascript(source)
    namespace, = [entry["value"] for entry in catalog["exports"] if entry["name"] == name]
    excluded_members = _PANEL_EXCLUSIONS.get(name, {})
    bindings = {binding["name"]: binding["value"] for binding in catalog["bindings"]}

    def convert(node: dict, path: tuple[str, ...], excluded=frozenset()):
        qualified = (name, *path)
        if qualified == ("page", "journey"):
            return read_path_summary_copy(node)
        if qualified == ("evidence", "exposure"):
            return read_evidence_exposure(node)
        if qualified == ("evidence", "features"):
            return read_evidence_features(node)
        if name == "decisions" and len(path) == 1:
            if path[0] in {"basis", "channelWords", "proposalStatus"}:
                return read_decision_history_copy(path[0], node)
            if path[0] == "decisionNames":
                if node["kind"] != "function" or node["parameters"] != ["task"] or _ungroup(node["body"])["kind"] != "object":
                    raise ValueError("Unmapped Decision history names.")
                node = _ungroup(node["body"])
        if qualified == ("lesson", "concl", "zero"):
            return read_lesson_interval_conclusion(node)
        if qualified == ("evidence", "beforeItem", "choice"):
            return read_final_test_choice(node)
        if qualified == ("evidence", "variants", "card", "changes"):
            return read_variant_card_changes(qualified, node)
        if qualified == ("evidence", "variantKind"):
            return read_development_variant_kind(node)
        if qualified in (("evidence", "variantDifference"), ("evidence", "variantModels")):
            return read_regression_variant_heading(qualified, node)
        if qualified == ("junior", "finalTest", "sealed"):
            return read_sealed_final_test(node, bindings["METHOD"])
        if qualified in _COMPOUND_PANEL_TEMPLATES:
            return read_compound_panel_template(qualified, node)
        if qualified == ("page", "sample", "caption"):
            return read_seeded_panel_caption(node)
        if qualified == ("page", "frame", "sample"):
            if node["kind"] != "string" or node["value"].count("eight rows") != 1:
                raise ValueError("Unmapped Data drawer sample frame count.")
            return {
                "parameters": ["sample_rows_in_words"],
                "template": node["value"].replace("eight rows", "{sample_rows_in_words} rows"),
            }
        if name == "junior" and len(path) == 1 and path[0] in _JUNIOR_STATIC_BINDINGS:
            reference = _JUNIOR_STATIC_BINDINGS[path[0]]
            if node["kind"] != "reference" or node["name"] != reference:
                raise ValueError("Unmapped junior panel source reference.")
            node = bindings[reference]
        kind = node["kind"]
        if kind == "string":
            return node["value"]
        if kind == "array":
            return [convert(item, (*path, str(index))) for index, item in enumerate(node["items"])]
        if kind == "object":
            members = node["entries"]
            selected = _PANEL_SUBSECTIONS.get(qualified)
            if selected is not None:
                members = [entry for entry in members if entry.get("key") in selected]
            if name == "eda" and path == ("regression",):
                members = compose_eda_regression(node, bindings, _EDA_REGRESSION_COPY)
            if name == "junior" and path == ("nextMove",):
                members = [entry for entry in members if entry.get("key") == "engineLabel"]
            if qualified == ("page", "automation", "hover"):
                excluded = {"full_demo"}
            return {
                entry["key"]: convert(entry["value"], (*path, entry["key"]))
                for entry in members if entry["key"] not in excluded
            }
        if kind == "function":
            parameters = node["parameters"]
            body = _ungroup(node["body"])
            if body["kind"] == "array":
                regression_metric = qualified == ("eda", "regression", "leakLine")
                return {
                    "parameters": parameters,
                    "segments": [_panel_template_segment(item, parameters, regression_metric=regression_metric)
                                 for item in body["items"]],
                }
            return {"template": _panel_template_text(body, parameters), "parameters": parameters}
        raise ValueError("Unmapped panel template syntax.")

    copy = {
        entry["key"]: convert(entry["value"], (entry["key"],), excluded_members.get(entry["key"], ()))
        for entry in namespace["entries"] if entry.get("key") in _PANEL_COPY[name]
    }
    if name == "evidence" and "variants" in copy:
        variants, = [entry["value"] for entry in namespace["entries"] if entry.get("key") == "variants"]
        for entry in variants["entries"]:
            if entry.get("key") == "budgetWhy":
                copy["legacy_budget_note"] = convert(entry["value"], ("legacy_budget_note",))
    if name == "junior" and any(entry.get("key") == "digestText" for entry in namespace["entries"]):
        copy.update(read_junior_panel_words(bindings))
    references = {}
    reference_paths = _PANEL_REFERENCE_PATHS.get(name, ()) if include_reference_copy else ()
    for path in reference_paths:
        root = bindings.get("common", namespace) if name == "eda" else namespace
        node = _panel_reference_node(root, path)
        if node is not None:
            references[".".join(path)] = convert(node, ("legacy_reference", *path))
    if references:
        copy["legacy_reference"] = references
    return copy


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
    lesson_copy = _overlay(lesson_base, lesson["regression"])
    report_copy = _overlay(report_cv, report["regression"].get("cross_validation", {}))
    for catalog, section, field in (
        (lesson_copy, "summary", "best_binary"),
        (lesson_copy, "figures", "policy"),
        (report_copy, "sections", "workbench"),
    ):
        if section in catalog:
            catalog[section] = {name: value for name, value in catalog[section].items() if name != field}
    report_copy.pop("notebook", None)
    return {
        "schema_version": "journey-content/1",
        "language": "en",
        "kind": "lesson",
        "data": {
            "lesson": lesson_copy,
            "report": report_copy,
        },
    }


_STEP_FIELDS = {"title", "question", "expected_output", "completion"}
_REGRESSION_STEP_CONSTANTS = {
    "discover_data": "DISCOVER_STEP",
    "preprocessing": "PREPROCESSING_STEP",
    "error_metric": "ERROR_METRIC_STEP",
    "structural_eda": "STRUCTURAL_EDA_STEP",
    "model_variant": "VARIANT_STEP",
    "final_test": "FINAL_TEST_STEP",
}


def _literal_step_fields(fields) -> dict[str, str]:
    return {name: ast.literal_eval(value) for name, value in fields if name in _STEP_FIELDS}


def _dictionary_items(node: ast.Dict):
    return ((key, value) for key, value in zip(node.keys, node.values, strict=True) if key is not None)


def _step_fields(node: ast.Dict) -> dict[str, str]:
    return _literal_step_fields((ast.literal_eval(key), value) for key, value in _dictionary_items(node))


def _cv_step_fields(node: ast.Dict) -> dict[str, dict[str, str]]:
    return {ast.literal_eval(key): _step_fields(value) for key, value in _dictionary_items(node)}


def _assignments(source: Source) -> dict[str, ast.expr]:
    tree = ast.parse(source.content, source.path)
    return {
        statement.targets[0].id: statement.value
        for statement in tree.body
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1
        and isinstance(statement.targets[0], ast.Name)
    }


def read_engine_step_texts(source: Source) -> dict[str, dict[str, str]]:
    """Extract the text fields selected by the structural-first regression CV plan."""
    declarations = _assignments(source)
    steps = {}
    for step in declarations["REGRESSION_STEPS"].elts:
        if isinstance(step, ast.Subscript) and isinstance(step.value, ast.Name) and step.value.id == "STEPS":
            step = declarations["STEPS"].elts[ast.literal_eval(step.slice)]
        members = {ast.literal_eval(key): value for key, value in _dictionary_items(step)}
        steps[ast.literal_eval(members["id"])] = _literal_step_fields(members.items())
    for step_id, declaration in _REGRESSION_STEP_CONSTANTS.items():
        steps[step_id] = _step_fields(declarations[declaration])
    success = declarations["REGRESSION_SUCCESS_STEP"]
    steps["success_criterion"] = {
        **_step_fields(declarations[success.args[0].id]),
        **_literal_step_fields((keyword.arg, keyword.value) for keyword in success.keywords),
    }
    final_test = declarations["B1_REGRESSION_STEPS"].args[0].elt.body
    steps["final_test"].update(_literal_step_fields((kw.arg, kw.value) for kw in final_test.keywords))

    # The regression CV mapping expands the shared CV mapping, replacing entire entries.
    cv = _cv_step_fields(declarations["CV_STEP_TEXTS"])
    cv.update(_cv_step_fields(declarations["REGRESSION_CV_STEP_TEXTS"]))
    for step_id, fields in cv.items():
        steps[step_id].update(fields)

    for key, value in _dictionary_items(declarations["STRUCTURAL_TRAIN_EDA_TEXTS"]):
        task, use_cv = key.elts
        if task.id == "REGRESSION" and ast.literal_eval(use_cv) is True:
            steps["train_eda"].update(_step_fields(value))
            break
    else:
        raise ValueError("The pinned regression target exploration text could not be found.")
    steps["preprocessing"]["question"] = ast.literal_eval(declarations["STRUCTURAL_PREPROCESSING_QUESTION"])
    return dict(sorted(steps.items()))


def _relabel(node, replacements):
    if isinstance(node, list):
        return [_relabel(item, replacements) for item in node]
    if isinstance(node, dict):
        return {
            key: replacements.get(value, value)
            if key == "label" and isinstance(value, str)
            else _relabel(value, replacements)
            for key, value in node.items()
        }
    return node


def _activities(source):
    specs = {**source["regression_activities"], **source["regression_cv_activities"]}
    return {
        "activities": _relabel(specs, source["cv_labels"]),
        "regression_metrics": source["regression_metrics"],
    }


def _digest(source):
    shared = {"split", "eda.special_values", "eda.distribution", "eda.quality", "eda.single_feature_signal"}
    output = {key: source[key] for key in ("activity_fallback", "slot_with_column", "junior_causes", "effects", "causes")}
    output["decisions"] = {k: v for k, v in source["decisions"].items() if k != "policy"}
    output["activities"] = {k: v for k, v in source["activities"].items() if k in shared}
    output["activities"].update(source["regression"]["activities"])
    for key in ("templates", "junior_templates"):
        output[key] = {k: v for k, v in source[key].items() if k not in {"result_added_rules", "result_replaced_rules"}}
    return output


def _drafts(source):
    models = source["drafts"]["model_choice"]
    return {
        "drafts": {"model_choice": {
            model: {field: models[model][field] for field in ("restatement_cv", "rationale")}
            for model in ("fit.linear", "fit.baseline")
        }},
        "figures": {"model_choice": source["figures"]["model_choice"]},
    }


def _evidence(source):
    diagnostics = {key: source["regression_headlines"][key] for key in ("diag.regression", "diag.final_test")}
    return {
        "headlines": {**diagnostics, **source["regression_cv_headlines"]},
        "changes": {k: v for k, v in source["changes"].items() if k not in {"policy.parameter", "policy.rule_type"}},
    }


_SELECTORS = {"activities.yaml": _activities, "digest.yaml": _digest, "drafts.yaml": _drafts, "evidence.yaml": _evidence}


def select_content(filename: str, source: dict) -> dict:
    """Return the selected mapping for an exact YAML basename, preserving decoded strings."""
    return _SELECTORS[filename](source)


_DUPLICATE_PASSAGES = {515: "none", 518: "grouped", 525: "ungrouped"}
_JOURNEY_MODULE = Path(__file__).resolve().parents[2] / "src/hypotrail/ml/tabular/journey.py"


def read_binding_fields(source: bytes, name: str) -> dict[str, str]:
    """Use the Track binding's executable expressions as the template's named fields."""
    functions = (node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef))
    binding, = [node for node in functions if node.name == name]
    statements = binding.body[1:] if ast.get_docstring(binding) is not None else binding.body
    if len(statements) != 1 or not isinstance(statements[0], ast.Return):
        raise ValueError(f"Unmapped journey binding {name}.")
    result = statements[0].value
    if not isinstance(result, ast.Dict) or any(key is None for key in result.keys):
        raise ValueError(f"Unmapped journey binding {name}.")
    fields = [(ast.dump(value), ast.literal_eval(key)) for key, value in _dictionary_items(result)]
    if len(dict(fields)) != len(fields) or len({field for _, field in fields}) != len(fields):
        raise ValueError(f"Ambiguous journey binding {name}.")
    return dict(fields)


def named_template(node: dict, fields: dict[str, str]) -> str:
    """Keep each literal segment and replace a reviewed expression with its field name."""
    kind = node["kind"]
    if kind == "literal":
        return node["value"].replace("{", "{{").replace("}", "}}")
    if kind == "template":
        return "".join(named_template(part, fields) for part in node["parts"])
    if kind == "add":
        return named_template(node["left"], fields) + named_template(node["right"], fields)
    if kind == "hole":
        expression = ast.dump(ast.parse(node["expression"], mode="eval").body)
        if expression in fields:
            conversion = "!" + node["conversion"] if node["conversion"] is not None else ""
            format_spec = ":" + named_template(node["format"], fields) if node["format"] is not None else ""
            return "{" + fields[expression] + conversion + format_spec + "}"
    raise ValueError("Unmapped journey template syntax.")


def read_duplicate_texts(source: Source) -> dict[str, str]:
    fields = read_binding_fields(_JOURNEY_MODULE.read_bytes(), "duplicate_counts")
    passages = {
        entry["line"]: entry["english"] for entry in read_english_python(source)
        if entry["line"] in _DUPLICATE_PASSAGES
    }
    if passages.keys() != _DUPLICATE_PASSAGES.keys():
        raise ValueError("The pinned duplicate-row copy is incomplete.")
    return {
        name: node["value"] if node["kind"] == "literal" else named_template(node, fields)
        for line, name in _DUPLICATE_PASSAGES.items()
        for node in (passages[line],)
    }


def read_legacy_zero_copy(source: Source) -> dict[str, str]:
    """Port the two fixed-numeral phrases approved in D-348."""
    entries = {entry["line"]: entry["english"] for entry in read_english_python(source)
               if entry["line"] in (1011, 1242)}
    uncertain = entries[1011]
    if uncertain["kind"] != "literal":
        raise ValueError("Unmapped legacy criterion status.")
    digest = entries[1242]
    if digest["kind"] != "add" or digest["left"]["kind"] != "literal":
        raise ValueError("Unmapped legacy data-card text.")
    suffix = digest["right"]
    if suffix["kind"] != "if" or suffix["condition"] != "isinstance(ctx['dev'], int)":
        raise ValueError("Unmapped legacy data-card count condition.")
    measure = ast.dump(ast.parse('_int(ctx["dev"], lang)', mode="eval").body)
    with_count = named_template(suffix["then"], {measure: "development_rows"})
    return {
        "uncertain": uncertain["value"],
        "discover_prefix": digest["left"]["value"],
        "discover_with_count": with_count.replace("{development_rows}", "{development_rows:,}"),
        "discover_without_count": named_template(suffix["else"], {}),
    }


def read_after_study_copy(source: Source) -> dict[str, str]:
    """Read the English handoff sentence independently of the legacy export."""
    module = ast.parse(source.content, source.path)
    function, = [node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == "junior_text"]
    return {"handoff": ast.literal_eval(_assigned_expression(function.body, "head"))}


def read_handoff_copy(source: Source, view: Source) -> dict:
    """Read the retained English wording of the handoff summary."""
    text = source.content.decode("utf-8")
    tree = ast.parse(text, source.path)
    bindings = _JOURNEY_MODULE.read_bytes()
    constants = _assignments(source)
    prefix_length = ast.literal_eval(constants["RID"])
    decision = _mapped_binding_fields(bindings, "handoff_decision_fields", {
        "d": "decision_id",
        "_label(d)": "label",
        '" ".join(dec["status"].split("_"))': '" ".join(status.split("_"))',
    })
    confirmation = _mapped_binding_fields(bindings, "handoff_confirmation_fields", {
        'conf["user_words"]': 'conf.get("user_words")',
        'conf["agent_concern"]': 'conf.get("agent_concern")',
    })
    verdict = _mapped_binding_fields(bindings, "_handoff_verdict_fields", {
        'value["text"]': 'value.get("text")',
    })
    templates = {
        232: ("availability_value", read_binding_fields(bindings, "_handoff_availability_fields")),
        235: ("model_value", _mapped_binding_fields(bindings, "_handoff_model_value_fields", {
            "view_model.MODEL_CHOICE_WORDS.get(value, value)": "model_words.get(value, value)",
        })),
        237: ("conclusion_verdict", verdict),
        239: ("conclusion_text", verdict),
        242: ("structured_value", read_binding_fields(bindings, "_handoff_structured_value_fields")),
        243: ("plain_value", read_binding_fields(bindings, "_handoff_plain_value_fields")),
        261: ("decision_title", decision),
        263: ("decision_status", decision),
        268: ("decision_words", confirmation),
        273: ("delegation_scope", read_binding_fields(bindings, "_handoff_delegation_fields")),
        274: ("decision_basis", confirmation),
        276: ("agent_concern", confirmation),
        278: ("decision_channel", confirmation),
        343: ("cited_result", _mapped_binding_fields(bindings, "handoff_cited_fields", {
            "rid[:RID]": f"record_id[:{prefix_length}]",
        })),
        541: ("title", _mapped_binding_fields(bindings, "handoff_title_fields", {
            'view["case"].get("id", "study")': 'case.get("id", "study")',
        })),
    }
    literals = {
        270: "no_reason",
        281: "reconfirm",
        346: "no_current_result",
        545: "goal_heading",
        546: "decisions_heading",
        547: "cited_results_heading",
        551: "limits_heading",
        571: "closing_heading",
    }
    view_constants = _assignments(view)
    decision_labels = ast.literal_eval(view_constants["DECISION_LABELS"])
    copy = {
        "decision_labels": {key: value for key, value in decision_labels.items() if key != "policy"},
        "model_words": ast.literal_eval(view_constants["MODEL_CHOICE_WORDS"]),
        "basis_words": {key.attr.lower(): ast.literal_eval(value)
                        for key, value in _dictionary_items(constants["BASIS_WORDS"])},
        "not_authenticated": ast.literal_eval(constants["NOT_AUTHENTICATED"]),
        "closing": ast.literal_eval(constants["CLOSING"]),
    }
    for line, key in literals.items():
        value, = [node for node in ast.walk(tree) if isinstance(node, ast.Constant)
                  and node.lineno == line and isinstance(node.value, str) and node.value]
        copy[key] = ast.literal_eval(value)
    for line, (key, fields) in templates.items():
        value, = [node for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) and node.lineno == line]
        copy[key] = named_template(_english(value, text), fields)
    return copy


def _english_branch(node: ast.Dict) -> ast.expr:
    branch, = [value for key, value in _dictionary_items(node) if ast.literal_eval(key) == "en"]
    return branch


_COMPANION_LABELS = {
    "anchor_labels": (),
    "content_labels": ("answer_rules",),
    "drawer_labels": (),
    "step_labels": ("policy",),
    "step_names": ("policy",),
    "eda_card_labels": ("eda.target_rate", "eda.rate_by"),
    "figure_labels": (),
}


def read_companion_copy(source: Source) -> dict:
    """Read the English labels and panel-line templates selected for the journey."""
    constants = _assignments(source)
    copy = {"title": ast.literal_eval(_english_branch(constants["TITLES"]))}
    for key, excluded in _COMPANION_LABELS.items():
        labels = ast.literal_eval(_english_branch(constants[key.upper()]))
        copy[key] = {name: text for name, text in labels.items() if name not in excluded}

    line_mark = ast.literal_eval(_english_branch(constants["LINE_MARK"]))
    expected = ast.dump(ast.parse("LINE_MARK['en']", mode="eval").body)
    lines = {}
    for key, value in _dictionary_items(_english_branch(constants["LINES"])):
        if not (isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add)
                and ast.dump(value.left) == expected):
            raise ValueError("Unmapped panel-line syntax.")
        lines[ast.literal_eval(key)] = line_mark + ast.literal_eval(value.right)
    copy.update(line_mark=line_mark, lines=lines)
    return copy


def read_progress_copy(source: Source) -> dict[str, str]:
    """Read the English state and calculation labels for computation progress."""
    constants = _assignments(source)
    states = ast.literal_eval(_english_branch(constants["STATES"]))
    steps = ast.literal_eval(_english_branch(constants["STEP_WORDS"]))
    return {**dict(zip(("started", "running", "done", "stopped"), states, strict=True)), **steps}


def read_sample_note(source: Source) -> str:
    """Keep the sample ledger prose with its count and discover-step position bound."""
    note = ast.literal_eval(_english_branch(_assignments(source)["SAMPLE_NOTE"]))
    if note.count("eight rows") != 1 or note.count("step 1,") != 1:
        raise ValueError("Unmapped sample ledger wording.")
    return note.replace("eight rows", "{sample_rows_in_words} rows").replace("step 1,", "step {discover_step},")


def read_defensibility_copy(source: Source) -> dict:
    """Read the English defensibility note and checklist labels."""
    return ast.literal_eval(_english_branch(_assignments(source)["DEFENSIBILITY_NOTE"]))


def read_state_limits(source: Source) -> dict:
    """Retain the regression development and declared-feature limitations."""
    text = source.content.decode("utf-8")
    nodes = list(ast.walk(ast.parse(text, source.path)))
    compared, = [node for node in nodes if isinstance(node, ast.IfExp) and node.lineno == 2218]
    if not _is_expression(compared.test, "task_of(state) == REGRESSION"):
        raise ValueError("Unmapped out-of-fold limitation branch.")
    comparison = {ast.dump(ast.Name(id="compared", ctx=ast.Load())): "compared"}
    no_choice, = [node for node in nodes if isinstance(node, ast.IfExp) and node.lineno == 2293]
    if not _is_expression(no_choice.test, "choice == 'policy'"):
        raise ValueError("Unmapped inconclusive model-choice branch.")
    no_choice_field = {ast.dump(ast.Name(id="what", ctx=ast.Load())): "unselected_model"}
    group = _mapped_binding_fields(_JOURNEY_MODULE.read_bytes(), "draft_column_fields", {"group": "column"})
    limits = _read_pinned_passages(source, {
        (2240, 30): "public_data_already_explored",
        (2331, 30): "interrupted_executions",
        (2333, 26): "no_causality",
    }, {
        2221: ("validation_is_not_independent", comparison),
        2250: ("grouped_split_unsupported", group),
        2295: ("inconclusive_without_choice", no_choice_field),
    })
    limits["validation_is_not_independent"] = limits["validation_is_not_independent"].format(
        compared=ast.literal_eval(compared.body),
    )
    limits["inconclusive_without_choice"] = limits["inconclusive_without_choice"].format(
        unselected_model=ast.literal_eval(no_choice.orelse),
    )
    uncertain, = [node for node in nodes if isinstance(node, ast.BinOp) and node.lineno == 2269
                  and isinstance(node.right, ast.Constant)]
    fields = _mapped_binding_fields(_JOURNEY_MODULE.read_bytes(), "state_uncertain_feature_fields", {
        "', '.join(uncertain)": '", ".join(sorted(name for name, status in availability.items() if status == "uncertain_included"))',
    })
    limits["uncertain_features_included"] = named_template(_english(uncertain, text), fields)
    limits["missing_structure"] = _read_pinned_passages(source, {
        2188: "time_and_entity", 2191: "time", 2194: "entity",
    }, {})
    limits.update(_read_pinned_passages(source, {(2336, 26): "workbench_not_tracked"}, {}))
    # T19c: the same two limits before the split is a cross-validation, in the words of the two partitions.
    limits["partition"] = _read_pinned_passages(source, {(2227, 30): "validation_is_not_independent"}, {
        2258: ("grouped_split_unsupported", group),
    })
    return limits


def read_view_limits(source: Source) -> dict[str, str]:
    """Read the governance limit of a final test still sealed (T19c)."""
    return _read_pinned_passages(source, {(2041, 28): "final_test_sealed"}, {})


def read_path_headlines(junior: Source, panel: Source) -> dict[str, str]:
    """Read the regression headlines and English free-text Decision quotation."""
    constants = _assignments(junior)
    headlines = ast.literal_eval(_english_branch(constants["HEADLINES"]))
    text = panel.content.decode("utf-8")
    function, = [node for node in ast.parse(text, panel.path).body
                 if isinstance(node, ast.FunctionDef) and node.name == "_decision_words"]
    quote, = [node for node in ast.walk(function) if isinstance(node, ast.IfExp)
              and _is_expression(node.test, "lang == 'fr'")]
    fields = read_binding_fields(_JOURNEY_MODULE.read_bytes(), "path_quoted_decision_fields")
    changed = ast.literal_eval(_english_branch(constants["CHANGED_AFTER_VALIDATION_TEXT"]))
    return {
        **{key: value for key, value in headlines.items() if key not in {"precision", "target_rate"}},
        "quoted_decision": named_template(_english(quote.orelse, text), fields),
        "model_changed_after_validation": changed["model_choice"],
    }


def read_english_pairs(source: Source, declaration: str) -> dict[str, str]:
    """Select the original English strings from a dictionary of language pairs."""
    labels = _assignments(source)[declaration]
    return {ast.literal_eval(key): ast.literal_eval(pair.elts[0]) for key, pair in _dictionary_items(labels)}


def read_adoption_copy(source: Source) -> dict[str, str]:
    """Read the English final-test precondition messages for adopting a model."""
    messages = _assignments(source)["ADOPTION_MESSAGES"]
    return {ast.literal_eval(key): ast.literal_eval(_english_branch(value))
            for key, value in _dictionary_items(messages)}


def _read_pinned_passages(source: Source, literals: dict, templates: dict) -> dict[str, str]:
    text = source.content.decode("utf-8")
    nodes = list(ast.walk(ast.parse(text, source.path)))
    copy = {}
    for location, key in literals.items():
        line, column = location if isinstance(location, tuple) else (location, None)
        value, = [node for node in nodes if isinstance(node, ast.Constant) and node.lineno == line
                  and (column is None or node.col_offset == column)]
        copy[key] = ast.literal_eval(value)
    for line, (key, fields) in templates.items():
        value, = [node for node in nodes if isinstance(node, ast.JoinedStr) and node.lineno == line]
        copy[key] = named_template(_english(value, text), fields)
    return copy


def read_companion_figures(source: Source) -> dict[str, str]:
    """Read the companion's English column-specific figure name."""
    fields = read_binding_fields(_JOURNEY_MODULE.read_bytes(), "companion_figure_fields")
    return _read_pinned_passages(source, {}, {390: ("column_figure", fields)})


def read_opening_copy(source: Source) -> dict[str, str]:
    """Read the legacy regression wording for the final-test guard."""
    bindings = _JOURNEY_MODULE.read_bytes()
    literals = {
        100: "engine_changed",
        103: "outdated_inputs",
        164: "no_final_test",
        189: "outdated_confirmation",
        203: "reconfirm_final_test",
        205: "open_after_refresh",
    }
    results = _mapped_binding_fields(bindings, "opening_result_fields", {'NOT_READ["en"]': "sealed"})
    templates = {
        108: ("outdated_results", results),
        194: ("changed_configuration", read_binding_fields(bindings, "opening_configuration_fields")),
        197: ("refresh_results", results),
        201: ("reconfirm_decisions", _mapped_binding_fields(bindings, "opening_reconfirmation_fields", {
            "audience.join([audience.decision_words(d) for d in again])":
                "_join_guide_words([_guide_decision_words(decision, audience) for decision in again])",
        })),
    }
    return {
        "sealed": ast.literal_eval(_english_branch(_assignments(source)["NOT_READ"])),
        **_read_pinned_passages(source, literals, templates),
    }


def read_remedy_copy(source: Source) -> dict[str, str]:
    """Read the guide's retained regression prerequisite and proposal wording."""
    bindings = _JOURNEY_MODULE.read_bytes()
    activity = _mapped_binding_fields(bindings, "remedy_activity_fields", {
        "audience.activity_words(activity)": "_guide_activity_words(activity, audience)",
    })
    decision = _mapped_binding_fields(bindings, "remedy_decision_fields", {
        "audience.decision_words(decision)": "_guide_decision_words(decision, audience)",
    })
    prompt = read_binding_fields(bindings, "remedy_prompt_fields")
    return _read_pinned_passages(source, {
        309: "final_test_first",
        357: "before_final_test",
        (365, 48): "before_next_step",
        (394, 60): "no_result",
        400: "dependency_changed",
        403: "engine_changed",
        (404, 57): "outdated_result",
    }, {
        361: ("before_decision", decision),
        364: ("before_activity", activity),
        424: ("performs_activity", _mapped_binding_fields(bindings, "remedy_activity_fields", {
            "words": "_guide_activity_words(activity, audience)",
        })),
        427: ("perform_prerequisite", _mapped_binding_fields(bindings, "remedy_action_fields", {
            "_why(state, slot, item, lang)": "reason",
        })),
        471: ("decide_first", prompt),
        475: ("decision_question", prompt),
        532: ("proposal_updated", prompt),
        539: ("variant_diagnostic_updated", prompt),
        583: ("proposal_replaced", prompt),
    })


def read_activity_label_copy(source: Source) -> dict:
    """Read the legacy English activity label suffixes that supplement the YAML."""
    text = source.content.decode("utf-8")
    tree = ast.parse(text, source.path)
    activity, = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "activity"]
    label, = [node for node in ast.walk(activity) if isinstance(node, ast.IfExp) and node.lineno == 402]
    if not _is_expression(label.test, "ordinal"):
        raise ValueError("Unmapped activity label branch.")
    fields = _mapped_binding_fields(_JOURNEY_MODULE.read_bytes(), "activity_label_fields", {
        "ordinal": 'ordinals.get(column) if base == "fit.variant" else None',
    })
    return {
        "ordinals": ast.literal_eval(_assignments(source)["VARIANT_ORDINALS"]),
        "variant": named_template(_english(label.body, text), fields),
        "column": named_template(_english(label.orelse, text), fields),
    }


def read_data_card_text(data: Source, junior: Source) -> dict:
    """Read the English wording of the full development data card."""
    labels = ast.literal_eval(_english_branch(_assignments(data)["TEXT_WORDS"]))
    passages = {entry["line"]: entry["english"] for entry in read_english_python(junior)
                if entry["line"] in (537, 548)}
    bindings = _JOURNEY_MODULE.read_bytes()
    tree = ast.parse(data.content, data.path)
    text, = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "text"]
    colon = _assigned_expression(text.body, "colon")
    if not isinstance(colon, ast.IfExp) or not _is_expression(colon.test, "junior"):
        raise ValueError("Unmapped full data card separator.")
    english_separator = ast.literal_eval(colon.orelse)
    separator = {ast.dump(ast.Name(id="colon", ctx=ast.Load())): "separator"}
    target = _mapped_binding_fields(bindings, "card_target_fields", {
        'w["target"]': 'labels["target"]', 'w["in"]': 'labels["in"]', 't["column"]': 'target["column"]',
        't["unit"]': 'target["unit"]', "description": 'target["description"]',
    }) | separator
    variable = _mapped_binding_fields(bindings, "card_variable_fields", {
        "unit_text": 'f\', {v["unit"]}\' if v["unit"] else ""', "shown": 'v["description"]',
    }) | separator
    observation = _mapped_binding_fields(bindings, "card_observation_fields", {
        'w["one_row"]': 'labels["one_row"]',
        'say(unit, unit.get("value")) or w["not_stated"]': '_card_english(unit, unit.get("value")) or labels["not_stated"]',
    }) | separator
    group = _mapped_binding_fields(bindings, "card_dictionary_group_fields", {
        'say(g, g["group"])': '_card_english(g, g["group"])',
    })
    availability = _mapped_binding_fields(bindings, "card_availability_fields", {
        'w["availability"]': 'labels["availability"]', 'say(a, a["source"])': '_card_english(a, a["source"])',
    }) | separator
    special = _mapped_binding_fields(bindings, "card_special_fields", {
        'w["special"]': 'labels["special"]', 'w["rows"]': 'labels["rows"]',
        'say(s, s["meaning"])': '_card_english(s, s["meaning"])',
    }) | separator
    sealed = _mapped_binding_fields(bindings, "data_drawer_partition_fields", {'final["rows"]': 'final.get("rows")'})
    description = _read_pinned_passages(data, {}, {
        97: ("sealed_partition", sealed), 436: ("observation", observation),
        449: ("target", target), 455: ("dictionary_group", group), 459: ("variable", variable),
        464: ("availability", availability), 467: ("special", special),
    })
    stats, header, row = (next(node.value.args[0] for node in ast.walk(text) if isinstance(node, ast.Expr)
                              and node.lineno == line) for line in (469, 476, 478))
    error = "Unmapped full data card statistics or sample separator."
    if not (isinstance(stats, ast.BinOp) and isinstance(stats.op, ast.Add)
            and isinstance(stats.left, ast.Call) and isinstance(stats.left.func, ast.Attribute)
            and stats.left.func.attr == "join" and len(stats.left.args) == 1
            and _is_expression(stats.left.func.value, "w['missing'].format(missing=v['n_missing'], distinct=v['n_distinct'])")):
        raise ValueError(error)
    indent, end = ast.literal_eval(stats.left.args[0])
    if end or not all(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
                      for node in (header, row)) or ast.dump(header.func.value) != ast.dump(row.func.value):
        raise ValueError(error)
    fields = read_binding_fields(bindings, "card_statistics_fields")
    examples = named_template(_english(stats.right, data.content.decode("utf-8")), fields)
    return {
        "labels": labels,
        **{name: template.replace("{separator}", english_separator) for name, template in description.items()},
        "statistics": indent + labels["missing"] + examples,
        "row_separator": ast.literal_eval(header.func.value),
        "identical_features": named_template(passages[537], _mapped_binding_fields(bindings, "card_twins_fields", {
            "twins": 'duplicates.get("identical_feature_rows")',
        })),
        "declared_group": named_template(passages[548], _mapped_binding_fields(bindings, "card_group_fields", {
            "n": 'g.get("groups")',
            "rows": 'g.get("rows_in_repeated_groups")',
        })),
    }


def read_data_drawer_copy(data: Source, assurance: Source, junior: Source) -> dict[str, str]:
    """Read the retained data drawer note, group fallback and sealed Partition line."""
    tree = ast.parse(assurance.content, assurance.path)
    notice, = [node.body[0].value for node in tree.body
               if isinstance(node, ast.FunctionDef) and node.name == "protection_notice"]
    constants = _assignments(data)
    note = constants["NOTE"]
    if (not isinstance(note, ast.BinOp) or not isinstance(note.op, ast.Add)
            or not _is_expression(note.right, "assurance.protection_notice()")
            or not isinstance(notice, ast.IfExp) or not _is_expression(notice.test, "language == 'fr'")):
        raise ValueError("Unmapped data drawer protocol note.")
    partition, = [entry["english"] for entry in read_english_python(junior) if entry["line"] == 507]
    return {
        "ungrouped": ast.literal_eval(constants["UNGROUPED"]),
        "sealed_partition": named_template(partition, read_binding_fields(
            _JOURNEY_MODULE.read_bytes(), "data_drawer_partition_fields",
        )),
        "note": ast.literal_eval(note.left) + ast.literal_eval(notice.orelse),
    }


_AUDIENCE_LABELS = {
    "decision_words": ("policy",),
    "step_words": (),
    "activity_words": ("eda.target_rate", "eda.rate_by", "fit.logistic", "policy.evaluate",
                       "policy.evaluation", "diag.binary", "predictor.capture"),
    "model_words": ("fit.logistic",),
    "verdict_words": ("adopt_policy",),
    "cv_method_words": ("kfold_stratified",),
}
_CRITERION_LITERALS = {
    365: "out_of_fold_error",
    445: "mae_term",
    446: "mae_explanation",
    459: "rmse_term",
    461: "rmse_explanation",
}


def read_audience_copy(source: Source) -> dict[str, dict[str, str]]:
    """Select the legacy audience labels that describe the tabular regression journey."""
    constants = _assignments(source)
    return {
        name: {key: text for key, text in ast.literal_eval(constants[name.upper()]).items() if key not in excluded}
        for name, excluded in _AUDIENCE_LABELS.items()
    }


def read_guide_status_copy(source: Source) -> dict:
    """Read the retained wait, hold, and completion wording of the English guide."""
    bindings = _JOURNEY_MODULE.read_bytes()
    hold = _mapped_binding_fields(bindings, "guide_hold_fields", {
        'decision_words(action.get("decision"))': '_guide_decision_words(action.get("decision"), audience)',
        "said": 'str(action.get("user_words") or "").strip()',
    })
    required = _mapped_binding_fields(bindings, "guide_requires_fields", {
        "needed": '_join_guide_words([_guide_decision_words(decision, audience) for decision in action.get("requires") or []])',
    })
    interruption = 'activity_words(action.get("activity"))'
    activity = '_guide_activity_words(action.get("activity"), audience)'
    named_limit = '_join_guide_words([_guide_decision_words(decision, audience) for decision in item.get("decisions") or []])'
    limits = _mapped_binding_fields(bindings, "guide_limit_fields", {"named": named_limit})
    hold_limit = _mapped_binding_fields(bindings, "guide_limit_fields", {
        "join(decision_words(d) for d in item.get('decisions') or [])": named_limit,
    })
    text = source.content.decode("utf-8")
    tree = ast.parse(text, source.path)
    hold_message, = [node.value for node in ast.walk(tree) if isinstance(node, ast.Return) and node.lineno == 415]
    reasons = _read_pinned_passages(source, {}, {
        239: ("decision", _mapped_binding_fields(bindings, "guide_decision_reason_fields", {
            "decision_words(m.group(1))": "_guide_decision_words(decision, audience)",
            "text[m.end():]": "suffix",
        })),
        244: ("activity", _mapped_binding_fields(bindings, "remedy_activity_fields", {
            "activity_words(m.group(1))": "_guide_activity_words(activity, audience)",
        })),
    })
    status = _read_pinned_passages(source, {
        290: "unnamed_interruption",
        311: "sealed_reconfirmation",
        350: "requires_step",
        357: "show_data_card",
        367: "read_exploration",
        380: "done",
        419: "conclusion_outdated",
        435: "stale_results",
    }, {
        278: ("outcome_unknown", _mapped_binding_fields(bindings, "guide_interruption_fields", {interruption: activity})),
        289: ("named_interruption", _mapped_binding_fields(bindings, "guide_interruption_fields", {
            'activity_words(action["activity"])': activity,
        })),
        291: ("acknowledge_interruption", read_binding_fields(bindings, "guide_acknowledgement_fields")),
        301: ("automatic_review", read_binding_fields(bindings, "remedy_prompt_fields")),
        320: ("reconfirm", hold),
        328: ("await_words", hold),
        340: ("resolve_hold", hold),
        349: ("requires_decisions", required),
        413: ("unconfirmed", limits),
        423: ("delegated", limits),
        427: ("automatic_to_review", limits),
    })
    introduction = status["show_data_card"]
    if introduction.count("eight rows") != 1:
        raise ValueError("Unmapped guide data-card preview count.")
    status["show_data_card"] = introduction.replace("eight rows", "{sample_rows_in_words} rows")
    return status | {"open_holds": named_template(_english(hold_message, text), hold_limit), "reconfirmation_reasons": reasons}


def read_activity_variant_copy(source: Source) -> dict[str, str]:
    """Read the English special activity labels and unknown-activity fallback."""
    tree = ast.parse(source.content, source.path)
    function, = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "activity_words"]
    variants, = [node for node in function.body if isinstance(node, ast.If)
                 and _is_expression(node.test, "base == 'fit.variant' and column in ('2', '3')")]
    variant_labels = variants.body[-1].value
    if not isinstance(variant_labels, ast.Subscript) or not _is_expression(variant_labels.slice, "column"):
        raise ValueError("Unmapped activity variant labels.")
    words = _assigned_expression(function.body, "words")
    fallback = words.orelse
    if not isinstance(fallback, ast.Call) or not _is_expression(fallback.func, "ACTIVITY_WORDS.get"):
        raise ValueError("Unmapped activity wording fallback.")
    return {**ast.literal_eval(variant_labels.value), "fallback": ast.literal_eval(fallback.args[1])}


_STATEMENT_BINDINGS = {
    "metric_observed": "metric_claim_fields",
    "comparison_observed": "comparison_claim_fields",
    "criterion_assessment": "criterion_claim_fields",
}


def _is_expression(node, expression):
    return ast.dump(node) == ast.dump(ast.parse(expression, mode="eval").body)


def _assigned_expression(statements, target):
    values = [
        item.value for item in statements
        if isinstance(item, ast.Assign) and len(item.targets) == 1
        and isinstance(item.targets[0], ast.Name) and item.targets[0].id == target
    ]
    if len(values) != 1:
        raise ValueError(f"Unmapped statement assignment for {target}.")
    return values[0]


def read_statement_copy(source: Source) -> dict[str, str]:
    """Extract the original English literals and verify their executable bindings."""
    text_source = source.content.decode("utf-8")
    bindings = _JOURNEY_MODULE.read_bytes()
    tree = ast.parse(text_source, source.path)
    render, = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "render"]
    result = {}
    for kind, binder in _STATEMENT_BINDINGS.items():
        choices = [
            node for node in ast.walk(render)
            if isinstance(node, ast.If) and _is_expression(node.test, f"kind == {kind!r}")
        ]
        if len(choices) != 1:
            raise ValueError(f"Unmapped statement branch for {kind}.")
        branch = choices[0]
        text = _assigned_expression(branch.body, "text")
        if not isinstance(text, ast.IfExp) or not _is_expression(text.test, "language == 'fr'"):
            raise ValueError(f"Unmapped statement language branch for {kind}.")

        fields = read_binding_fields(bindings, binder)
        if kind == "criterion_assessment":
            # The legacy template references its immediately preceding local assignment.
            status = _assigned_expression(branch.body, "status")
            status_expression = ast.dump(status)
            if status_expression not in fields:
                raise ValueError("Unmapped criterion assessment status binding.")
            fields[ast.dump(ast.Name(id="status", ctx=ast.Load()))] = fields.pop(status_expression)

        result[kind] = named_template(_english(text.orelse, text_source), fields)
    return result


_AUTOMATIC_LITERALS = {
    (77, 34): "row",
    (77, 71): "rows",
    117: "no_column",
    127: "no_value",
    138: "mae_name",
    139: "rmse_name",
    203: "smallest_out_of_fold_error",
    206: "selection_fallback",
    220: "engine_default",
    242: "out_of_fold",
    336: "no_rare_category",
    343: "no_declared_ranges",
    346: "target_not_read_suffix",
    353: "target_fallback",
    372: "no_special_values",
    496: "no_diagnostic_flags",
    507: "flag",
    508: "flags",
    601: "mode",
    611: "title",
    618: "intent",
    631: "boundary",
    681: "one_se_rule",
    710: "final_stays_sealed",
    725: "next_open_final",
    731: "next_chat",
    745: "stop_before_final",
    747: "summary_prefix",
    812: "review_header",
    820: "review_queue_label",
    825: "json_hint",
    922: "decision_label",
    936: "computation_label",
    952: "result_prefix",
}
_AUTOMATIC_TEMPLATES = {
    162: ("review_restatement", "automatic_review_fields"),
    334: ("rare_categories", "automatic_named_fields"),
    376: ("special_values", "automatic_named_fields"),
    404: ("comparisons", "automatic_listed_fields"),
    409: ("comparison_advice", "automatic_advice_fields"),
    623: ("programme", "automatic_programme_fields"),
    683: ("model_kept", "automatic_model_fields"),
    689: ("against_reference", "automatic_reference_fields"),
    720: ("next_review", "automatic_next_review_fields"),
    730: ("next_message", "automatic_next_fields"),
    799: ("revision", "automatic_run_context_fields"),
    801: ("study", "automatic_run_context_fields"),
}
_AUTOMATIC_COUNT_TEMPLATES = {
    399: ("comparison_item", "automatic_comparison_fields", {
        '_num(m["mae"], lang)': 'fmt_number(m["mae"], "f2")',
        "unit": 'f\' {values["unit"]}\' if values.get("unit") else ""',
        "model_name(view, slot)": "_automatic_model_label(label)",
    }),
    695: ("best_on_average", "automatic_best_fields", {
        "model_name(view, best)": "_automatic_model_label(label)",
    }),
    286: ("sealed_count", "automatic_sealed_count_fields", {
        '_int(final["rows"], lang)': 'fmt_number(final["rows"], "int")',
    }),
    293: ("fold_range", "automatic_fold_range_fields", {
        "_int(low, lang)": 'fmt_number(low, "int")',
        "_int(high, lang)": 'fmt_number(high, "int")',
    }),
    296: ("fold_summary", "automatic_split_count_fields", {
        "_int(folds, lang)": 'fmt_number(folds, "int")',
        "_int(total, lang)": 'fmt_number(total, "int")',
    }),
    320: ("missing_cells", "automatic_missing_fields", {
        "_int(with_missing, lang)": 'fmt_number(with_missing, "int")',
        "_rows(n, lang)": "_automatic_rows(n, copy)",
        "audience.join(missing_cols, lang)": "_join_guide_words(missing_cols)",
    }),
    325: ("no_missing_cells", "automatic_quality_row_fields", {
        "_rows(n, lang)": "_automatic_rows(count, copy)",
    }),
    329: ("repeated_rows", "automatic_quality_row_fields", {
        "_rows(dup, lang)": "_automatic_rows(count, copy)",
    }),
    340: ("outside_ranges", "automatic_outside_fields", {
        "_int(outside, lang)": 'fmt_number(outside, "int")',
    }),
    509: ("diagnostic_result", "automatic_diagnostic_fields", {
        "count": "_automatic_flag_count(flags, copy)",
    }),
    753: ("refused_at", "automatic_refusal_fields", {
        "audience.decision_words(stopped, lang)": "_guide_decision_words(stopped, audience)",
    }),
    761: ("review_queue", "automatic_review_queue_fields", {
        "_int(len(queue), lang)": 'fmt_number(len(queue), "int")',
        "names": '_join_guide_words([_guide_decision_words(item.get("decision_id"), audience) for item in queue])',
    }),
    806: ("run_counts", "automatic_run_count_fields", {
        "_int(decisions, lang)": 'fmt_number(sum(step.get("kind") == "await_user_words" for step in steps), "int")',
        "_int(runs, lang)": 'fmt_number(sum(step.get("kind") == "run" for step in steps), "int")',
    }),
}
_AUTOMATIC_PAIRS = {
    "STOP_WORDS": "stop_reasons",
    "AVAILABILITY_REASONS": "availability_reasons",
    "CRITERION_STATUS": "criterion_status",
    "FLAG_WORDS": "diagnostic_flags",
}


def _automatic_availability_copy(source: Source, english: list[dict], bindings: bytes) -> dict[str, str]:
    text = source.content.decode("utf-8")
    function, = [node for node in ast.parse(text, source.path).body
                 if isinstance(node, ast.FunctionDef) and node.name == "_availability_words"]
    excluded, = [node for node in function.body
                 if isinstance(node, ast.If) and _is_expression(node.test, "excluded")]
    named = _assigned_expression(excluded.body, "named")
    if not isinstance(named, ast.ListComp):
        raise ValueError("Unmapped automatic availability exclusions.")
    tail, = [node.value for node in function.body if isinstance(node, ast.Return)]
    if not isinstance(tail, ast.BoolOp) or not isinstance(tail.op, ast.Or):
        raise ValueError("Unmapped automatic availability fallback.")
    joined = tail.values[0]
    if not (isinstance(joined, ast.Call) and isinstance(joined.func, ast.Attribute)
            and joined.func.attr == "join" and len(joined.args) == 1
            and _is_expression(joined.args[0], "parts")):
        raise ValueError("Unmapped automatic availability join.")
    separator = joined.func.value
    if not isinstance(separator, ast.IfExp) or not _is_expression(separator.test, "lang == FR"):
        raise ValueError("Unmapped automatic availability language branch.")
    passages = {entry["line"]: entry["english"] for entry in english if entry["line"] in (111, 115)}
    fields = _mapped_binding_fields(bindings, "automatic_availability_fields", {
        "audience.join(kept, lang)": "_join_guide_words(kept)",
        "audience.join(named, lang)": "_join_guide_words(named)",
    })
    reason = _mapped_binding_fields(bindings, "automatic_availability_reason_fields", {
        "AVAILABILITY_REASONS.get(s, (s, s))[lang == FR]": "reasons.get(s, s)",
    })
    return {
        "kept": named_template(passages[111], fields),
        "excluded": named_template(passages[115], fields),
        "reason": named_template(_english(named.elt, text), reason),
        "separator": ast.literal_eval(separator.orelse),
    }


def read_automation_copy(source: Source, decision_source: Source) -> dict:
    """Check the selected legacy passages against the Track's actual bindings."""
    bindings = _JOURNEY_MODULE.read_bytes()
    result = {}
    fields = {}
    english = read_english_python(source)
    for entry in english:
        line = entry["line"]
        expression = entry["english"]
        literal = _AUTOMATIC_LITERALS.get((line, entry["column"]), _AUTOMATIC_LITERALS.get(line))
        if literal is not None:
            if expression["kind"] != "literal":
                raise ValueError(f"Unmapped automatic mode literal at line {line}.")
            result[literal] = expression["value"]
        elif line in _AUTOMATIC_TEMPLATES:
            key, binding = _AUTOMATIC_TEMPLATES[line]
            if binding not in fields:
                fields[binding] = read_binding_fields(bindings, binding)
            result[key] = named_template(expression, fields[binding])
        elif line in _AUTOMATIC_COUNT_TEMPLATES:
            key, binding, expressions = _AUTOMATIC_COUNT_TEMPLATES[line]
            result[key] = named_template(expression, _mapped_binding_fields(bindings, binding, expressions))

    expected = (
        set(_AUTOMATIC_LITERALS.values())
        | {name for name, _ in _AUTOMATIC_TEMPLATES.values()}
        | {name for name, _, _ in _AUTOMATIC_COUNT_TEMPLATES.values()}
    )
    if result.keys() != expected:
        raise ValueError("Missing pinned automatic mode copy.")
    rule, = [entry["english"] for entry in english if entry["line"] == 413]
    if (rule["kind"] != "add" or rule["right"]["kind"] != "if"
            or rule["right"]["condition"] != "best and best != one_se['pick']"):
        raise ValueError("Unmapped automatic selection rule branch.")
    models = _mapped_binding_fields(bindings, "automatic_one_se_fields", {
        'audience.model_words(one_se["pick"], lang)': '_guide_model_words(one_se["pick"], audience)',
        "audience.model_words(best, lang)": '_guide_model_words(one_se.get("best"), audience)',
    })
    selection_prefix = named_template(rule["left"], models)
    result["selection_rule"] = {
        "with_best": selection_prefix + named_template(rule["right"]["then"], models),
        "picked_only": selection_prefix + named_template(rule["right"]["else"], models),
    }
    for declaration, group in _AUTOMATIC_PAIRS.items():
        result[group] = read_english_pairs(source, declaration)
    result["fold_kinds"] = {"kfold_quantile": read_english_pairs(source, "FOLD_WORDS")["kfold_quantile"]}
    result["availability"] = _automatic_availability_copy(source, english, bindings)
    restatement, = [entry["english"] for entry in read_english_python(decision_source) if entry["line"] == 196]
    result["decision"] = {
        "restatement": named_template(restatement, _mapped_binding_fields(bindings, "automatic_decision_fields", {
            "words": "_guide_decision_words(decision, audience)",
        })),
        **read_selected_python_literals(decision_source, {204: "rationale"}),
    }
    return result


_JUNIOR_QUESTIONS = {
    914: "adopt",
    919: "interrupted_run",
    923: "hold_condition",
    928: "data_card",
    932: "exploration",
    938: "prediction_time",
    940: "feature_availability",
    950: "split",
    961: "success_criterion",
    967: "drafted_preparation",
    974: "default_preparation",
    979: "error_metric",
    983: "model_variant",
    989: "model_choice",
    993: "final_test",
    996: "conclusion",
}


def read_junior_pickers(source: Source) -> dict:
    """Read the regression questions and fixed verdict labels from the old guide."""
    questions = read_selected_python_literals(source, _JUNIOR_QUESTIONS)
    passages = {entry["line"]: entry["english"] for entry in read_english_python(source)
                if entry["line"] in (916, 946)}
    bindings = _JOURNEY_MODULE.read_bytes()
    fields = read_binding_fields(bindings, "split_question_fields")
    questions["split_folds"] = named_template(passages[946], fields)
    questions["reconfirm"] = named_template(passages[916], _mapped_binding_fields(bindings, "remedy_decision_fields", {
        "audience.decision_words(decision)": "_guide_decision_words(decision, audience)",
    }))
    verdicts = read_english_pairs(source, "VERDICT_LABELS")
    constants = _assignments(source)
    keep = constants["REGRESSION_KEEP_LABEL"]
    ordinal, = [value for key, value in _dictionary_items(constants["_ORDINAL_VARIANTS"])
                if _is_expression(key, "EN")]
    text = source.content.decode("utf-8")
    model_label, = [node for node in ast.parse(text, source.path).body
                    if isinstance(node, ast.FunctionDef) and node.name == "_model_label"]
    variant, = [node.value for node in ast.walk(model_label) if isinstance(node, ast.Return)
                and isinstance(node.value, ast.JoinedStr)]
    return {
        "questions": questions,
        "model_variant": {
            **read_selected_python_literals(source, {1362: "single"}),
            "ordered": ast.literal_eval(ordinal),
            "detail": named_template(_english(variant, text), _mapped_binding_fields(bindings, "guide_model_variant_fields", {
                "trials.variant_words(variants[index - 1], lang)": "change",
            })),
        },
        "verdicts": {
            "adopt_model": verdicts["adopt_model"],
            "keep_baseline": ast.literal_eval(keep.elts[0]),
            "inconclusive": verdicts["inconclusive"],
        },
    }


_DECISION_SUMMARY_LITERALS = {
    1024: "preparation_without_target_look",
    1040: "prediction_time",
    1052: "feature_availability",
    1091: "train_validation_split",
    1100: "success_criterion",
    1126: "training_folds",
    1128: "training_set",
    1144: "model_variant",
    1195: "model_choice",
    1201: "final_test",
    1214: "conclusion",
}


def read_decision_summaries(source: Source, bindings: bytes) -> dict[str, str]:
    """Read the English regression summaries shown before recording Decisions."""
    passages = {entry["line"]: entry["english"] for entry in read_english_python(source)
                if entry["line"] in (1038, 1060, 1068, 1073, 1129, 1161, 1210)}
    cv = passages[1073]
    if cv["kind"] != "if" or not _is_expression(ast.parse(cv["condition"], mode="eval").body, "isinstance(dev, int)"):
        raise ValueError("Unmapped development count branch in the legacy guide.")
    cv_fields = _mapped_binding_fields(bindings, "guide_cv_fields", {
        "_int(dev, lang)": 'f"{dev:,}" if isinstance(dev, int) else None',
    })
    available = _mapped_binding_fields(bindings, "guide_availability_fields", {
        'counts["available_at_prediction"]': 'sum(value == "available_at_prediction" for value in draft.values())',
        'counts["not_available"]': 'sum(value == "not_available" for value in draft.values())',
        'counts["uncertain_excluded"]': 'sum(value == "uncertain_excluded" for value in draft.values())',
        "', '.join(doubtful[:8])": ('", ".join(sorted(column for column, value in draft.items() '
                                    'if value == "uncertain_excluded")[:8])'),
    })
    return {
        **read_selected_python_literals(source, _DECISION_SUMMARY_LITERALS),
        "case_prediction_time": named_template(passages[1038], read_binding_fields(bindings, "guide_prediction_time_fields")),
        "availability_counts": named_template(passages[1060], available),
        "doubtful_columns": named_template(passages[1068], available),
        "cv_with_count": named_template(cv["then"], cv_fields),
        "cv_without_count": named_template(cv["else"], cv_fields),
        "preprocessing": named_template(passages[1129], read_binding_fields(bindings, "guide_preprocessing_fields")),
        "variant_count": named_template(passages[1161], read_binding_fields(bindings, "guide_variant_count_fields")),
        "final_count": named_template(passages[1210], _mapped_binding_fields(bindings, "guide_sealed_count_fields", {
            "_int(holdout, lang)": 'f"{holdout:,}"',
        })),
    }


def read_recommendation_copy(source: Source, english: list[dict], bindings: bytes) -> dict[str, str]:
    """Read the default regression recommendation reasons and their bound facts."""
    passages = {entry["line"]: entry["english"] for entry in english if entry["line"] in (702, 723, 829, 839)}
    return {
        **read_selected_python_literals(source, {
            673: "prediction_time", 691: "feature_availability", 697: "split", 706: "preparation",
            715: "model_variant", 732: "final_test", 847: "criterion_metric_choice",
        }),
        "split_folds": named_template(passages[702], read_binding_fields(bindings, "recommendation_fold_fields")),
        "error_metric": named_template(passages[723], _mapped_binding_fields(bindings, "recommendation_error_unit_fields", {
            '_unit_of(state) or "the unit of the target"': 'unit or "the unit of the target"',
        })),
        "criterion_minimum": named_template(passages[829], _mapped_binding_fields(bindings, "recommendation_minimum_fields", {
            "pct": 'round(100 * float(value["min_share"]))',
        })),
        "criterion_business_bar": named_template(passages[839], _mapped_binding_fields(bindings, "criterion_bar_fields", {
            'format_value(bar, "f1", "en")': 'fmt_number(bar, "f1")',
        })),
    }


def read_guide_copy(source: Source) -> dict:
    """Read the plan recap, guided proposal, and run follow-up wording."""
    assignments = _assignments(source)
    plan, = [value for key, value in _dictionary_items(assignments["PLAN_RECAP_WORDS"])
             if isinstance(key, ast.Name) and key.id == "EN"]
    bindings = _JOURNEY_MODULE.read_bytes()
    fields = read_binding_fields(bindings, "question_follow_up_fields")
    english = read_english_python(source)
    passages = {entry["line"]: entry["english"] for entry in english
               if entry["line"] in (1013, 1228, 1251, 1253, 1267, 1279, 1286, 1302, 1328, 1330)}
    met, not_met = [entry["english"]["value"] for entry in english if entry["line"] == 1010]
    tail = passages[1286]
    if tail["kind"] != "literal":
        raise ValueError("Unmapped guided proposal tail.")
    explanation = passages[1253]
    if explanation["kind"] != "literal" or explanation["value"].count("eight development rows") != 1:
        raise ValueError("Unmapped data-card sample explanation.")
    return {
        "plan": ast.literal_eval(plan),
        "guided_proposal_tail": tail["value"],
        "proposal": named_template(passages[1279], _mapped_binding_fields(bindings, "guide_proposal_fields", {
            "audience.decision_words(decision)": "_guide_decision_words(decision, audience)",
        })),
        "recommendation": named_template(passages[1267], read_binding_fields(bindings, "guide_recommendation_fields")),
        "recommendation_reasons": read_recommendation_copy(source, english, bindings),
        "scheduled_activity": named_template(passages[1302], _mapped_binding_fields(bindings, "guide_run_fields", {
            "audience.activity_words(activity)": "_guide_activity_words(activity, audience)",
            "on": "''",
        })),
        "data_card": {
            "sealed": named_template(passages[1228], _mapped_binding_fields(bindings, "guide_sealed_count_fields", {
                "_int(holdout, lang)": 'f"{holdout:,}"',
            })),
            "target": named_template(passages[1251], _mapped_binding_fields(bindings, "guide_target_fields", {
                "positive": 'f" ({unit})" if unit else ""',
            })),
            "explanation": explanation["value"].replace("eight development rows", "{sample_rows_in_words} development rows"),
        },
        "criterion_status": {
            **read_selected_python_literals(source, {1007: "final", 1009: "development"}),
            "met": met,
            "not_met": not_met,
            "line": named_template(passages[1013], read_binding_fields(bindings, "guide_criterion_status_fields")),
        },
        "decision_after_run": named_template(passages[1328], fields),
        "question_answered_by_run": named_template(passages[1330], fields),
        "options_notes": ast.literal_eval(_english_branch(assignments["OPTIONS_NOTES"])),
        "step_limits": read_english_pairs(source, "STEP_LIMITS"),
        "decision_summary": read_decision_summaries(source, bindings),
    }


def _mapped_binding_fields(bindings: bytes, name: str, expressions: dict[str, str]) -> dict[str, str]:
    fields = read_binding_fields(bindings, name)
    for legacy, ported in expressions.items():
        old = ast.dump(ast.parse(legacy, mode="eval").body)
        new = ast.dump(ast.parse(ported, mode="eval").body)
        fields[old] = fields.pop(new)
    return fields


def read_criterion_copy(source: Source) -> dict[str, str]:
    """Keep the regression criterion sentences and their original value formatting."""
    bindings = _JOURNEY_MODULE.read_bytes()
    passages = {entry["line"]: entry["english"] for entry in read_english_python(source)
                if entry["line"] in (368, 376, 379, 381, 387, 529, 665)}
    minimum = _mapped_binding_fields(bindings, "criterion_value_fields", {
        "pct": 'round(100 * value["min_share"])',
    })
    relative_minimum = named_template(passages[368], minimum)
    if relative_minimum != named_template(passages[381], minimum):
        raise ValueError("The pinned regression criterion summaries differ.")
    metric = read_binding_fields(bindings, "criterion_metric_fields")
    return {
        **read_selected_python_literals(source, _CRITERION_LITERALS),
        "relative_minimum": relative_minimum,
        "final_error": named_template(passages[376], metric),
        "out_of_fold_metric_error": named_template(passages[379], metric),
        "business_bar": named_template(passages[387], _mapped_binding_fields(bindings, "criterion_bar_fields", {
            'format_value(bar, "f1", "en")': 'fmt_number(bar, "f1")',
        })),
        "candidate": named_template(passages[529], _mapped_binding_fields(bindings, "criterion_option_fields", {
            "pct": "round(100 * f)",
            "u": 'f" {unit}" if unit else ""',
            "_num(1 - f, lang, 2)": 'fmt_number(1 - f, "f2")',
        })),
        "lead": named_template(passages[665], read_binding_fields(bindings, "criterion_unit_fields")),
        **read_criterion_proposal_copy(),
    }



def _approved_capture(filename: str, digest: str) -> dict:
    references = Path(__file__).resolve().parents[2] / "tests/fixtures/parity/reference-en"
    raw = (references / filename).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"The approved English capture changed: {filename}")
    return json.loads(raw)


def _approved_proposal(filename: str, digest: str) -> str:
    return _approved_capture(filename, digest)["summary"]["next_action"]["pause"]["proposal_text"]


def _proposal_slot(filename: str, digest: str, captured: str, field: str) -> str:
    proposal = _approved_proposal(filename, digest)
    if proposal.count(captured) != 1:
        raise ValueError(f"Cannot bind the proposal field in {filename}")
    return proposal.replace(captured, "{" + field + "}")


def read_criterion_proposal_copy() -> dict[str, str]:
    """Bind the captured Step 6 restatements from the approved English twin."""
    captures = (
        (
            "default", "06-success_criterion-pause.json",
            "223145c63890d6574a9de1dea40ec718cbe384b93ad2d6017d5a28420f8218f9",
            ", with the business bar of the brief, an error of at most ",
        ),
        (
            "alternate", "06-success_criterion-pause.20-percent.json",
            "5a5e8f229ece93816279a649a642c534d7e37540cb7fcbb7b7c5e37a5fb07ae9",
            " and at most ",
        ),
    )
    templates = {}
    for name, filename, digest, separator in captures:
        proposal = _approved_proposal(filename, digest)
        sentence, found, bar = proposal.removesuffix(".").partition(separator)
        if not (
            proposal.endswith(".") and found
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+)? [^ .]+", bar)
            and sentence.count("mean absolute error") == 1
        ):
            raise ValueError(f"Cannot bind the criterion proposal in {filename}")
        body, count = re.subn(r"\b[0-9]+%", "{minimum_percent}%", sentence)
        if count != 1:
            raise ValueError(f"Cannot bind the criterion minimum in {filename}")
        templates[f"{name}_proposal"] = body.replace("mean absolute error", "{metric}") + "{business}."
        templates[f"{name}_proposal_business"] = separator + "{business_bar} {unit}"
    return templates


def read_evidence_reply_values() -> dict:
    """Keep the old typed values' stable terms for recognizing restatements after replay."""
    availability = _approved_capture(
        "03-feature_availability-pause.change.json", "98486b7d3732f31a0af09f22ed3cf58cea88b477cf851d215863804c7990c255",
    )["before_proposal"]["default_value"]
    preparation = _approved_capture(
        "08-preprocessing-pause.change.json", "7f6978c41ad65ffc9918e827b7ca1eb6c83652cf777b8e0a66c99087adff7029",
    )["before_proposal"]["alternatives"][0]["value"]
    variants = _approved_capture(
        "12-model_variant-pause.change.json", "773fbcc4040eaa1d1af7f85318acbba49dbb5d5c8e07fdfeb5d5ee592928786a",
    )["before_proposal"]["default_value"]["variants"]
    # The names of the actual features are already in the recorded restatement.
    # The old receipt's provenance IDs are unnecessary to classify those words.
    preparation["motivated_by"] = []
    if preparation.pop("rare_category_min_rows") != 0:
        raise ValueError("The approved fixed preparation activates rare-category grouping.")
    for variant in variants:
        variant["question"] = variant["question"].replace("horsepower and weight", "")
    return {"feature_availability": availability, "preprocessing": preparation, "model_variant": {"variants": variants}}


def read_trial_bibliography(source: Source) -> dict[str, str]:
    """Retain source prose and bind the distinct bibliographic locators by name."""
    constants = _assignments(source)
    entries = {
        "one_se": ("ONE_SE_SOURCE", r"\((?P<year>[0-9]{4})\).*? (?P<edition>[0-9]+)nd ed\., §(?P<chapter>[0-9]+)\.(?P<section>[0-9]+)"),
        "optimism": ("OPTIMISM_SOURCE", r"\((?P<year>[0-9]{4})\).*? Annals of Applied Statistics "
                     r"(?P<volume>[0-9]+)\((?P<issue>[0-9]+)\): (?P<first_page>[0-9]+)-(?P<last_page>[0-9]+)"),
        "selection_note": ("SELECTION_NOTE", r"\(Bengio & Grandvalet (?P<year>[0-9]{4})\)"),
    }
    output = {}
    for name, (constant, locator) in entries.items():
        literal = ast.literal_eval(constants[constant])
        match = re.search(locator, literal)
        if match is None:
            raise ValueError(f"Unmapped trial bibliography for {name}.")
        template = literal
        for key in reversed(match.groupdict()):
            first, last = match.span(key)
            template = template[:first] + "{" + key + "}" + template[last:]
        if re.search(r"[0-9]", template) or template.format_map(match.groupdict()) != literal:
            raise ValueError(f"Unmapped trial bibliography for {name}.")
        output[name] = template
    return output


def read_trial_copy(source: Source) -> dict:
    """Select the regression variant labels and comparison advice."""
    text = source.content.decode("utf-8")
    functions = {node.name: node for node in ast.parse(text, source.path).body
                 if isinstance(node, ast.FunctionDef)}
    variants = functions["variant_words"]
    language_tables = [node for node in ast.walk(variants) if isinstance(node, ast.Dict)
                       and any(isinstance(key, ast.Constant) and key.value == "en" for key in node.keys)]
    regularisation, = language_tables
    templates = {
        kind: next(node.body[0].value for node in variants.body
                   if isinstance(node, ast.If) and _is_expression(node.test, f"kind == {kind!r}"))
        for kind in ("drop_group", "tuned")
    }
    if any(not isinstance(node, ast.IfExp) or not _is_expression(node.test, "lang == 'en'")
           for node in templates.values()):
        raise ValueError("Unmapped variant language branch.")
    separator = _assigned_expression(functions["value_words"].body, "sep")
    if not isinstance(separator, ast.IfExp) or not _is_expression(separator.test, "_lang(language) == 'en'"):
        raise ValueError("Unmapped variant list separator.")
    bindings = read_binding_fields(_JOURNEY_MODULE.read_bytes(), "dropped_group_fields")
    constants = _assignments(source)
    return {
        "family": ast.literal_eval(_english_branch(constants["FAMILY_WORDS"])),
        "bibliography": read_trial_bibliography(source),
        "grid_meanings": {family: grid["meaning"] for (family, task), grid in ast.literal_eval(constants["GRIDS"]).items()
                          if task == "regression"},
        "regularisation": ast.literal_eval(_english_branch(regularisation)),
        "drop_group": named_template(_english(templates["drop_group"].body, text), bindings),
        "tuned": ast.literal_eval(templates["tuned"].body),
        "last_separator": ast.literal_eval(separator.body),
        "contingency": read_trial_contingency_copy(functions["data_contingency"], text),
        "advice": {
            ast.literal_eval(key): ast.literal_eval(_english_branch(value))
            for key, value in _dictionary_items(constants["TEXTS"])
            if ast.literal_eval(key) != "draft.tuned.binary"
        },
    }


def read_trial_contingency_copy(function: ast.FunctionDef, source_text: str) -> dict[str, str]:
    """Keep the diagnostic-informed proposal wording with its recorded fields."""
    no_flags, = [node for node in function.body if isinstance(node, ast.If)
                 and _is_expression(node.test, "informed and not flags")]

    def message(statement: ast.Return) -> ast.expr:
        value = statement.value.elts[1]
        text, = [part for key, part in _dictionary_items(value) if ast.literal_eval(key) == "text"]
        return text

    named = ast.dump(_assigned_expression(function.body, "named"))
    fields = read_binding_fields(_JOURNEY_MODULE.read_bytes(), "variant_contingency_fields")
    fields[ast.dump(ast.Name(id="named", ctx=ast.Load()))] = fields.pop(named)
    return {
        "declared_after_evidence": ast.literal_eval(message(no_flags.body[0])),
        "diagnostic_explanation": named_template(_english(message(function.body[-1]), source_text), fields),
    }


def read_quality_verdict_copy(source: Source, bindings: bytes) -> dict:
    """Read the retained column verdict punctuation and parameter labels."""
    text = source.content.decode("utf-8")
    tree = ast.parse(text, source.path)
    function, = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "quality_verdicts"]
    loop, = [node for node in function.body if isinstance(node, ast.For) and _is_expression(node.iter, "order")]
    words = _assigned_expression(loop.body, "words")
    outcome = _assigned_expression(loop.body, "outcome")
    error = "Unmapped preparation verdict wording."
    if not (isinstance(outcome, ast.IfExp) and _is_expression(outcome.test, "given")
            and isinstance(outcome.body, ast.BinOp) and isinstance(outcome.body.op, ast.Add)):
        raise ValueError(error)
    joins = (words, outcome.body.right)
    if not all(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
               for node in joins):
        raise ValueError(error)
    check_separator, parameter_separator = (node.func.value for node in joins)
    if not isinstance(check_separator, ast.IfExp) or not _is_expression(check_separator.test, "lang != FR"):
        raise ValueError(error)

    line, = [node for node in ast.walk(loop) if isinstance(node, ast.JoinedStr)]
    parts = []
    for part in line.values:
        if isinstance(part, ast.FormattedValue) and isinstance(part.value, ast.Call):
            call = part.value
            if not (_is_expression(call.func, "_t") and len(call.args) == 3 and not call.keywords
                    and _is_expression(call.args[0], "lang")):
                raise ValueError(error)
            parts.append(call.args[1])
        else:
            parts.append(part)
    fields = read_binding_fields(bindings, "_draft_quality_verdict_fields")
    parameter_words = {}
    for key, localized in _dictionary_items(_assignments(source)["PARAMETER_WORDS"]):
        english, = [value for language, value in _dictionary_items(localized) if _is_expression(language, "EN")]
        parameter_words[ast.literal_eval(key)] = ast.literal_eval(english)
    return {
        "line": named_template(_english(ast.JoinedStr(values=parts), text), fields),
        "check_separator": ast.literal_eval(check_separator.body),
        "parameter_separator": ast.literal_eval(parameter_separator),
        "parameter_words": parameter_words,
    }


def read_preparation_copy(source: Source) -> dict:
    """Bind the reviewed preparation numerals to the effective rule and profile."""
    bindings = _JOURNEY_MODULE.read_bytes()
    passages = {entry["line"]: entry["english"] for entry in read_english_python(source)
                if entry["line"] in (203, 284, 334, 352, 375, 385, 401, 418, 484, 494, 504, 514, 523,
                                     564, 568, 570, 571, 580, 636, 641, 658, 686, 699, 744, 811)}
    tail = named_template(passages[375], read_binding_fields(bindings, "draft_tail_cap_fields"))
    outside = named_template(passages[385], read_binding_fields(bindings, "draft_range_cap_fields"))
    missing = named_template(passages[484], _mapped_binding_fields(bindings, "draft_missing_rule_fields", {
        "_num(100 * share, lang, 1)": '_draft_number(100 * share, "f1")',
        '"≥" if share >= MISSING_MIN_SHARE else "<"': '"≥" if share >= minimum_share else "<"',
    }))
    skew = named_template(passages[494], _mapped_binding_fields(bindings, "draft_skew_rule_fields", {
        "_num(float(skew), lang)": '_draft_number(float(skew), "f2")',
        '"≥" if skew >= SKEW_LOG_MIN else "<"': '"≥" if skew >= skew_limit else "<"',
    }))
    tail_rule = named_template(passages[504], _mapped_binding_fields(bindings, "draft_tail_rule_fields", {
        "_num(float(top), lang)": '_draft_number(float(top), "f2")',
        "_num(float(bound), lang)": '_draft_number(float(bound), "f2")',
    }))
    rare = passages[523]
    if rare["kind"] != "if" or rare["condition"] != "count":
        raise ValueError("Unmapped preparation category count condition.")
    rare_fields = read_binding_fields(bindings, "draft_rare_fields")
    column_fields = read_binding_fields(bindings, "draft_column_fields")
    summary_fields = read_binding_fields(bindings, "draft_summary_column_fields")
    summary_lines = {
        "rare_categories": 564, "missing_indicator": 568, "cap_declared_range": 570, "signed_log": 571,
    }
    constants = _assignments(source)
    pipeline, = [value for key, value in _dictionary_items(constants["PIPELINE_SENTENCE"])
                 if isinstance(key, ast.Name) and key.id == "EN"]
    recommendation = named_template(passages[580], _mapped_binding_fields(bindings, "draft_summary_fields", {
        '_summary(draft["reasons"], lang)': '_draft_summary(draft["reasons"], summary_copy)',
    }))
    signal_fields = read_binding_fields(bindings, "draft_signal_fields")
    exploration = passages[284]
    if exploration["kind"] != "add" or exploration["right"]["kind"] != "if" or exploration["right"]["condition"] != "reads_target":
        raise ValueError("Unmapped exploration target-read branch.")
    exploration_fields = _mapped_binding_fields(bindings, "draft_exploration_fields", {
        "named": '_guide_activity_words(f"{activity}:{column}" if column else activity, audience)',
    })
    exploration_prefix = named_template(exploration["left"], exploration_fields)
    family_words, = [value for key, value in _dictionary_items(constants["JUNIOR_WORDS"]) if _is_expression(key, "EN")]
    reasons, = [value for key, value in _dictionary_items(constants["NOT_OFFERED"].elts[0])
                if ast.literal_eval(key) == "why"]
    reason, = [ast.literal_eval(value) for key, value in _dictionary_items(reasons) if _is_expression(key, "EN")]
    family_fields = {ast.dump(ast.parse(expression, mode="eval").body): key for expression, key in (
        ("NOT_OFFERED[0]['why'][EN][:1].lower()", "reason_initial"),
        ("NOT_OFFERED[0]['why'][EN][1:]", "reason_rest"),
    )}

    def replace(copy: str, literal: str, fields: str) -> str:
        if copy.count(literal) != 1:
            raise ValueError("Unmapped preparation-rule numerals.")
        return copy.replace(literal, fields)

    quantiles = "0.005 and 0.995"
    cap_fields = "{cap_lower:g} and {cap_upper:g}"
    return {
        **read_selected_python_literals(source, {
            527: "no_change", 534: "drafted_prefix", 587: "unchanged_reason",
            603: "without_transformation", 604: "comparison_reason",
            644: "look_explanation", 656: "variant_fallback",
            689: "calibration_signal", 696: "diagnostic_signal_fallback",
        }),
        "distribution_first": named_template(passages[203], column_fields),
        "exploration_target": exploration_prefix + named_template(exploration["right"]["then"], {}),
        "exploration_no_target": exploration_prefix + named_template(exploration["right"]["else"], {}),
        "rare_categories": named_template(passages[334], read_binding_fields(bindings, "draft_group_fields")),
        "missing_indicator": named_template(passages[352], read_binding_fields(bindings, "draft_imputation_fields")),
        "extreme_tail": replace(replace(tail, "99 %", "{tail_percent} %"), quantiles, cap_fields),
        "outside_range": replace(outside, quantiles, cap_fields),
        "strong_skew": named_template(passages[401], column_fields),
        "skewed_distribution": named_template(passages[418], column_fields),
        "missing_check": replace(missing, " 5%", " {minimum_share_percent}%"),
        "skew_check": replace(skew, " 1", " {skew_limit:g}"),
        "tail_check": replace(tail_rule, " 3 × q99 ", " {tail_multiplier:g} × q{tail_percent} "),
        "range_check": named_template(passages[514], read_binding_fields(bindings, "draft_outside_fields")),
        "rare_check_some": named_template(rare["then"], rare_fields),
        "rare_check_none": named_template(rare["else"], rare_fields),
        "quality_verdict": read_quality_verdict_copy(source, bindings),
        "summary": {rule: named_template(passages[summary_lines[rule]], summary_fields)
                    for rule in ast.literal_eval(constants["RULES"])},
        "prepared_recommendation": recommendation,
        "pipeline": replace(ast.literal_eval(pipeline), "0/1", "{inactive}/{active}"),
        "target_looks": named_template(passages[636], read_binding_fields(bindings, "draft_look_fields")),
        "motivating_analyses": named_template(passages[641], read_binding_fields(bindings, "draft_motivating_fields")),
        "variant_explanation": named_template(passages[658], read_binding_fields(bindings, "draft_variant_name_fields")),
        "interaction_signal": named_template(passages[686], _mapped_binding_fields(bindings, "draft_interaction_fields", {
            "_join(interaction, lang)": "_join_guide_words(interaction)",
        })),
        "ebm_question": named_template(passages[699], signal_fields),
        "ebm_recommendation": named_template(passages[744], signal_fields),
        "family_words": ast.literal_eval(family_words),
        "family_summary": named_template(passages[811], family_fields).format(
            reason_initial=reason[:1].lower(), reason_rest=reason[1:],
        ),
    }


def _report_spans(node: ast.AST, pattern: str) -> list[str]:
    return [text for item in ast.walk(node) if isinstance(item, ast.Constant) and isinstance(item.value, str)
            for text in re.findall(pattern, item.value)]


def read_report_html_copy(source: Source) -> dict:
    """Read the retained table headings and annex phrases from the markup literals."""
    text = source.content.decode("utf-8")
    functions = {node.name: node for node in ast.parse(text, source.path).body
                 if isinstance(node, ast.FunctionDef)}
    headings = r"<th>([^<>]+)</th>"
    availability, = _report_spans(functions["_availability_table"].body[-1].value, headings)
    comparison = _report_spans(functions["_comparison_rows"].body[-1].value, headings)
    model_metrics, = _report_spans(
        functions["_model_comparison"], r'<table class="metrics"><thead><tr><th>([^<>]+)</th>',
    )
    facts = functions["_facts"]
    source_prefix, = set(_report_spans(facts, r'<span class="small">([^<>]*)$'))
    facts_body = facts.body[-1].value
    fact_note, = _report_spans(facts_body, r"<p>([^<>]+)</p>")
    structure, = _report_spans(facts_body, r"<h3>([^<>]+)</h3>")
    missing_fact = _assigned_expression(ast.walk(facts), "shown")
    result_question, = _report_spans(functions["_result_block"], r"<strong>([^<>]+)</strong>")
    history = functions["_history"]
    history_title, = _report_spans(history.body[-1].value, r"<h2>([^<>]+)</h2>")
    history_note, = _report_spans(history.body[-1].value, r"<p>([^<>]+)</p>")
    drift = ast.literal_eval(_assigned_expression(history.body, "drift_text").body)
    drift_label, drift_body = re.fullmatch(r"<p><strong>([^<>]+)</strong>([^<>]+)</p>", drift).groups()
    residuals = functions["_residuals"]
    model_headings, = [node for node in ast.walk(residuals) if isinstance(node, ast.JoinedStr)
                       and any(isinstance(part, ast.Constant) and ": mean residual</th>" in part.value
                               for part in node.values)]
    fields = _mapped_binding_fields(_JOURNEY_MODULE.read_bytes(), "report_model_fields", {
        "e(_model_name(m))": "model_label",
    })
    residual_model_columns = re.findall(headings, named_template(_english(model_headings, text), fields))
    grouped_table, = [node for node in ast.walk(residuals) if isinstance(node, ast.JoinedStr)
                      and any(isinstance(part, ast.Constant) and '<table class="residuals-by"' in part.value
                              for part in node.values)]
    small_count = _assigned_expression(ast.walk(residuals), "small")
    if not isinstance(small_count, ast.IfExp) or not _is_expression(small_count.test, 'group.get("small_count")'):
        raise ValueError("Unmapped report residual group size branch.")
    annex = list(ast.walk(functions["_annex"]))
    result_meta = _assigned_expression(annex, "meta")
    exposure = _assigned_expression(annex, "exp")
    partition_prefix, = _report_spans(result_meta, r'<p class="small">([^<>]*)$')
    fingerprint_prefix, = _report_spans(result_meta, r"^(; [^<>]*)$")
    purposes_prefix, = _report_spans(exposure, r"<p>([^<>]*)$")
    selection_prefix, = _report_spans(exposure, r"^\. ([^<>]*)$")
    partition, = [node for node in ast.walk(result_meta)
                  if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)
                  and _is_expression(node.values[0], 'item["partition"]')]
    purposes, = [node for node in ast.walk(exposure)
                 if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)]
    selection, = [node for node in ast.walk(exposure)
                  if isinstance(node, ast.IfExp) and _is_expression(node.test, "used")]
    return {
        "availability_column": availability,
        "model_metrics_column": model_metrics,
        "comparison_columns": comparison,
        "facts": {"source_prefix": source_prefix, "note": fact_note, "structure": structure,
                  "missing": ast.literal_eval(missing_fact.body)},
        "result_question": result_question,
        "history": {"title": history_title, "note": history_note, "drift": {"label": drift_label, "body": drift_body}},
        "residual_model_columns": residual_model_columns,
        "grouped_residuals": {
            "columns": _report_spans(grouped_table, headings),
            "small_count": ast.literal_eval(small_count.body),
        },
        "annex": {
            "partition_prefix": partition_prefix, "fingerprint_prefix": fingerprint_prefix,
            "purposes_prefix": purposes_prefix, "selection_prefix": selection_prefix,
            "partition_missing": ast.literal_eval(partition.values[1]),
            "purposes_missing": ast.literal_eval(purposes.values[1]),
            "selection_used": ast.literal_eval(selection.body),
            "selection_unused": ast.literal_eval(selection.orelse),
        },
    }


def read_report_title_copy(lesson: Source, cite: Source) -> dict[str, str]:
    """Read the report's document and citation titles separately from markup."""
    text = lesson.content.decode("utf-8")
    functions = {node.name: node for node in ast.parse(text, lesson.path).body
                 if isinstance(node, ast.FunctionDef)}
    short = _english(functions["_short_titles"].body[-1].value.args[0].body, text)
    tag, *attribute = short["parts"]
    if tag["kind"] != "hole" or tag["expression"] != "m.group(0)":
        raise ValueError("Unmapped short citation title placement.")
    short["parts"] = attribute
    cite_text = cite.content.decode("utf-8")
    citer, = [node for node in ast.parse(cite_text, cite.path).body
              if isinstance(node, ast.ClassDef) and node.name == "Citer"]
    num, = [node for node in citer.body if isinstance(node, ast.FunctionDef) and node.name == "num"]
    full = _assigned_expression(num.body, "title")
    bindings = _JOURNEY_MODULE.read_bytes()
    short_fields = _mapped_binding_fields(bindings, "report_citation_fields", {"m.group(1)[:12]": "result_id[:12]"})
    full_fields = _mapped_binding_fields(bindings, "report_citation_fields", {
        "html.escape(rid)": "result_id",
        "html.escape(path)": "path",
    })
    document_fields = _mapped_binding_fields(bindings, "report_document_title_fields", {
        'view["case"].get("id", "")': "workload_id",
    })
    pattern = r' title="([^"]+)"'
    return {
        "citation_short": re.fullmatch(pattern, named_template(short, short_fields)).group(1),
        "citation_full": re.fullmatch(pattern, named_template(_english(full.body, cite_text), full_fields)).group(1),
        "document": named_template(_english(_assigned_expression(functions["edition"].body, "title"), text), document_fields),
    }


def read_report_trial_sentences(source: Source) -> dict[str, str]:
    """Read the trial sentences without their report markup."""
    text = source.content.decode("utf-8")
    functions = {node.name: node for node in ast.parse(text, source.path).body
                 if isinstance(node, ast.FunctionDef)}
    bindings = _JOURNEY_MODULE.read_bytes()

    def sentence(function: str, opening: str, skip: int, binding: str, fields: dict[str, str]) -> str:
        expression, = [node for node in ast.walk(functions[function])
                       if isinstance(node, ast.JoinedStr) and node.values
                       and isinstance(node.values[0], ast.Constant) and node.values[0].value == opening]
        visible = ast.JoinedStr(values=expression.values[skip:])
        return named_template(_english(visible, text), _mapped_binding_fields(bindings, binding, fields))

    budget = sentence("section", '<p data-budget="', 3, "report_trial_budget_fields", {
        'e(lab["budget"])': "label",
        'e(lab["budget_text"])': "description",
        '_lit("structure", budget.get("used"))': 'budget.get("used")',
        '_lit("structure", budget.get("max"))': 'budget.get("max")',
    })
    feature_flag = sentence("_shortlist", '<li data-check="', 3, "report_trial_feature_flag_fields", {
        'e(CHECK_WORDS[lang][key])': "label",
        '_lit("identifier", c.get("feature", ""), "code")': 'check.get("feature", "")',
        '_num(citer, rid, ["linear_checks", key, str(i), "p_value"], "f4")': "p_value",
    })
    calibration_flag = sentence(
        "_shortlist", '<li data-check="calibration_slope">', 1, "report_trial_calibration_flag_fields", {
            'e(CHECK_WORDS[lang]["calibration_slope"])': "label",
            '_num(citer, rid, ["linear_checks", "calibration_slope", "slope"], "f2")': "slope",
        },
    )
    selection_pick = sentence("_selection", '<p data-one-se="', 3, "report_trial_pick_fields", {
        'e(lab["one_se"])': "rule_label",
        'e(lab["pick"])': "pick_label",
        'e(_name(pick.get("slot"), pick.get("words"), lab))': "picked_configuration",
        'e(lab["best"])': "best_label",
        'e(_name(best.get("slot"), best.get("words"), lab))': "best_configuration",
        'e((one.get("texts") or {}).get(lang) or "")': "rule_text",
        '_lit("message", one.get("source") or "")': "one_se_source",
    })
    selection_optimism = sentence(
        "_selection", '<p data-optimism="estimate"><strong>', 1, "report_trial_optimism_fields", {
            'e(lab["optimism"])': "optimism_label",
            '_num(citer, rid, ["model_selection", "optimism", "estimate"], fmt)': "estimate",
            'e((opt.get("texts") or {}).get(lang) or "")': "optimism_text",
            '_lit("message", opt.get("source") or "")': "optimism_source",
        },
    )

    def selection_text(markup: str) -> str:
        visible = re.fullmatch(r'([^<>]+)</strong>([^<>]+)<span class="small">([^<>]+)</span></p>', markup)
        if visible is None:
            raise ValueError("Unmapped trial selection sentence markup.")
        return "".join(visible.groups())

    family_loop, = [node for node in functions["_shortlist"].body if isinstance(node, ast.For)]
    exclusion = _assigned_expression(family_loop.body, "mark")
    if (not isinstance(exclusion, ast.IfExp) or not _is_expression(exclusion.test, "f.get('allowed')")
            or not _is_expression(exclusion.body, "''")):
        raise ValueError("Unmapped trial shortlist exclusion condition.")
    exclusion_fields = _mapped_binding_fields(bindings, "report_trial_exclusion_fields", {
        'e(lab["excluded"])': "excluded_label",
        'e(f.get("excluded_reason") or "")': 'family.get("excluded_reason") or ""',
    })

    prefix, detail = re.fullmatch(r"([^<>]+)</strong>([^<>]+)", budget).groups()
    return {
        "selection_pick": selection_text(selection_pick),
        "selection_optimism": selection_text(selection_optimism),
        "family_exclusion": named_template(_english(exclusion.orelse, text), exclusion_fields),
        "budget": prefix + detail,
        "feature_flag": re.fullmatch(r"([^<>]+)</li>", feature_flag).group(1),
        "calibration_flag": re.fullmatch(r"([^<>]+)</li>", calibration_flag).group(1),
    }


def read_report_engine_copy(narrative: Source, trials: Source, html: Source) -> dict:
    """Read the report-specific brief and comparison labels authored outside YAML."""
    brief = ast.literal_eval(_english_branch(_assignments(narrative)["BRIEF_LABELS"]))
    trials_constants = _assignments(trials)
    labels = ast.literal_eval(_english_branch(trials_constants["LABELS"]))
    labels.pop("legacy")
    labels["metric"] = {"mae": labels["metric"]["mae"]}
    return {
        "brief": brief,
        "trials": labels,
        "trial_sentences": read_report_trial_sentences(trials),
        "diagnostic_checks": ast.literal_eval(_english_branch(trials_constants["CHECK_WORDS"])),
        "variant_names": ast.literal_eval(_assignments(html)["MODEL_NAMES_EXTRA"]),
        "html": read_report_html_copy(html),
    }


def _approved_pause_copy(filename: str, digest: str) -> dict[str, str]:
    action = _approved_capture(filename, digest)["summary"]["next_action"]
    return {"restatement": action["pause"]["proposal_text"], "digest": action["junior_digest"]}


def _approved_split_work() -> dict[str, str]:
    chat = _approved_capture("04-split.chat.json", "740f59feecf710da9c1f9fdb553204237c66a59b4fe82672ccec76f5a7d133f6")
    progress, panel = (part["text"] for part in chat[-1]["parts"] if part["k"] == "eng")
    return {"progress": progress, "panel": panel}


def _approved_feature_observation_unit() -> str:
    chat = _approved_capture("03-feature_availability.chat.json",
                             "f5720835761604c39b3f9e5d4cd622bd962f257c55978950bd845882de27102f")
    picker, = (turn for turn in chat if turn.get("kind") == "decision")
    prefix = "The case describes one row as: "
    context, = (part["text"] for part in picker["explain"] if part["text"].startswith(prefix))
    unit, separator, _ = context.removeprefix(prefix).partition(". For each variable")
    if not separator or not unit:
        raise ValueError("The approved feature explanation must state its observation unit.")
    return unit


def _approved_preparation_chat_copy(preparation: dict) -> dict[str, str]:
    chat = _approved_capture("08-preprocessing.chat.json", "32b6e2ff266816c18f582428da65e7a6b37955f762844bb44be743a5391964d7")
    label = preparation["without_transformation"]
    why = preparation["comparison_reason"]
    option, = (part["text"] for part in chat[0]["parts"] if part.get("text", "").endswith(f"{label}: {why}"))
    title, = (part["fold"] for part in chat[0]["parts"] if part.get("fold"))
    return {
        "comparison_option": option.removesuffix(f"{label}: {why}") + "{label}: {why}",
        "quality_fold_title": title,
    }


def _approved_data_card_fold_title() -> str:
    """The title of step 1's data card fold, the replay's translated label (docs/parity/translated.md)."""
    chat = _approved_capture("01-discover_data.chat.json", "0851a4de41e1ead5f6e815f72021820aa19dfa9d7f2f0716bf05954e7c7ce72d")
    title, = (part["fold"] for turn in chat if turn["t"] == "agent" for part in turn["parts"] if part.get("fold"))
    return title


def _approved_structural_work() -> dict[str, str]:
    chat = _approved_capture("07-structural_eda.chat.json", "df80880ae2346b6e08305771232c2bae1289f783643abf93d1d6c520a89d84e0")
    turn, = chat
    quality, distribution, panel = (part["text"] for part in turn["parts"] if part["k"] == "eng")
    return {"quality": quality, "distribution": distribution, "panel": panel}


def _approved_training_work() -> dict:
    chat = _approved_capture("09-train_eda.chat.json", "04686c56fc745b59ecd0e5dd75164d8d1b294fca714402393280fde98c8839ba")
    running = _approved_capture("09-train_eda-run.json", "043f0305778867172a73087ccfee4039fd8169136bca99e0741356dd26b68343")
    read = _approved_capture("10-train_eda-read.json", "00bdd819f7ed5508f7d84519a46447b3287df30299192fc4a15b403ba0bbab98")
    parts = [part["text"] for part in chat[0]["parts"] if part["k"] == "eng"]
    explanations = [part["text"] for part in chat[-1]["explain"] if part["k"] == "eng"]
    target = explanations[1].removeprefix("The target is: ").partition(". Exploration reads ")[0]
    before_mean, between, after_sd = re.split(r"[0-9]+\.[0-9]+", explanations[3])
    action = read["summary"]["next_action"]
    return {
        "progress": [part for part in parts if part.startswith("Next: ")],
        "panel": parts[-1],
        "run_question": running["summary"]["next_action"]["pause"]["question"],
        "read_question": action["pause"]["question"],
        "read_digest": action["junior_digest"],
        "target_fact": target,
        "interpretation": (
            f"{before_mean}{{{{slot:eda.target_summary:mean|f2}}}}{between}"
            f"{{{{slot:eda.target_summary:sd|f2}}}}{after_sd}"
        ),
    }


def _approved_comparison_work() -> dict:
    """Steps 10 to 12: the progress lines, panel lines and restatements of the approved English twin (T19b)."""
    models = _approved_capture("10-models.chat.json", "d696ad746612bcc5a1d24483912aafcc187ccf1dd970295765b220caaa956705")
    variants = _approved_capture("11-model_variant.chat.json", "26f789f8ddb560c1070ec6fb211b654e41ebd3a44dc06753aaf98efd75ab7b1d")
    choice = _approved_capture("12-model_choice.chat.json", "7094fb2fb57dd59645a571e7c0531620740aada3277b32d34fb09a62cd0e070a")
    model_lines = [part["text"] for part in models[0]["parts"] if part["k"] == "eng"]
    variant_lines = [part["text"] for part in variants[-1]["parts"] if part["k"] == "eng"]
    choice_lines = [part["text"] for part in choice[0]["parts"] if part["k"] == "eng"]
    digest = next(part["text"] for part in variants[0]["parts"] if part["text"].startswith("Variant: "))
    captured = "the shape of horsepower and weight"
    if digest.count(captured) != 1:
        raise ValueError("Cannot bind the variant signal in 11-model_variant.chat.json")
    restatements = {
        value: _approved_proposal(name, digest_)
        for value, name, digest_ in (
            ("linear", "14-model_choice-pause.json", "edc9eb236a5659bcd118811fe904bb7489e49ab0051aa2fb2beee16a23fdc386"),
            ("ebm", "14-model_choice-pause.ebm.json", "e71b5b8258bbe0294978cc0dc881939815cad9056e57318f4386987f24f820fb"),
            ("mean_baseline", "14-model_choice-pause.reference.json",
             "bf74710d931eceb3d6195213eadfdea741c6a1a45af5a4b21895336624cbab0b"),
        )
    }
    return {
        "models": {"progress": model_lines[:-1], "panel": model_lines[-1]},
        "variants": {"progress": variant_lines[:-1], "panel": variant_lines[-1], "signal": "the shape of {features}"},
        "model_choice": {"progress": choice_lines, "restatements": restatements, **_approved_choice_explanation(choice)},
    }


# Step 12's "Explain first" in the approved twin: the Workload's intended use, and the interpretation with the old engine's literal
# spacing around each cited figure (as D-517 keeps it at step 9). The figures become the slots of `steps.json`.
_CHOICE_SLOTS = (
    "deltas.[fit.linear].mae.point", "deltas.[fit.linear].mae.low", "deltas.[fit.linear].mae.high", "models.[fit.linear].mean_residual",
)


def _approved_choice_explanation(choice: list) -> dict[str, str]:
    picker = next(turn for turn in choice if turn.get("kind") == "decision")
    texts = [part["text"] for part in picker["explain"] if part["k"] == "eng"]
    prefix = "The intended use is: "
    context, = (text for text in texts if text.startswith(prefix))
    intended_use, separator, _ = context.removeprefix(prefix).partition(". A model is adopted")
    interpretation, = (text for text in texts if text.startswith("The linear model's MAE minus the baseline's is "))
    pieces = re.split(r"-?[0-9]+\.[0-9]+", interpretation)
    if not separator or not intended_use or len(pieces) != len(_CHOICE_SLOTS) + 1:
        raise ValueError("Cannot bind the model choice's explanation in 12-model_choice.chat.json")
    slotted = pieces[0] + "".join(
        f"{{{{slot:evaluate.regression:{slot}|f2}}}}{piece}" for slot, piece in zip(_CHOICE_SLOTS, pieces[1:])
    )
    return {"intended_use": intended_use, "interpretation": slotted}


def _approved_conclusion_work() -> dict:
    """Steps 13 and 14 and the end: restatements, progress and panel lines of the approved English twin (T19b)."""
    opening = _approved_capture("13-final_test.chat.json", "a0c6f363c2da688d75e777315ace0cb496c10aa223c8d1273f65f96ed0c96cb2")
    done = _approved_capture("18-done.json", "c3becec4f732e8a4d6bf97a0e8a31f95f5815fa562ee2b8ae6780b858a374069")
    progress, panel = (part["text"] for part in opening[-1]["parts"] if part["k"] == "eng")
    linear = _approved_proposal("17-conclusion-pause.json", "40918d21ff3c3d78b71fb712d79edcd048260c754b1ef5dc157348dafdbac7cb")
    text = done["summary"]["decisions"]["conclusion"]["value"]["text"]
    for captured, sentence in (("2.88", linear), ("2.88", text), ("80", text)):
        if sentence.count(captured) != 1:
            raise ValueError("Cannot bind the conclusion's figures")
    return {
        "final_test": {
            "restatement": _approved_proposal(
                "16-final_test-pause.json", "de113e21b308e4e38c9234301b56559578bb8abfae9f58dcf7c2dd30bf7c7563",
            ),
            "progress": progress, "panel": panel,
        },
        "conclusion": {
            "restatements": {
                "adopt_model": linear.replace("2.88", "{final_mae}"),
                "keep_baseline": _approved_proposal(
                    "17-conclusion-pause.keep-reference.json",
                    "f9476faa59b3227d46784a15795037e6f46cf76af48a21029e2131b6bd7b4911",
                ),
                "inconclusive": _approved_proposal(
                    "17-conclusion-pause.do-not-conclude.json",
                    "bb339a5943a65c4123a9bfa0a8e77ed8a0cf1aac6d8e1d2a75ba26f0e4f9f7cb",
                ),
            },
            "text": text.replace("2.88", "{final_mae}").replace("80", "{sealed_rows}"),
        },
    }


def static_catalogs(sources: list[Source]) -> dict[str, dict]:
    sources = {source.path: source for source in sources}
    feature_capture = _approved_capture(
        "03-feature_availability-pause.json", "86efcfa0551f21424c80c5bcd6ae6a6c04c38d8cb127b2848e27991c16a8f2b4",
    )["summary"]["next_action"]
    metric_file = "05-error_metric-pause.json"
    metric_digest = "a1808a8f7f1acb0c0b2f133a2a247649f686ed533e398fe3ed8369cfb7434b20"
    preparation = read_preparation_copy(sources[f"{_ENGINE}/drafts.py"])
    catalogs = {kind: static_catalog(sources[f"{_CONTENT}/{kind}.yaml"]) for kind in _STATIC_FILES}
    catalogs["lesson"] = lesson_catalog(sources[f"{_CONTENT}/lesson.yaml"], sources[f"{_CONTENT}/report.yaml"])
    catalogs["lesson"]["data"]["engine"] = read_report_engine_copy(
        sources[f"{_ENGINE}/render_narrative.py"],
        sources[f"{_ENGINE}/render_trials.py"],
        sources[f"{_ENGINE}/render_html.py"],
    )
    catalogs["lesson"]["data"]["engine"]["titles"] = read_report_title_copy(
        sources[f"{_ENGINE}/render_lesson.py"], sources[f"{_ENGINE}/cite.py"],
    )
    catalogs["steps"]["data"]["engine"] = read_engine_step_texts(sources[f"{_ENGINE}/state.py"])
    catalogs["texts"] = {
        "schema_version": "journey-content/1",
        "language": "en",
        "kind": "texts",
        "data": {
            "yaml": {
                PurePosixPath(name).stem: select_content(name, read_english_yaml(sources[f"{_CONTENT}/{name}"]))
                for name in _SELECTORS
            },
            "python": {
                "duplicate_rows": read_duplicate_texts(sources[f"{_ENGINE}/junior.py"]),
                "legacy_zero_copy": read_legacy_zero_copy(sources[f"{_ENGINE}/junior.py"]),
                "after_study": read_after_study_copy(sources[f"{_ENGINE}/after_study.py"]),
                "handoff": read_handoff_copy(sources[f"{_ENGINE}/cmd_export.py"], sources[f"{_ENGINE}/view.py"]),
                "statements": read_statement_copy(sources[f"{_ENGINE}/statements.py"]),
                "sample_ledger": {"note": read_sample_note(sources[f"{_ENGINE}/exposure.py"])},
                "automation": read_automation_copy(
                    sources[f"{_ENGINE}/automation_words.py"], sources[f"{_ENGINE}/automation.py"],
                ),
                "pickers": read_junior_pickers(sources[f"{_ENGINE}/junior.py"]),
                "guide": read_guide_copy(sources[f"{_ENGINE}/junior.py"]),
                "trials": {
                    **read_trial_copy(sources[f"{_ENGINE}/trials.py"]),
                    "tuned_ebm_proposal": _proposal_slot(
                        "12-model_variant-pause.json", "7ddb7eb9f95bdd85f2c6fa4b219c39736b45023c6042a4fee8cddebcfb50b6e7",
                        "horsepower and weight", "features",
                    ),
                },
                "adoption": read_adoption_copy(sources[f"{_ENGINE}/preconditions.py"]),
                "opening": read_opening_copy(sources[f"{_ENGINE}/opening.py"]),
                "remedy": read_remedy_copy(sources[f"{_ENGINE}/feasibility.py"]),
                "activity_labels": read_activity_label_copy(sources[f"{_ENGINE}/texts.py"]),
                "data_drawer": read_data_drawer_copy(
                    sources[f"{_ENGINE}/cmd_data.py"], sources[f"{_ENGINE}/assurance.py"], sources[f"{_ENGINE}/junior.py"],
                ),
                "data_card_text": {
                    **read_data_card_text(sources[f"{_ENGINE}/cmd_data.py"], sources[f"{_ENGINE}/junior.py"]),
                    "fold_title": _approved_data_card_fold_title(),
                },
                "preparation": {
                    **preparation,
                    **_approved_preparation_chat_copy(preparation),
                    "signed_log_proposal": _proposal_slot(
                        "08-preprocessing-pause.json", "56f628ef9b22c3b38bb435ce01dc926fb22b22b6101be66c8578bd57da0c88de",
                        "horsepower", "feature",
                    ),
                },
                "companion": {
                    **read_companion_copy(sources[f"{_ENGINE}/companion_env.py"]),
                    **read_companion_figures(sources[f"{_ENGINE}/companion_env.py"]),
                },
                "progress": read_progress_copy(sources[f"{_ENGINE}/progress.py"]),
                "defensibility": {
                    **read_defensibility_copy(sources[f"{_ENGINE}/panel_digest.py"]),
                    "limits": {
                        **read_state_limits(sources[f"{_ENGINE}/state.py"]),
                        **read_view_limits(sources[f"{_ENGINE}/view.py"]),
                    },
                },
                "headlines": read_path_headlines(sources[f"{_ENGINE}/junior.py"], sources[f"{_ENGINE}/panel_digest.py"]),
                "prediction_time_pause": _approved_pause_copy(
                    "02-prediction_time-pause.json",
                    "4580d2d6d5b4365e9683aa56a1c1bb1b0fd78ecacf65b35a068a399306c64e7a",
                ),
                "split_pause": {
                    **_approved_pause_copy(
                        "04-split-pause.json",
                        "7bcaf6752ee32f881a6eb69195fd87e3b3cf5fb276695e9824bbc97ad5ae7075",
                    ),
                    # Neither the twin nor the old engine has this text. Spec v2 §4.1: "Only the split has no alternative
                    # in the chat: the guide relays `pause.change_note` (a new revision of the Workload; a person makes it)."
                    "change_note": "A changed split needs a new revision of the Workload; a person makes it.",
                },
                "split_work": _approved_split_work(),
                "structural_work": _approved_structural_work(),
                "training_work": _approved_training_work(),
                "comparison_work": _approved_comparison_work(),
                "conclusion_work": _approved_conclusion_work(),
                "guidance": read_english_pairs(sources[f"{_ENGINE}/guidance.py"], "OPTION_LABELS"),
                # Parity v1 §4.2 specifies the receipt around the old engine's value and basis.
                "recorded_decision": {
                    "card": 'Recorded · {step_name} · {restatement} · your words: "{words}" · {basis} · guided · '
                            '{mode} in the chat, relayed, not authenticated',
                    "picked": "picked",
                    "typed": "typed",
                    "endorsed": "endorsed",
                    "restated": "restated",
                    "evidence_values": read_evidence_reply_values(),
                },
                "availability": read_english_pairs(sources[f"{_ENGINE}/case_display.py"], "REASONS"),
                "audience": {
                    **read_audience_copy(sources[f"{_ENGINE}/audience.py"]),
                    "activity_variants": read_activity_variant_copy(sources[f"{_ENGINE}/audience.py"]),
                    "guide_status": read_guide_status_copy(sources[f"{_ENGINE}/audience.py"]),
                },
                "criterion": read_criterion_copy(sources[f"{_ENGINE}/criterion.py"]),
                "feature_and_measure_proposals": {
                    "feature_availability": feature_capture["pause"]["proposal_text"],
                    "feature_observation_unit": _approved_feature_observation_unit(),
                    "error_metric": _proposal_slot(
                        metric_file, metric_digest,
                        "mean absolute error (MAE)", "measure",
                    ).replace("in mpg,", "in {unit},"),
                },
            },
            "panel": {name: read_panel_copy(sources[f"{_COPY}/{name}.js"], include_reference_copy=True)
                      for name in _PANEL_COPY},
        },
    }
    return catalogs


def main() -> int:
    """Regenerate or check the static T06 catalogs and their source manifest."""
    from jsonschema import Draft202012Validator

    parser = argparse.ArgumentParser(description=main.__doc__, allow_abbrev=False)
    parser.add_argument("--old-hypotrail", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, metavar="FILE",
                        help="Verify or regenerate the source manifest using its reviewed dispositions.")
    parser.add_argument("--dispositions", type=Path, metavar="FILE",
                        help="Read initial reviewed dispositions from this JSON map.")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.dispositions and not args.manifest:
        parser.error("--dispositions requires --manifest.")

    old = args.old_hypotrail.resolve()
    output = args.output.resolve()
    if output.is_relative_to(old):
        parser.error("The pinned legacy repository is read-only.")
    schema = Path(__file__).resolve().parents[2] / "src/hypotrail/core/journey.schema.json"
    validator = Draft202012Validator(json.loads(schema.read_bytes()))
    sources = read_sources(old)
    catalogs = static_catalogs(sources)
    for catalog in catalogs.values():
        validator.validate(catalog)
    files = {output / f"{kind}.json": catalog for kind, catalog in catalogs.items()}
    if args.manifest:
        destination = args.manifest.resolve()
        if destination in {file.resolve() for file in files}:
            parser.error("The manifest must use a separate output file.")
        if destination.is_relative_to(old):
            parser.error("The pinned legacy repository is read-only.")
        dispositions = (json.loads(args.dispositions.read_bytes()) if args.dispositions
                        else manifest_dispositions(json.loads(destination.read_bytes())))
        files[destination] = source_manifest(sources, dispositions)
    for destination in files:
        if destination.resolve().is_relative_to(old):
            parser.error("The pinned legacy repository is read-only.")
    for destination, catalog in files.items():
        encoded = (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode()
        if args.check:
            if not destination.is_file() or destination.read_bytes() != encoded:
                parser.error(f"Generated {destination.name} differs from the pinned source port.")
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
