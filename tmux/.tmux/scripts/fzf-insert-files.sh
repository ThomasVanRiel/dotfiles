#!/usr/bin/env bash
# Pick files and directories with fzf and type them at the cursor of another
# pane. Directories come out with a trailing slash. Paths go in
# bare by default; a pane whose foreground process is known to want a different
# format gets a prefix instead (currently: Claude Code and Antigravity (agy),
# which both take @path as a file reference). Handles both
#   local   pane -> [bwrap ->] claude|agy          listed with local fd
#   remote  pane -> ssh -> [bwrap ->] claude|agy   listed over ssh
#
# Meant to run inside a tmux popup started from the target pane's directory,
# so the paths stay relative to that pane's cwd.
#
# Usage: fzf-insert-files.sh <target-pane-id> [pane-command] [border-colour]
#        pane-command picks the prefix; queried from tmux if omitted.
#
# Bound in ~/.tmux.conf as prefix + f. The popup is created with -B (no border)
# because fzf draws its own, labelled with the directory being browsed — which
# tmux cannot do, as -T is fixed before this script knows the remote path.
set -euo pipefail

# fzf re-invokes this script to list and to preview, so the remote context has
# to survive as FIF_* rather than as quoting inside fzf's own command strings.
#   --strip-cwd-prefix keeps paths relative (no leading ./), which is what
#   Claude Code's @ syntax and most shell commands both want.
#   fd hides .gitignored files; ctrl-g reloads with --no-ignore to show them.
case "${1:-}" in
--list)
  run=(fd --type f --type d --hidden --exclude .git --strip-cwd-prefix ${2:+--no-ignore})
  ;;
--preview)
  [ -n "${2:-}" ] || exit 0
  # The trailing slash fd puts on a directory (and the find fallback below
  # reproduces) is the only clue available here: a remote path cannot be
  # stat'ed from this side.
  case "$2" in
  */) run=(eza --tree --level=2 --all --ignore-glob=.git --color=always -- "$2") ;;
  *) run=(bat --style=numbers --color=always --line-range=:200 -- "$2") ;;
  esac
  ;;
esac
if [ -n "${run:-}" ]; then
  if [ -n "${FIF_SSH:-}" ]; then
    eval "ssh=($FIF_SSH)"
    # Two things about the remote end. ssh joins its command arguments into one
    # string for the remote shell to re-parse, so the command has to arrive
    # already quoted — argv boundaries do not survive the trip. And it runs a
    # non-interactive, non-login shell, so ~/.local/bin and ~/.cargo/bin are
    # usually off PATH: fd, bat and eza cannot be assumed.
    cmd="$(printf '%q ' "${run[@]}")"
    case ${run[0]} in
    fd) cmd="command -v fd >/dev/null 2>&1 && exec $cmd
find . -mindepth 1 -name .git -prune -o -print | while IFS= read -r p; do
  [ -d \"\$p\" ] && p=\"\$p/\"
  printf '%s\n' \"\${p#./}\"
done" ;;
    bat) cmd="command -v bat >/dev/null 2>&1 && exec $cmd
exec head -n 200 -- $(printf '%q' "$2")" ;;
    eza) cmd="command -v eza >/dev/null 2>&1 && exec $cmd
exec ls -lA -- $(printf '%q' "$2")" ;;
    esac
    run=("${ssh[@]}" "cd $(printf '%q' "$FIF_DIR") || exit 1
$cmd")
  fi
  # A directory preview has no natural size limit the way bat's --line-range
  # gives one, and fzf only ever shows a screenful. The cap is a pipeline, which
  # cannot be exec'd away, so leave explicitly rather than falling through into
  # the picker below.
  case "$1" in
  --preview) "${run[@]}" | head -n 200 || exit 0 ;;
  *) exec "${run[@]}" ;;
  esac
  exit 0
fi

