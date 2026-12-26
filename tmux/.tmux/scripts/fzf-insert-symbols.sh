#!/usr/bin/env bash
# Pick code symbols (via tree-sitter) with fzf and type references at the
# cursor of another pane.
#
# Output format adapts to the target pane's foreground process (mirroring
# fzf-insert-files.sh), with override keys inside fzf:
#   Enter      smart default: "@path:line (Symbol)" for Claude Code / agy,
#              bare "Symbol" anywhere else
#   Alt-Enter  symbol name only ("Symbol")
#   Ctrl-l     location only ("@path:line" for agents, "path:line" otherwise)
#   Ctrl-g     toggle fields, enum variants, and constants
#   Tab        multi-select
#
# Usage: fzf-insert-symbols.sh <target-pane-id> [pane-command] [border-colour]
#        pane-command picks the format; queried from tmux if omitted.
#
# Bound in ~/.tmux.conf as prefix + F. The popup is created with -B (no border)
# because fzf draws its own labelled border.
set -euo pipefail

VENV="$HOME/.local/share/tmux-symbols-venv"
PYTHON="$VENV/bin/python"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SELF="$SCRIPT_DIR/$(basename "$0")"
INDEXER="$SCRIPT_DIR/ts-symbols.py"

ensure_venv() {
  [ -x "$PYTHON" ] && [ -f "$VENV/.ready" ] && return 0

  echo "Setting up tree-sitter symbols environment in $VENV..." >&2
  mkdir -p "$(dirname "$VENV")"
  if command -v uv >/dev/null 2>&1; then
    # Try system Python first; fall back to Python 3.12 if wheels aren't available yet
    uv venv --quiet "$VENV" 2>/dev/null || uv venv --quiet --python 3.12 "$VENV"
    if ! uv pip install --quiet --python "$PYTHON" tree-sitter-language-pack 2>/dev/null; then
      rm -rf "$VENV"
      uv venv --quiet --python 3.12 "$VENV"
      uv pip install --quiet --python "$PYTHON" tree-sitter-language-pack
    fi
  else
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install --quiet tree-sitter-language-pack
  fi
  "$PYTHON" -c '
import tree_sitter_language_pack as tslp
if hasattr(tslp, "Pack"):
    tslp.Pack.default().download(["rust", "python", "typescript", "tsx", "javascript", "svelte", "c", "cpp", "go", "lua", "bash"])
' && touch "$VENV/.ready"
}

case "${1:-}" in
--list)
  shift
  exec "$PYTHON" "$INDEXER" "$@"
  ;;
--preview)
  path="${2:-}"
  line="${3:-1}"
  [ -n "$path" ] && [ -f "$path" ] || exit 0
  start=$((line > 5 ? line - 5 : 1))
  end=$((line + 60))
  if command -v bat >/dev/null 2>&1; then
    exec bat --style=numbers --color=always --highlight-line "$line" --line-range "${start}:${end}" -- "$path"
  else
    exec nl -ba "$path" | sed -n "${start},${end}p"
  fi
  ;;
esac

PANE="${1:?target pane id required}"
PANE_CMD="${2:-$(tmux display-message -p -t "$PANE" '#{pane_current_command}')}"
COLOUR="${3:-#cba6f7}"
. "$SCRIPT_DIR/ssh-pane.sh"

die() { tmux display-message "symbols: $*"; exit 1; }

# Bootstrap before launching fzf so first-time setup progress is visible in the popup.
ensure_venv || die "failed to set up tree-sitter venv"

case "$PANE_CMD" in
claude | agy) IS_AGENT=1 ;;
bwrap) descendant 'claude|agy' >/dev/null && IS_AGENT=1 || IS_AGENT=0 ;;
*) IS_AGENT=0 ;;
esac

LABEL="${PWD/#$HOME/\~}"
if [ "$IS_AGENT" = 1 ]; then
  PROMPT_BASE="@ "
  PROMPT_ALL="@ all "
  LOC_PREFIX="@"
else
  PROMPT_BASE="> "
  PROMPT_ALL="all > "
  LOC_PREFIX=""
fi

HEADER_BASE="Enter: smart  Alt-Enter: symbol  Ctrl-l: location  Ctrl-g: +fields/variants"
HEADER_ALL="Enter: smart  Alt-Enter: symbol  Ctrl-l: location  Ctrl-g: hide fields/variants"

self="$(printf '%q' "$SELF")"
err="$(mktemp)"
trap 'rm -f "$err"' EXIT

# Export values used inside the ctrl-g transform expression
export FIS_SELF="$self"
export FIS_PROMPT_BASE="$PROMPT_BASE"
export FIS_PROMPT_ALL="$PROMPT_ALL"
export FIS_HEADER_BASE="$HEADER_BASE"
export FIS_HEADER_ALL="$HEADER_ALL"

toggle_cmd='if [ "$FZF_PROMPT" = "$FIS_PROMPT_ALL" ]; then
  printf "reload(%s --list)+change-prompt(%s)+change-header(%s)" "$FIS_SELF" "$FIS_PROMPT_BASE" "$FIS_HEADER_BASE"
else
  printf "reload(%s --list --detailed)+change-prompt(%s)+change-header(%s)" "$FIS_SELF" "$FIS_PROMPT_ALL" "$FIS_HEADER_ALL"
fi'

selection="$(
  "$SELF" --list 2>"$err" |
    fzf --multi \
      --ansi \
      --delimiter=$'\t' \
      --with-nth=1 \
      --expect=alt-enter,ctrl-l \
      --prompt="$PROMPT_BASE" \
      --height=100% \
      --border=rounded \
      --border-label=" 󰆧 Symbols  $LABEL " \
      --border-label-pos=3 \
      --color="border:$COLOUR,label:$COLOUR" \
      --header="$HEADER_BASE" \
      --bind="ctrl-g:transform:$toggle_cmd" \
      --preview="$self --preview {3} {4}" \
      --preview-window='right:55%'
)" || true

if [ -z "$selection" ]; then
  if [ -s "$err" ]; then die "$(head -2 "$err" | tr '\n' ' ')"; fi
  exit 0
fi

key=""
first=1
text=""
while IFS= read -r row; do
  if [ "$first" = 1 ]; then
    key="$row"
    first=0
    continue
  fi
  [ -n "$row" ] || continue
  IFS=$'\t' read -r _ sym path line _kind <<<"$row"
  case "$key" in
  alt-enter)
    item="$sym"
    ;;
  ctrl-l)
    item="${LOC_PREFIX}${path}:${line}"
    ;;
  *)
    if [ "$IS_AGENT" = 1 ]; then
      item="@${path}:${line} (${sym})"
    else
      item="$sym"
    fi
    ;;
  esac
  text+="$item "
done <<<"$selection"

text="${text% }"
[ -n "$text" ] || exit 0

# -l sends the string literally instead of interpreting it as key names
tmux send-keys -t "$PANE" -l "$text"
