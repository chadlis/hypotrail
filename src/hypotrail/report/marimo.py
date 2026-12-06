"""Write a Marimo notebook file without importing Marimo (chadlis/hypotrail#590).

Marimo is a rejected distribution of this package (`tests/test_library_boundary.py`): Hypotrail only writes the file. A
person opens it with Marimo of their own (`marimo edit FILE`, or `uvx marimo edit FILE`). The file is the plain Python
format Marimo reads and writes: an `app = marimo.App()`, then one `@app.cell` function per cell, whose parameters are the
names the cell reads from other cells and whose `return` tuple is the names it defines for them. A cell's own scratch
names start with `_`, which Marimo keeps private to the cell. The file also runs as a script (`python FILE`).
"""

from dataclasses import dataclass
import ast
import io
import json
import re
import textwrap
import tokenize

# The Marimo version stamp of the file. Marimo ignores it when it reads the file and rewrites it on save.
GENERATED_WITH = "0.17.0"


@dataclass(frozen=True)
class Cell:
    """One cell: its code, the names it reads from other cells, and the names it defines for them."""

    code: str
    reads: tuple[str, ...] = ()
    defines: tuple[str, ...] = ()
    hide_code: bool = False


def literal(value) -> str:
    """A Python expression that rebuilds `value` (JSON data) when the cell runs."""
    return f"json.loads({json.dumps(json.dumps(value, ensure_ascii=False, sort_keys=True), ensure_ascii=False)})"


