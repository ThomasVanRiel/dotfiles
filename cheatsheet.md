# Command cheatsheet

Rare commands that are easy to forget. Use one entry per task and write the
heading in the words you would search for later.

## rsync — copy or mirror a directory

```sh
# Preview a local copy; remove --dry-run when satisfied
rsync -avhP --update --exclude='.git/' --dry-run <source>/ <destination>/

# Copy to a remote host over SSH
rsync -avhP --update --exclude='.git/' <source>/ <user>@<host>:<destination>/

# Preview an exact mirror; --delete removes destination-only files
rsync -avhP --delete --dry-run <source>/ <destination>/
```

### Flags

- `-a`, `--archive` (`-rlptgoD`): recurse and preserve links, permissions,
  times, owner, group, devices, and special files. Add `-HAX` for hard links,
  ACLs, and xattrs.
- `-v`, `--verbose`: show transferred files.
- `-h`, `--human-readable`: make sizes easier to read.
- `-P`: keep partial files and show per-file progress (`--partial --progress`).
- `-u`, `--update`: skip files that are newer at the destination.
- `-n`, `--dry-run`: preview without changing anything.
- `--exclude='<pattern>'`: skip matching paths; repeat for multiple patterns.
- `--delete`: remove destination-only files; preview this with `--dry-run`.
- `-e 'ssh -p <port>'`: use a custom SSH command or port.

A trailing `/` on the source copies its contents; without it, rsync copies the
source directory itself.

## grep — search recursively

```sh
# Find literal text recursively, ignoring common generated directories
grep -rniF --exclude-dir={.git,node_modules} '<text>' .

# Search selected file types with a regular expression
grep -rniE --include='*.js' --include='*.ts' '<regex>' .

# Show a match with three lines of surrounding context
grep -FnC 3 '<literal text>' <file>

# Print only names of files containing a match
grep -rlF '<text>' <path>
```

### Flags

- `-r`, `--recursive`: search directories recursively; `-R` also follows
  symlinks.
- `-n`, `--line-number`: print line numbers.
- `-i`, `--ignore-case`: ignore letter case.
- `-F`, `--fixed-strings`: treat the pattern as literal text.
- `-E`, `--extended-regexp`: use extended regular expressions.
- `-w`, `--word-regexp`: match whole words only.
- `-v`, `--invert-match`: print lines that do not match.
- `-l`, `--files-with-matches`: print matching file names only.
- `-C <n>`: show context; use `-A <n>` or `-B <n>` for only after or before.
- `--include='<glob>'`, `--exclude='<glob>'`: filter file names.
- `--exclude-dir='<glob>'`: skip matching directories.

## eza — detailed listings

```sh
e <path>                         # detailed view with Git information
ea <path>                        # include hidden files
et <path>                        # tree, four levels deep, with icons, without .git
etl <path>                       # et, colored and paged through less
e --tree --level=<depth> <path>  # tree with a custom depth
e --sort=size --reverse <path>   # largest entries first
e --only-dirs <path>             # directories only
e --git-ignore <path>            # hide Git-ignored files
```

### Flags

The `e` alias expands to
`eza --long --links --group --color=auto --git --git-repos`.

- `-l`, `--long`: show the detailed table view.
- `-a`, `--all`: include hidden files; used by `ea`.
- `-H`, `--links`: show the number of hard links.
- `-g`, `--group`: show each file's group.
- `--git`: show per-file Git status.
- `--git-repos`: show Git repository status for directories.
- `-T`, `--tree`: display a tree; used by `et` and `etl` with `--level=4`.
- `-L <depth>`, `--level=<depth>`: limit recursion depth.
- `-s <field>`, `--sort=<field>`: sort by `name`, `date`, `size`, `type`, etc.
- `-r`, `--reverse`: reverse the sort order.
- `-D`, `--only-dirs`: list directories only; `-f` lists files only.
- `--total-size`: calculate each directory's size from its contents; slower on
  large directory trees.
- `--git-ignore`: hide files ignored by Git.
- `-I '<globs>'`, `--ignore-glob='<globs>'`: hide pipe-separated globs.

## Fuzzy selection in Zsh

The fzf integration adds fuzzy selection directly to the command line:

- `**<Tab>`: complete whatever the command expects, such as files with
  `nvim **<Tab>`, directories with `cd **<Tab>`, hosts with `ssh **<Tab>`, or
  processes with `kill **<Tab>`.
- `Ctrl-T`: select files or directories and paste their paths at the cursor.
- `Ctrl-R`: search shell history and paste the selected command.
- `Alt-C`: select a directory and change to it.

## Fuzzy selection into a tmux pane

`prefix + f` picks files with fzf and types them straight into the pane you came
from, so the paths land at the cursor without a clipboard round-trip:

- The pane's process tree decides the format: `@path` references if it is
  running Claude Code, bare paths anywhere else.
- `Tab` marks several files; `Enter` sends them all, space-separated.
- Paths are relative to the pane's working directory, which is what Claude Code
  resolves `@` against, so run Claude from the project root.
- `fd` skips anything in `.gitignore`, so ignored secrets never show up.
- Inside Claude Code itself, `Ctrl-G` opens the prompt in `$EDITOR` if a
  selection is easier to assemble there.

`prefix + F` does the same for code symbols (functions, methods, structs,
traits, classes, ...) using tree-sitter:

- `Enter` inserts `@path:line (Symbol)` in Claude Code / agy panes and bare
  `Symbol` everywhere else.
- `Alt-Enter` inserts the symbol name only; `Ctrl-l` inserts `(@)path:line`
  only.
- `Ctrl-g` toggles struct fields, enum variants, and constants; `Tab`
  multi-selects.

## restic — browse or restore a backup from the home server

```sh
# Point restic at the rest-server repo (--private-repos: path starts with the user)
export RESTIC_REPOSITORY='rest:http://<user>:<htpasswd-pass>@<host>:8484/<user>/<repo>'
export RESTIC_PASSWORD_FILE=~/.restic-pass   # optional; otherwise it prompts

# List snapshots, optionally for one machine
restic snapshots --host <hostname>

# Mount read-only and browse in a second terminal; Ctrl-C to unmount
mkdir -p ~/restic && restic mount ~/restic

# Restore a subtree directly (faster than copying from the mount)
restic restore latest --host <hostname> --target ~/restored --include '/C/Users/<name>/Documents'
```

### Flags

- `-r <repo>`, `--repo`: repository URL; overrides `RESTIC_REPOSITORY`.
- `--host <name>`: filter snapshots by the machine that made them.
- `--target <dir>`: where `restore` writes files.
- `--include '<path>'`, `--exclude '<path>'`: restore only or skip matching
  paths; Windows drives appear as `/C/...`.
- `latest`: the newest snapshot; use a snapshot ID from `restic snapshots`
  for older ones.

The mount has `snapshots/`, `hosts/<hostname>/`, `ids/` and `tags/`; each
snapshot holds the backed-up tree. The URL has two passwords: the htpasswd one
goes in the URL (URL-encode special characters, like `@` as `%40`), and the
repository password is the one restic asks for. If `mount` says `fusermount`
is not found, install `fuse2` (`sudo pacman -S fuse2`).
