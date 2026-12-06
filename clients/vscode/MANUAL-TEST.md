# Journey panel: manual test in a real VS Code

**Status: not run.** This checklist is ported from the old panel's `clients/vscode-companion/MANUAL-TEST.md` at hypotrail/hypotrail@4ef4925 and narrowed to the journey panel of Parity v1 (specification, ticket T41). The owner runs it at gate C, in the final review. Nothing below has been checked in a real VS Code yet. The client tests use a fake `vscode` module and a stub `acquireVsCodeApi`, so they do not replace it.

Record each run in the gate's issue, one line per item: pass, fail (with what you saw), or not checked. Quote the VS Code version, the Copilot Chat version and the exact head.

## Setup

1. `uv sync --locked --all-extras` at the checkout root; `npm ci && npm run compile` in `clients/vscode/`.
2. Make an Auto MPG Study **outside the repository**, in a folder whose path holds a space, for example `~/hypotrail studies/mpg`: `uv run python -m hypotrail init --workload auto_mpg --memberships-file /path/to/private/assignment.csv --study "<folder>"`. Make a Bike Study beside it.
3. Install the extension from `clients/vscode/` (`Developer: Install Extension from Location...`) and open the folder of the Studies.
4. Copy `clients/vscode/hypotrail-guide.agent.md` to the workspace's `.github/agents/` and select "Hypotrail Guide" in Copilot Chat. In a new chat session, keep the harness VS Code shows in the Session Target control (Copilot, the default) and note it in the run's record, then pick "Hypotrail Guide" in the **Agent** dropdown at the bottom of the chat input, next to "+". It is not under the "Interactive" mode menu; "Configure Custom Agents" lists it too. In "Chat: Open Customizations", note in the run's record whether **Migrations** lists the guide and what it proposes, and check under **Tools** that the ask-questions tool (`askQuestions`) is enabled.
5. Do every item marked "themes" in Dark Modern, Light Modern, Dark High Contrast and Light High Contrast.

## Opening and routing

1. **Routing.** "Hypotrail: Open the Study panel" on the Auto MPG Study opens one tab titled "Hypotrail · {Study name}" with the journey panel; on the Bike Study it opens the legacy panel. Never both at once.
2. **CSP.** "Developer: Open Webview Developer Tools": no Content-Security-Policy violation in the console after opening every fold and drawer.
3. **Error state.** Make the CLI fail for a moment (rename the checkout's `.venv`) and press Refresh: the page shows the error and its next step; restore it and press Refresh: the content comes back.

## The page (spec 5.1)

4. **One page (themes).** Header, "To handle" (only when something blocks), "Since your last visit" (only when the Write sequence moved), "Now", "The path", "Tools", footer, in that order. The header stays visible while scrolling; the progress line reads `Step {i}/{n} · {moment}` and marks the current step.
5. **Now.** The step's four numbered blocks, block 0 "The use case" at step 1 only. "The chat waits for" shows the question and the answers offered as plain text; `Copy "{question}"` puts the question on the clipboard, records nothing and starts no CLI process (Process Explorer).
6. **The path.** Every step under its moment with its mark, its value in words, its basis and its level ("picked in the chat, relayed by the guide · not authenticated", G-3). A done step opens as its review form; each chart opens in place.
7. **Narrow panel.** At about 420 px, then 320 px: the pills wrap, charts never grow past their container, only the wide tables scroll sideways, and the page itself never scrolls sideways.
8. **Find in page inside folds.** With every fold closed, Ctrl+F for a word that is only inside a fold (a "How to read it" text): the fold opens on the match, or the gap is written in the parity table.

## State and refresh (spec 5.3)

9. **Anchor links into folds.** A link `vscode://hypotrail-local.hypotrail/study?study={path}#{anchor}` printed in the chat (anchors `now`, `todo:<kind>`, `path:<step>`, `tools:<drawer>`) opens the panel at that place with every fold on the way open and the focus on its heading. Repeat with a Study folder whose name holds `+` and `&`.
10. **The watcher.** Open three folds and scroll. Answer the pause in the chat: within two seconds the page shows the new step, the three folds are still open, the scroll and the focus are where they were, and the Write sequence in the "more" menu moved once, with no flicker loop.
11. **State after reload.** Open folds, a drawer, move a "What if?" slider (from step 11), type a draft question; hide the panel, show it again, then run "Developer: Reload Webviews": the same folds, drawer, scroll, slider and draft come back.
12. **Per Study.** Open folds on one Study, switch to another with the header's study switch: the other shows none of the first one's folds or words.

## Themes (spec 5.4)

13. **Themes (themes).** The theme button cycles Auto, Dark, Light. Auto follows the editor; Dark shows the blackboard with paper cards; Light the whiteboard. High Contrast and High Contrast Light keep the editor's own colours and contrast border, with no ruling, glow, shadow or chalk texture. The choice survives a reload of the window.
14. **Legibility (themes).** Text, muted text, links, pills, warnings, chart marks and the focus outline are legible; every button has a visible border in High Contrast.
15. **Keyboard.** Tab reaches every control in the page's order; Enter or Space opens a fold or a drawer; Escape closes a popover or a hover and returns the focus to its opener.

## The chat beside the panel (spec 4.1)

16. **The picker in Copilot.** At each pause the guide's message ends with one picker whose options are the pause's labels, the recommended one marked; with Copilot the whole message is the picker's question. "Explain first" shows the explanation and the picker again; closing the picker unanswered says "Nothing is recorded yet: here is the decision again.". With "vscode/askQuestions" removed from the copied agent file's `tools`, each pause sends the same message and ends with its options in plain text, one bullet each, the recommended one followed by " (recommended)". Answer by typing: type the label of the option word for word, for example "I adopt this decision". The confirmation reads "Recorded as: your decision, typed in the chat and relayed by the guide · not authenticated", never "picked in the chat". Put the line back afterwards.
17. **Recorded.** Picking "I adopt this decision" shows the confirmation "Recorded as: your decision, picked in the chat and relayed by the guide · not authenticated", then the "Recorded" card; the panel's path shows the step done with those words. A typed yes is recorded whole as "typed in the chat".
18. **Final test.** At step 13 the extension's own modal asks "Open the final test once, for {configuration}?" even with "Always Allow" set; dismissing it writes nothing. The panel offers no control to open the final test.

## Learning layer (spec 5.5 and 5.6)

19. **Glossary.** Hover and focus a marked term: the term, its definition, this Study's example. "My notions" lists the notions met so far. With `hypotrail.learningLayer` off, no hover, card or prediction exists.
20. **Predict before you look.** Answer a prediction at step 9, reload the window: the answer persists. The learning store in the extension's `globalState` is the three keys `hypotrail.learn.prefs`, `hypotrail.learn.seen` and `hypotrail.learn.predictions`, keyed by a digest of the Study's path, with no path, words, Write sequence or id; the only other key is the panel theme's choice (spec 5.4); the Study folder holds no trace of the answer.
21. **What if?** From step 11, the banner says nothing changes the Study; moving a slider starts no process and writes nothing.

## The Study notebook in Marimo

22. **Open the notebook.** After the chat wrote the Study notebook, run "Hypotrail: Open the Study notebook in Marimo" with Marimo on the PATH: a terminal "Marimo: Study notebook" runs `marimo edit --watch` on the notebook beside the Study, and the notebook follows the file the chat writes again after the next step. Without Marimo on the PATH, or on Windows with only a `marimo.cmd` or `marimo.bat` there, the warning gives `uvx marimo edit --sandbox --watch "{notebook}"`, and "Copy the command" puts that command on the clipboard; run it in a terminal: the notebook opens.