# Characters a raw block cannot hold as they are: a NUL is refused in source, and the others end a line for `str.splitlines`.
_NOT_IN_A_BLOCK = ("\x00", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")


def text(value: str) -> str:
    """A Python string expression for `value`: a raw triple-quoted block when that is exact, else its repr."""
    if '"""' in value or "\\" in value or value.endswith('"') or any(char in value for char in _NOT_IN_A_BLOCK):
        return repr(value)
    return 'r"""\n' + value + '\n"""'


def markdown(value: str, *, reads=("mo",)) -> Cell:
    return Cell(f"mo.md({text(value)})", tuple(reads), hide_code=True)


def _indent(code: str) -> str:
    # Split on "\n" only: `str.splitlines` also breaks inside a string literal at U+2028 and the like, and would indent its data.
    return "\n".join(f"    {line}" if line.strip() else line for line in code.split("\n"))


def _function(cell: Cell) -> str:
    body = cell.code.rstrip("\n") + "\n"
    returned = f"return ({', '.join(cell.defines)},)" if cell.defines else "return"
    decorator = "@app.cell(hide_code=True)" if cell.hide_code else "@app.cell"
    return f"{decorator}\ndef _({', '.join(cell.reads)}):\n{_indent(body)}    {returned}\n"


def source(cells: list[Cell], *, header: str) -> bytes:
    """The notebook file: the header comment lines, the app, the cells in order, and the script entry point.

    Each name a cell reads must be defined by exactly one cell; the check runs here, so that a generator error fails the
    write instead of the first opening of the file."""
    defined: dict[str, int] = {}
    for index, cell in enumerate(cells):
        for name in cell.defines:
            if name in defined or name.startswith("_"):
                raise ValueError(f"cell {index} defines {name!r} again or privately")
            defined[name] = index
    for index, cell in enumerate(cells):
        missing = [name for name in cell.reads if name not in defined]
        if missing:
            raise ValueError(f"cell {index} reads {missing} that no cell defines")
    comments = "".join(f"# {line}\n" if line else "#\n" for line in header.splitlines())
    parts = [
        comments + "\nimport marimo\n",
        f'__generated_with = "{GENERATED_WITH}"\napp = marimo.App(width="medium")\n',
        *(_function(cell) for cell in cells),
        'if __name__ == "__main__":\n    app.run()\n',
    ]
    return "\n\n".join(parts).encode("utf-8")


# The decorators of a Marimo file's cells. Marimo writes a cell that only defines a function or a class as that function or
# class at the top level, decorated with the last two.
_CELLS = ("app.cell", "app.function", "app.class_definition")


def _dedent(lines: list[str]) -> str:
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    while lines and not lines[0].strip():
        lines = lines[1:]
    return textwrap.dedent("\n".join(lines))


# The version stamp Marimo rewrites on save, alone on its line.
_STAMP = re.compile(r'__generated_with = "[^"\\]*"\s*')


def _alone(last: ast.stmt, before: ast.stmt | None, lines: list[str], comments: dict) -> bool:
    """Whether a cell's last statement is a `return` with its lines to itself: nothing before it on its first line, no comment."""
    return (isinstance(last, ast.Return) and (before is None or before.end_lineno < last.lineno)
            and lines[last.lineno - 1].lstrip().startswith("return")
            and not any(row in comments for row in range(last.lineno, last.end_lineno + 1)))


def content(data: bytes) -> bytes | None:
    """What a person can change in a Marimo file, as bytes to compare and digest; None when it is no UTF-8 Python with "\\n"
    line ends.

    That is every line that is not blank, in file order, except what Marimo itself rewrites when it saves a file it did not
    change, which is read as follows. The `__generated_with` stamp is left out. A cell is its decorators, the cell's own one
    by its settings, its name, the comments of its decorator and `def` lines, and its code without the blank lines around
    it: its parameters are left out, and so is its last statement when it is a `return` on lines of its own with no comment,
    since Marimo derives both from the code. A cell Marimo writes as a function or a class at the top level
    (`@app.function`) reads as the unnamed cell that holds that function."""
    try:
        text = data.decode("utf-8")
        tree = ast.parse(text)
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (UnicodeDecodeError, SyntaxError, ValueError, tokenize.TokenError):
        return None
    if "\r" in text:  # the line numbers below count "\n" alone
        return None
    newlines = {token.start[0] for token in tokens if token.type == tokenize.NEWLINE}
    comments: dict[int, str] = {token.start[0]: token.string for token in tokens if token.type == tokenize.COMMENT}
    lines, consumed, parts = text.split("\n"), set(), []
    for node in tree.body:
        decorators = getattr(node, "decorator_list", [])
        cell = next((item for item in decorators if ast.unparse(getattr(item, "func", item)) in _CELLS), None)
        if cell is not None:
            first = min(item.lineno for item in decorators)
            settings = {item.arg: ast.unparse(item.value) for item in getattr(cell, "keywords", ())}
            marks = [settings if item is cell else ast.unparse(item) for item in decorators]
            if ast.unparse(getattr(cell, "func", cell)) == "app.cell" and node.body[0].lineno <= min(row for row in newlines if row >= node.lineno):
                # A body on the `def` line is a shape Marimo does not write: the whole function is the cell's code.
                header = node.lineno - 1
                name, code = node.name, _dedent(lines[header:node.end_lineno])
            elif ast.unparse(getattr(cell, "func", cell)) == "app.cell":
                header = min(row for row in newlines if row >= node.lineno)
                body = node.body
                end = body[-1].lineno - 1 if _alone(body[-1], body[-2] if len(body) > 1 else None, lines, comments) else node.end_lineno
                name, code = node.name, _dedent(lines[header:end])
            else:
                header = node.lineno - 1
                name, code = "_", _dedent(lines[node.lineno - 1:node.end_lineno])
            notes = [comments[row] for row in range(first, header + 1) if row in comments]
            parts.append((first - 1, ["cell", marks, name, notes, code]))
            consumed.update(range(first - 1, node.end_lineno))
        elif (isinstance(node, ast.Assign) and [ast.unparse(target) for target in node.targets] == ["__generated_with"]
              and node.lineno == node.end_lineno and _STAMP.fullmatch(lines[node.lineno - 1])):
            consumed.update(range(node.lineno - 1, node.end_lineno))
    parts += [(index, ["line", line.rstrip()]) for index, line in enumerate(lines) if index not in consumed and line.strip()]
    return json.dumps([part for _, part in sorted(parts, key=lambda item: item[0])], ensure_ascii=False).encode("utf-8")
