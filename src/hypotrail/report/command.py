"""`report --study DIR --out FILE`: render the Study's page and publish it by an atomic rename.

The order (nothing is written before the checks that precede it):

1. the Study is read (`STUDY_NOT_FOUND`, exit 2, when there is none), of either Track; `--out` must not be inside the Study, nor a directory, and its folder must exist
   (`REPORT_OUTPUT_INVALID`, exit 2);
2. the records are read, each file the page uses against its digest (`ARTIFACT_INTEGRITY`, exit 3); the ranking page uses aggregates;
3. a page that shows `public_check` Items is an Exposure (GLOSSARY): under the Study's writer lock (`STUDY_LOCKED`,
   exit 6), `--read-sequence` is compared with the Study's write sequence (`STUDY_CHANGED`, exit 6, or `WRITE_SEQUENCE_AHEAD`, exit 2;
   a page of `dev` Items only is written as without the option), then the freeze record is written first if the revision has none, then one journal entry names the Attempts,
   Assessments and Comparisons the page shows of those Items. A Study with `dev` Items only records nothing and takes no lock;
4. a protected ranking Study is checked under the writer lock before reading records. Its evaluator report is JSON containing only aggregates and record identifiers;
5. the report is written to a temporary file beside `--out` and renamed onto it by `artifacts.replace_atomically`, which then fsyncs the folder of `--out`; an existing file is replaced.
"""

import contextlib
from pathlib import Path

from hypotrail.core import artifacts, canonical, evaluator, exposure, study_write
from hypotrail.core import study as layout
from hypotrail.core.errors import EXIT_INFRASTRUCTURE, HypotrailError, InvalidInputError
from hypotrail.report import gather, marimo, render

STAGE = "report"


def _refuse(code, message, **details):
    return InvalidInputError(code, message, stage=STAGE, details=details)


def check_output(study: Path, out: Path) -> None:
    study_root, target = Path(study).resolve(), Path(out).resolve()
    if target == study_root or target.is_relative_to(study_root):
        raise _refuse(
            "REPORT_OUTPUT_INVALID",
            f"--out {out} is inside the Study: the page is rebuilt from the Study and never kept among its records",
            out=str(out),
            reason="inside_study",
        )
    if target.is_dir():
        raise _refuse("REPORT_OUTPUT_INVALID", f"--out {out} is a directory", out=str(out), reason="is_directory")
    if not target.parent.is_dir():
        raise _refuse("REPORT_OUTPUT_INVALID", f"the folder of --out {out} does not exist", out=str(out), reason="no_folder")


def _result(out, spec, model, entry) -> dict:
    return {
        "out": str(out),
        "sections": [section_id for section_id, _ in render.sections_of(spec["domain"])],
        "exposure": {"recorded": entry is not None, "entry_id": entry["entry_id"] if entry else None, "journal_entries": len(model["exposure"]["entries"])},
    }


def report(study, out, *, live_basis=None, read_sequence: int | None = None, profile=None, run_tool: bool = False) -> dict:
    """Publish the Study report at `out`; return the evaluator aggregates or the ordinary page metadata.

    `live_basis` is what `exposure.record` calls to digest the Workload; the command passes it, the package imports no Track.
    `profile` is what the page of a regression Study draws in its Data profile section: a function of the Study's folder that
    returns the Track's read (`ok` true) or its refusal's code (`ok` false); the command passes it, and it is called once.
    Direct CLI reports check `read_sequence` only when the page records an Exposure (#108 Tightened F). A guarded report
    checks the sequence and establishes its scope under the writer lock before gathering.
    """
    study, out = Path(study), Path(out)
    study_write.check_read_sequence(study_write.REPORT, read_sequence)
    spec = layout.read_spec(study)
    protected = evaluator.is_protected(spec) or evaluator.inside()
    if not protected:
        check_output(study, out)
    entry = None
    links = None if protected else render.Links(study, out)
    drawn = None
    if not run_tool and not protected:
        model = gather.load(study)
        shown = gather.touched(model)
        drawn = profile(study) if profile is not None and spec["domain"] == gather.REGRESSION else None
        model["profile"] = drawn
        if not any(shown.values()):
            artifacts.replace_atomically(out, render.render(model, links).encode("utf-8"))
            return _result(out, spec, model, entry)

    with study_write.locked(study, study_write.REPORT, read_sequence=read_sequence, evaluator_stage=STAGE, run_tool=run_tool) as write:
        write.require_current()
        model = gather.load(study, guarded=run_tool, profile=profile if run_tool else None)
        if not run_tool and not protected:
            model["profile"] = drawn
            shown = gather.touched(model)
            entry = exposure.record(
                study,
                write,
                model["spec"],
                live_basis,
                attempt_ids=shown["attempts"],
                assessment_ids=shown["assessments"],
                comparison_ids=shown["comparisons"],
            )
            model["exposure"] = gather.exposure_of(study)  # the count includes this report's own entry
        if protected:
            check_output(study, out)
            artifacts.replace_atomically(out, canonical.dumps(model))
            return model
        artifacts.replace_atomically(out, render.render(model, links, entry).encode("utf-8"))
    return _result(out, model["spec"] if run_tool else spec, model, entry)


