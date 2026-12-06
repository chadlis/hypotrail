#!/usr/bin/env bash
# Prepare a local demo of the journey in VS Code in one command: build the checkout, make Auto MPG inputs from the
# public UCI file, create an Auto MPG Study and a Bike Study, then restart VS Code on them with the extension of this
# checkout and the demo exports in its environment.
#
# Usage: scripts/demo/setup.sh [--no-open] [DEMO_DIR]      (default DEMO_DIR: "$HOME/hypotrail demo")
#
# It never deletes anything. Inputs and Studies that already exist in DEMO_DIR are kept, so a second run only
# reopens VS Code. Run "$DEMO_DIR/open-vscode.sh" alone to reopen VS Code later.
set -euo pipefail

open=1
if [[ ${1:-} == --no-open ]]; then open=0; shift; fi
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
demo=${1:-"$HOME/hypotrail demo"}
inputs="$demo/_demo-inputs"
source_file="$inputs/source/auto-mpg.data"
say() { printf '\n== %s\n' "$*"; }

for tool in uv npm node curl; do
    command -v "$tool" >/dev/null || { echo "Missing $tool: install it first." >&2; exit 1; }
done
case "$demo" in "$root"/*) echo "Put the demo outside the checkout: exports inside a Git folder are refused." >&2; exit 2;; esac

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

say "Studies"
init() {
    local name=$1
    shift
    if [[ -e "$demo/$name" ]]; then echo "Kept $demo/$name."; return; fi
    (cd "$root" && uv run --no-sync python -m hypotrail init --study "$demo/$name" "$@" --json >/dev/null)
    echo "Created $demo/$name."
}
init mpg --workload auto_mpg --examples-dir "$inputs/examples" --memberships-file "$inputs/assignment.csv"
init bike --workload bike_day
mkdir -p "$demo/.github/agents"
cp "$root/clients/vscode/hypotrail-guide.agent.md" "$demo/.github/agents/"

cat > "$demo/open-vscode.sh" <<OPEN
#!/usr/bin/env bash
# Quit VS Code, then reopen it on the demo Studies with the extension of $root and the demo exports.
set -euo pipefail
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
"\$code_cli" --new-window --extensionDevelopmentPath="$root/clients/vscode" "$demo"
echo "VS Code opens on $demo. Command palette: 'Hypotrail: Open the Study panel'."
OPEN
chmod +x "$demo/open-vscode.sh"

say "Ready"
echo "Studies: $demo/mpg (Auto MPG, journey panel) and $demo/bike (Bike, legacy panel)."
echo "Reopen VS Code later with: \"$demo/open-vscode.sh\""
if [[ $open == 1 ]]; then "$demo/open-vscode.sh"; fi