PANE="${1:?target pane id required}"
PANE_CMD="${2:-$(tmux display-message -p -t "$PANE" '#{pane_current_command}')}"
COLOUR="${3:-blue}"
SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
. "$(dirname "$SELF")/ssh-pane.sh"

die() { tmux display-message "files: $*"; exit 1; }

if [ "$PANE_CMD" = "ssh" ]; then
  pane_ssh || die "no ssh client under this pane"

  # One round trip turns the title's path into a real directory, decides the
  # prefix, and formats it for the border label.
  title="$(pane_remote_path)"

  set +e
  out="$("${SSH[@]}" sh -s -- "$(printf '%q' "$title")" <<'REMOTE'
d=$1
case $d in "~") d=$HOME ;; "~/"*) d=$HOME/${d#"~/"} ;; esac
cwds=$(for p in $(pgrep -x 'claude|agy' 2>/dev/null); do readlink /proc/$p/cwd; done | sort -u)
# Claude owns the title while it runs; then the only clue left is claude itself.
[ -n "$d" ] || { set -- $cwds; [ $# = 1 ] || exit 4; d=$1; }
cd "$d" 2>/dev/null || exit 3
d=$(pwd -P)
# @refs only when a claude or agy is sitting at, or above, that directory
p=0
for w in $cwds; do case $d in "$w" | "$w"/*) p=1 ;; esac; done
case $d in "$HOME"/*) disp="~${d#"$HOME"}" ;; *) disp=$d ;; esac
printf '%s\n%s\n%s\n' "$d" "$p" "$disp"
REMOTE
  )"
  rc=$?
  set -e
  case $rc in
  0) ;;
  3) die "remote directory not found: $title" ;;
  4) die "cannot tell which remote directory this pane is in" ;;
  *) die "ssh failed (exit $rc)" ;;
  esac

  export FIF_DIR="$(sed -n 1p <<<"$out")"
  export FIF_SSH="$(printf '%q ' "${SSH[0]}" -o BatchMode=yes "${SSH[@]:1}")"
  [ "$(sed -n 2p <<<"$out")" = 1 ] && PREFIX="@" || PREFIX=""
  LABEL="${SSH[-1]}:$(sed -n 3p <<<"$out")"
else
  # Keying off the *foreground* process is deliberate: a pane running a shell —
  # including one where Claude is suspended with C-z — wants plain paths. Add a
  # case here for any other program with its own path syntax.
  case "$PANE_CMD" in
  claude | agy) PREFIX="@" ;;
  bwrap) descendant 'claude|agy' >/dev/null && PREFIX="@" || PREFIX="" ;;
  *) PREFIX="" ;;
  esac
  LABEL="${PWD/#$HOME/\~}"
fi

self="$(printf '%q' "$SELF")"
# Stream into fzf rather than buffering the listing: on a large tree the popup
# has to come up at once and fill in, not sit blank while the remote indexes.
# stderr is held aside so a listing that fails is still reported, rather than
# looking like an empty directory.
err="$(mktemp)"
trap 'rm -f "$err"' EXIT

selection="$(
  "$SELF" --list 2>"$err" |
    fzf --multi \
      --prompt="${PREFIX:-> } " \
      --height=100% \
      --border=rounded \
      --border-label="  Files & dirs  $LABEL " \
      --border-label-pos=3 \
      --color="border:$COLOUR,label:$COLOUR" \
      --header='ctrl-g: include gitignored' \
      --bind="ctrl-g:reload($self --list --no-ignore)+change-header(gitignored included)" \
      --preview="$self --preview {}" \
      --preview-window='right:60%'
)" || true

if [ -z "$selection" ]; then
  if [ -s "$err" ]; then die "$(head -2 "$err" | tr '\n' ' ')"; fi
  exit 0
fi

text=""
while IFS= read -r file; do
  [ -n "$file" ] && text+="$PREFIX$file "
done <<<"$selection"
text="${text% }"

# -l sends the string literally instead of interpreting it as key names
tmux send-keys -t "$PANE" -l "$text"