def _edited(replaced: Path, output: bytes, published: set[str]) -> bool:
    """Whether the Marimo file `report` replaced is the person's (#590): neither its bytes nor its content as Marimo reads it
    (`marimo.content`) are any that a delivery receipt of the Study names. Hypotrail wrote it, and someone changed it since;
    a save by Marimo that changes no content is not an edit."""
    if not replaced.is_file():
        return False
    data = replaced.read_bytes()
    content = marimo.content(data)
    return not (data == output or canonical.sha256_hex(data) in published
                or (content is not None and canonical.sha256_hex(content) in published))


def _unfinished(out: Path, kept: Path | None, error: Exception) -> HypotrailError:
    """The error of a Write that replaced the Marimo file at `out` and did not finish: it names the written file and the copy
    of the replaced one, when it is kept."""
    where = f" The file it replaced is kept at {kept}." if kept is not None else ""
    return HypotrailError(
        "INFRASTRUCTURE_FAILURE", f"The new file is written at {out}, but the Write did not finish.{where}",
        stage="infrastructure", exit_code=EXIT_INFRASTRUCTURE,
        details={"type": type(error).__name__, "written": str(out), **({"kept_edits": str(kept)} if kept is not None else {})},
    )


def _replace_keeping_edits(out: Path, output: bytes, published: set[str], replaced: dict) -> str | None:
    """Replace the Marimo file at `out`, the file there first kept as `NAME.user-edits-N.py` beside it, never over another
    file; return that copy's path when it is the person's, and remove it otherwise.

    The copy is a second name of the replaced file, read after the rename, so it holds every edit written to the file in
    place until then. Once the rename is done, `replaced` holds the copy (None once removed), so that any later failure of
    the Write names the written file and the copy; a failure here keeps the copy."""
    held = artifacts.replace_holding(out, output, lambda number: out.with_name(f"{out.stem}.user-edits-{number}{out.suffix}"))
    replaced["kept"] = held
    try:
        artifacts.sync_folder(out.parent)
        if held is None or _edited(held, output, published):
            return None if held is None else str(held)
        held.unlink(missing_ok=True)
        replaced["kept"] = None
        return None
    except Exception as error:
        raise _unfinished(out, held, error) from error


def _receipt(study: Path, write, kind: str, read_sequence: int, directory: Path, files: dict[str, bytes]) -> str:
    """Record the delivery receipt of `files` and name it in the Write; return its digest."""
    from hypotrail.core import deliverables

    receipt = {"kind": kind, "write_sequence": read_sequence, "directory": str(directory),
               "files": [{"name": name, "sha256": canonical.sha256_hex(data), **_content_digest(kind, data)}
                         for name, data in sorted(files.items())]}
    digest = canonical.digest(receipt)
    artifacts.publish_record(study, deliverables.receipt_path(digest), receipt, role=study_write.DELIVERABLE)
    write.wrote(study_write.DELIVERABLE, digest)
    return digest


def _content_digest(kind: str, data: bytes) -> dict:
    """A Marimo file's receipt also names its content as Marimo reads it, so that Marimo's own save of it is no edit."""
    from hypotrail.core import deliverables

    content = marimo.content(data) if kind in deliverables.MARIMO_KINDS else None
    return {"content_sha256": canonical.sha256_hex(content)} if content is not None else {}


# The deliverables the chat's deliver tool writes after the final test's recorded opening, as the CLI and the panel do (D-981 on
# chadlis/hypotrail#75). They show the final test's recorded aggregates only, never a final-test row.
CHAT_DELIVERABLES = ("lesson", "notebook", "workbench")


