# A header line.

import marimo


__generated_with = "0.17.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import json

    import marimo as mo
    return (json, mo,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    # A title

    Two paragraphs, the second

    after a blank line.
    """)
    return


@app.cell(hide_code=True)
def _(json):
    DATA = json.loads("[1, 2]")
    return (DATA,)


@app.cell(hide_code=True)
def _():
    def draw(values):
        """A sum."""
        if not values:
            return 0
        return sum(values)
    return (draw,)


@app.cell
def _(DATA, draw, mo):
    # a comment first
    total = draw(DATA)
    mo.md(str(total))
    return (total,)


@app.cell
def _():
    unused = 1
    return (unused,)


if __name__ == "__main__":
    app.run()
