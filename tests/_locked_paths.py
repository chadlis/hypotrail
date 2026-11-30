"""The code of the paths that take the writer lock, read with the standard library `ast`: which functions take it, and the calls that follow their stale check."""

import ast
import builtins
from pathlib import Path

from _architecture import calls, dotted, parse_all

# The module that owns the writer lock for the writers that share the write protocol, and the call by which a writer takes it there.
STUDY_WRITE = "hypotrail.core.study_write"
STUDY_WRITE_LOCK_CALL = "hypotrail.core.study_write.locked"
WRITER_LOCK_CALL = "hypotrail.core.lock.writer_lock"
# A call that holds the stale check: `require_current` itself, a step of the Study-write module that runs it after the replay lookup, or `replayed`,
# the step of the Attempt recorder (`hypotrail.core.attempts`) that runs `replay_attempt` for the four Attempt writers.
STALE_CHECK_CALLS = {"require_current", "replay_attempt", "replay_record", "replay_deviation", "replayed"}


def _parse(path):
    return ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))


def _calls(node):
    """Every call under `node`, in the order they run (the arguments of a call before the call), without those of a nested function."""
    found = []

    def walk(child):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and child is not node:
            return
        if isinstance(child, ast.Call):
            found.append(child)
        for each in ast.iter_child_nodes(child):
            walk(each)

    walk(node)
    return sorted(found, key=lambda call: (call.end_lineno, call.end_col_offset))


def locked_functions(root):
    """{`module:function`} of every function under `root` that takes the writer lock, by `writer_lock` or by `study_write.locked`; a call outside any function is `module:<module>`.

    The call of `writer_lock` inside the Study-write module is the one that `study_write.locked` stands for, so it is not a path of its own.
    """
    return {
        site.innermost
        for site in calls(parse_all(root))
        if site.callee == STUDY_WRITE_LOCK_CALL or (site.callee == WRITER_LOCK_CALL and site.module != STUDY_WRITE)
    }


def takes_the_read_sequence(root, path_key):
    """True when the function `module:function` has a `read_sequence` parameter."""
    module, function = path_key.split(":")
    node = _function(_parse(Path(root) / (module.replace(".", "/") + ".py")), function)
    return "read_sequence" in {argument.arg for argument in [*node.args.args, *node.args.kwonlyargs]}


def _function(tree, name):
    [node] = [each for each in ast.walk(tree) if isinstance(each, (ast.FunctionDef, ast.AsyncFunctionDef)) and each.name == name]
    return node


def _counted(call):
    """The name of a call that counts, or None for a builtin and for a method of a value that is no name."""
    name = dotted(call.func)
    if name is None or ("." not in name and hasattr(builtins, name)):
        return None
    return name


def calls_after_the_stale_check(root, path_key, *, stale_check_in=None, then=None):
    """The names of the calls that run after `require_current` in the path `module:function`, in order.

    `stale_check_in` can name a local callee or an ordered chain of (call name, module:function) pairs.
    `then` is a local function whose calls stand in the place of its call after the stale check.
    """
    module, function = path_key.split(":")
    tree = _parse(Path(root) / (module.replace(".", "/") + ".py"))
    locked = _function(tree, function)
    holder = locked
    if isinstance(stale_check_in, str):
        assert stale_check_in in {_counted(call) for call in _calls(locked)}, f"{path_key} does not call {stale_check_in}"
        holder = _function(tree, stale_check_in)
    else:
        for call_name, target in stale_check_in or ():
            assert call_name in {_counted(call) for call in _calls(holder)}, f"{holder.name} does not call {call_name}"
            target_module, target_function = target.split(":")
            tree = _parse(Path(root) / (target_module.replace(".", "/") + ".py"))
            holder = _function(tree, target_function)
    calls = _calls(holder)
    [stale] = [call for call in calls if (dotted(call.func) or "").split(".")[-1] in STALE_CHECK_CALLS]
    after = [call for call in calls if (call.end_lineno, call.end_col_offset) > (stale.end_lineno, stale.end_col_offset)]
    names = []
    for call in after:
        if then is not None and dotted(call.func) == then:
            names += [name for name in map(_counted, _calls(_function(tree, then))) if name]
        elif _counted(call):
            names.append(_counted(call))
    return names


def first_call_after_the_stale_check(names, skipped):
    """(the first of `names` that is not in `skipped`, the skipped names that do not stand before it)."""
    first = next(name for name in names if name not in skipped)
    before = names[: names.index(first)]
    return first, sorted(set(skipped) - set(before))
