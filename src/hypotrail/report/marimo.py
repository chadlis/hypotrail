"""Write a Marimo notebook file without importing Marimo (chadlis/hypotrail#590).

Marimo is a rejected distribution of this package (`tests/test_library_boundary.py`): Hypotrail only writes the file. A
person opens it with Marimo of their own (`marimo edit FILE`, or `uvx marimo edit FILE`). The file is the plain Python
format Marimo reads and writes: an `app = marimo.App()`, then one `@app.cell` function per cell, whose parameters are the
names the cell reads from other cells and whose `return` tuple is the names it defines for them. A cell's own scratch
names start with `_`, which Marimo keeps private to the cell. The file also runs as a script (`python FILE`).
"""

from dataclasses import dataclass
import json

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
