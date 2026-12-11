#!/usr/bin/env bash
# Prepare a local demo of the chat-first journey in VS Code in one command: build the checkout, make Auto MPG inputs
# from the public UCI file, create a new Auto MPG Study in its own workspace folder with the Hypotrail Guide agent
# file, then restart VS Code on that folder with the extension of this checkout and the demo exports in its
# environment.
#
# Usage: scripts/demo/setup.sh [--no-open] [--senior] [--automatic] [DEMO_DIR]
#        (default DEMO_DIR: "$HOME/hypotrail demo")
#
#   --senior      the chat teaches less (guidance depth senior); default junior
#   --automatic   the agent takes every Decision with the engine's defaults (decision authority automatic);
#                 default accompanied: you pick each answer in the chat's picker
#
# It never deletes anything. Inputs already in DEMO_DIR are reused; each run makes a new workspace run-N with one
# fresh Study, since a walked Study has opened its final test once and for all. Run "DEMO_DIR/run-N/open-vscode.sh"
# to reopen VS Code on an earlier run.
set -euo pipefail

open=1
init_flags=()
while [[ ${1:-} == --* ]]; do
    case $1 in
        --no-open) open=0 ;;
        --senior) init_flags+=(--guidance-depth senior) ;;
        --automatic) init_flags+=(--decision-authority automatic) ;;
        *) echo "Unknown option $1" >&2; exit 2 ;;
    esac
    shift
done
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
demo=${1:-"$HOME/hypotrail demo"}
mkdir -p "$demo" && demo=$(cd -- "$demo" && pwd)
inputs="$demo/_demo-inputs"
source_file="$inputs/source/auto-mpg.data"
say() { printf '\n== %s\n' "$*"; }

for tool in uv npm node curl; do
    command -v "$tool" >/dev/null || { echo "Missing $tool: install it first." >&2; exit 1; }
done
case "$demo" in "$root"|"$root"/*) echo "Put the demo outside the checkout: exports inside a Git folder are refused." >&2; exit 2;; esac

say "Build the checkout ($root)"
(cd "$root" && uv sync --locked --all-extras)
(cd "$root/clients/vscode" && npm ci --no-audit --no-fund && npm run compile)

say "Demo inputs in $inputs"
mkdir -p "$inputs/source"
if [[ ! -f "$inputs/env.sh" ]]; then
    url=$(cd "$root" && uv run --no-sync python -c 'import json; print(json.load(open("examples/auto_mpg/uci-data-sources.lock.json"))["sources"][0]["download_url"])')
    [[ -f "$source_file" ]] || curl -fsSL -o "$source_file" "$url"
    (cd "$root" && uv run --no-sync python scripts/demo/make_inputs.py "$source_file" "$inputs")
else
    echo "Kept the existing inputs."
fi
# shellcheck source=/dev/null
source "$inputs/env.sh"

n=1
while [[ -e "$demo/run-$n" ]]; do n=$((n + 1)); done
workspace="$demo/run-$n"
study="$workspace/mpg"
say "Study $study"
mkdir -p "$workspace/.github/agents"
# Without its fixed `tools:` list the agent keeps Copilot's tool search, which the picker needs on VS Code 1.149 (#678).
sed '/^tools: \[/d' "$root/clients/vscode/hypotrail-guide.agent.md" > "$workspace/.github/agents/hypotrail-guide.agent.md"
(cd "$root" && uv run --no-sync python -m hypotrail init --workload auto_mpg --study "$study" \
    --examples-dir "$inputs/examples" --memberships-file "$inputs/assignment.csv" ${init_flags[@]+"${init_flags[@]}"} --json >/dev/null)
(cd "$root" && uv run --no-sync python -m hypotrail journey --study "$study" --part=pause --json >/dev/null)
echo "Created and read back."

cat > "$workspace/open-vscode.sh" <<OPEN
#!/usr/bin/env bash
# Quit VS Code, then reopen it on $workspace with the extension of $root and the demo exports.
set -euo pipefail
# Quitting VS Code would kill this script in its own terminal before it reopens VS Code.
if [[ \${TERM_PROGRAM:-} == vscode ]]; then
    echo "Run this from Terminal (not VS Code's terminal): \"\$0\"" >&2; exit 1
fi
source "$inputs/env.sh"
code_cli=\$(command -v code || true)
mac_cli="/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"
[[ -n "\$code_cli" || ! -x "\$mac_cli" ]] || code_cli=\$mac_cli
[[ -n "\$code_cli" ]] || { echo "No 'code' command: in VS Code run 'Shell Command: Install code command in PATH'." >&2; exit 1; }
# A running VS Code keeps its own environment: the extension would not see the exports. Quit it first.
running() { [[ \$(osascript -e 'application "Visual Studio Code" is running' 2>/dev/null) == true ]]; }
if [[ \$(uname) == Darwin ]] && running; then
    echo "Quitting VS Code (it asks before closing unsaved files)..."
    osascript -e 'quit app "Visual Studio Code"' || true
    for _ in \$(seq 120); do running || break; sleep 0.5; done
    if running; then echo "VS Code is still open: close it, then run this script again." >&2; exit 1; fi
elif [[ \$(uname) != Darwin ]] && pgrep -f "/code( |\$)" >/dev/null 2>&1; then
    echo "Close VS Code first: a running VS Code keeps its own environment." >&2; exit 1
fi
# The development path loads the extension straight from the checkout, as "Install Extension from Location" does,
# and wins over any installed copy for this window.
"\$code_cli" --new-window --extensionDevelopmentPath="$root/clients/vscode" "$workspace"
echo "VS Code opens on $workspace. In Copilot Chat pick the agent 'Hypotrail Guide' and write: Guide me through the Study mpg."
OPEN
chmod +x "$workspace/open-vscode.sh"

say "Ready"
echo "Workspace: $workspace (Study: mpg, agent file in .github/agents/)."
echo "Reopen VS Code later with: \"$workspace/open-vscode.sh\""
if [[ $open == 1 && ${TERM_PROGRAM:-} == vscode ]]; then
    echo "This terminal is VS Code's own: quit VS Code, then run from Terminal: \"$workspace/open-vscode.sh\""
elif [[ $open == 1 ]]; then
    "$workspace/open-vscode.sh"
fi
