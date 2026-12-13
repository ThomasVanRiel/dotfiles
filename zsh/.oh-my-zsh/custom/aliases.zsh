alias ta="tmux a"
alias claudecommit='claude --model haiku "/commit"'
alias dps='docker ps -a --format "table {{.Names}}\t{{.Status}}"'
alias e='eza --long --links --group --color=auto --git --git-repos' 
alias ea='e -a'
alias et='eza --tree --level=4 --icons --ignore-glob=.git'
# et, but colored and paged (color is forced, so only for viewing)
# LESSUTFCHARDEF: treat the Nerd Font private-use ranges as printable so less shows the icons
etl() { eza --tree --level=4 --icons=always --color=always --ignore-glob=.git "$@" | LESSUTFCHARDEF=E000-F8FF:p,F0000-FFFFD:p less -R; }
alias gdt='git difftool'
alias glg='git lg'
# yazi: `Q` exits *and* cds to the last browsed dir, `q` exits where you started.
# (Swapped from yazi's defaults via keymap.toml.)
y() {
  local cwd_file
  cwd_file="$(mktemp -t yazi-cwd.XXXXXX)"
  yazi --cwd-file="$cwd_file" "$@"
  local cwd
  if cwd="$(<"$cwd_file")" && [[ -n "$cwd" && "$cwd" != "$PWD" ]]; then
    builtin cd -- "$cwd"
  fi
  rm -f -- "$cwd_file"
}
toserver() {
  if (( $# < 1 || $# > 2 )); then
    print -u2 'usage: toserver <source> [remote-name]'
    return 2
  fi

  local source="${1:A}"
  if [[ ! -e "$source" ]]; then
    print -u2 -- "toserver: no such file or directory: $1"
    return 1
  fi

  local name="${2:-${source:t}}"
  case "$name" in
    '' | '.' | '..' | *[!A-Za-z0-9._-]*)
      print -u2 -- 'toserver: remote name may only contain letters, numbers, ., _, and -'
      return 2
      ;;
  esac

  if [[ -d "$source" ]]; then
    rsync -avz --delete --chmod=D755,F644 -- \
      "$source/" "nauvis:/var/www/docs/$name/"
  else
    rsync -avz --chmod=F644 -- \
      "$source" "nauvis:/var/www/docs/$name"
  fi
}
venv() {
  if [[ -n "$VIRTUAL_ENV" ]]; then
    deactivate
    return
  fi

  local dir="$PWD"
  local names=(.venv venv .env env)
  while true; do
    for name in "${names[@]}"; do
      if [[ -f "$dir/$name/bin/activate" ]]; then
        source "$dir/$name/bin/activate"
        echo "Activated venv at $dir/$name"
        return
      fi
    done
    [[ "$dir" == "/" ]] && break
    dir="$(dirname "$dir")"
  done

  echo "No virtualenv found in current or parent directories." >&2
  return 1
}

pacup() {
  local updates
  updates=$(checkupdates)
  if [[ -z "$updates" ]]; then
    echo "No updates available."
    return 0
  fi
  print -r -- "$updates" | awk '
    function strip(v,   r) { r=v; sub(/^[0-9]+:/,"",r); sub(/-[^-]*$/,"",r); return r }
    BEGIN { RED="\033[1;31m"; ORANGE="\033[38;5;208m"; GREEN="\033[32m"; RST="\033[0m" }
    {
      split(strip($2), o, /[.+_]/); split(strip($4), n, /[.+_]/)
      if      (o[1] != n[1]) { c=RED;    l="MAJOR" }
      else if (o[2] != n[2]) { c=ORANGE; l="minor" }
      else                   { c=GREEN;  l="patch" }
      printf "%s%-6s%s  %s\n", c, l, RST, $0
    }'
  echo
  read -q "?Proceed with pacman -Syu? [y/N] " && echo && sudo pacman -Syu
}
# cd into a running agentbox sandbox: `cdagentbox` -> its /tmp, `cdagentbox /home/thomas` -> elsewhere.
# The box's /tmp is a private tmpfs, only reachable via /proc/<pid>/root while it runs.
# Picks the newest claude whose mount namespace differs from ours, i.e. one inside a box.
cdagentbox() {
  local pid mine="$(readlink /proc/self/ns/mnt)" found=()
  for pid in $(pgrep -x claude); do
    [[ "$(readlink /proc/$pid/ns/mnt 2>/dev/null)" != "$mine" ]] && found+=($pid)
  done
  if (( ! ${#found} )); then
    print -u2 'cdagentbox: no running agentbox claude found'
    return 1
  fi
  (( ${#found} > 1 )) && print -u2 "cdagentbox: ${#found} boxes running (${found[*]}), using newest"
  builtin cd -- "/proc/${found[-1]}/root${1:-/tmp}"
}
alias pipi="pip"
alias wgup="sudo WG_QUICK_USERSPACE_IMPLEMENTATION=wireguard-go wg-quick up surfshark"
alias wgdown="sudo WG_QUICK_USERSPACE_IMPLEMENTATION=wireguard-go wg-quick down surfshark"
alias wgstat="sudo wg show"