@contextlib.contextmanager
def _naming_unfinished(out: Path, replaced: dict):
    """Once `replaced` holds the rename of the Marimo file at `out`, turn any later failure of the Write, the end of its
    journal entry included, into the error that names the written file and the kept copy."""
    try:
        yield
    except HypotrailError as error:
        if replaced and "written" not in (error.details or {}):
            raise _unfinished(out, replaced["kept"], error) from error
        raise
    except Exception as error:
        if replaced:
            raise _unfinished(out, replaced["kept"], error) from error
        raise


def publish_delivery(
    study, out, *, read_sequence, kind, read, render_delivery, live_basis, run_tool=False, deliver_after_opening=False,
) -> dict:
    """Bind the rendered delivery and its receipt to the exact Study read under the writer lock.

    From the run tool, a Study with `public_check` Attempts is refused, except when `deliver_after_opening`: the deliver tool's
    deliverable of `CHAT_DELIVERABLES` once the Study records its final test's opening (never undone, so a value read before the
    lock only refuses more)."""
    from hypotrail.core import deliverables

    study, out = Path(study), Path(out)
    study_write.check_read_sequence(study_write.REPORT, read_sequence)
    if read_sequence is None:
        raise study_write.invalid_arguments("Give the Write sequence this report reads.", study_write.REPORT)
    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage=STAGE)
    check_output(study, out)
    if kind in deliverables.MARIMO_KINDS and out.suffix != ".py":
        raise _refuse("REPORT_OUTPUT_INVALID", f"--out {out} must end in .py: Marimo opens a Python file.", out=str(out), reason="not_python")
    if kind in deliverables.MARIMO_KINDS and out.is_symlink():
        raise _refuse("REPORT_OUTPUT_INVALID", f"--out {out} is a link: give the file itself, so that an edited copy can be kept.", out=str(out), reason="is_link")
    if kind == "handoff" and (out.exists() or out.is_symlink()):
        raise _refuse("REPORT_OUTPUT_INVALID", "Give a new output directory for the handoff pack.", out=str(out), reason="exists")
    replaced: dict = {}
    with _naming_unfinished(out, replaced), study_write.locked(
        study, study_write.REPORT, read_sequence=read_sequence, evaluator_stage=STAGE, run_tool=run_tool,
    ) as write:
        write.require_current()
        spec = layout.read_spec(study)
        after_opening = deliver_after_opening and kind in CHAT_DELIVERABLES
        if run_tool:
            gather.verify_report_scope(study, public_check_allowed=after_opening)
        reads = read(spec)
        if any(part["write_sequence"] != read_sequence for part in reads.values()):
            raise _refuse("STUDY_CHANGED", "The report reads must match the requested Write sequence.")
        output, cited = render_delivery(reads)
        final_id = reads["evidence"]["values"]["bySlot"].get("final_test.evaluation")
        entry = None
        if (final_id and final_id in cited) or (kind in ("lesson", "notebook") and reads["journey"].get("lesson_opened")):
            if run_tool and not after_opening:
                raise _refuse("PUBLIC_CHECK_REFUSED", "The run tool cannot report on final-test evidence.")
            entry = exposure.record(study, write, spec, live_basis, comparison_ids=[final_id] if final_id else [])
        published = deliverables.published_digests(study) if kind in deliverables.MARIMO_KINDS else set()
        write.begin()
        kept = None
        if kind in deliverables.MARIMO_KINDS:
            # The receipt comes first: a Write that fails after the rename still names the file as Hypotrail's.
            digest = _receipt(study, write, kind, read_sequence, out.parent.resolve(), {out.name: output})
            kept = _replace_keeping_edits(out, output, published, replaced)
        elif kind == "handoff":
            try:
                artifacts.publish_directory(out, output)
            except FileExistsError:
                raise _refuse("REPORT_OUTPUT_INVALID", "The handoff output directory already exists.", out=str(out), reason="exists") from None
            files = output
        else:
            artifacts.replace_atomically(out, output)
            files = {out.name: output}
        if kind not in deliverables.MARIMO_KINDS:
            directory = out.resolve() if kind == "handoff" else out.parent.resolve()
            digest = _receipt(study, write, kind, read_sequence, directory, files)
    return {"out": str(out), "receipt": digest, "exposure": {
        "recorded": entry is not None, "entry_id": entry["entry_id"] if entry else None,
    }, **({"kept_edits": kept} if kind in deliverables.MARIMO_KINDS else {})}
