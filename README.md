# Dotfiles

A shell-first configuration tree for zsh and Bash: prompt, aliases, shell
helpers, PATH handling, and optional settings for many command-line tools.
It is applied with [envmaker](https://github.com/sasuw/envmaker), which links
the right packages into your home directory with GNU Stow.

You use this repository as the shared, generic layer. Your own settings go
into a second, private repository that envmaker stacks on top, so you can
update the generic layer without losing your changes.

## How it fits together

```mermaid
flowchart LR
    subgraph sources["Your checkouts"]
        generic["~/dotfiles<br/>this repository<br/>(generic, lower priority)"]
        personal["~/dotfiles-personal<br/>your private repository<br/>(optional, higher priority)"]
    end
    envmaker["envmaker<br/>selects packages and<br/>picks one owner per file"]
    stow["GNU Stow 2.4.1"]
    home[/"$HOME<br/>symlinks such as ~/.zshrc"/]
    shell(["zsh or Bash<br/>reads the linked files"])

    generic --> envmaker
    personal --> envmaker
    envmaker --> stow --> home --> shell
```

The tree uses envmaker's layout:

| Directory                    | What it holds                                     | When it is linked                    |
| ---------------------------- | ------------------------------------------------- | ------------------------------------ |
| `common/`                    | zsh, Bash, aliases, shell helpers, XDG settings   | Always                               |
| `parts/application/COMMAND/` | Settings for one command-line tool                | When `COMMAND` is installed          |
| `parts/ostype/OS/`           | Settings for `linux`, `macos` or `bsd`            | On that operating system             |
| `parts/NAME/`                | Larger optional setups, such as `nvm` or `golang` | When the script `rules/NAME` exits 0 |

When both repositories provide the same file, for example `~/.zshrc`, your
personal copy wins as a whole. See
[Personal configuration](#add-your-personal-configuration).

Git uses one shared `~/.gitconfig` from this repository. It loads optional
`~/.gitconfig-private`, `~/.gitconfig-company` and `~/.gitconfig-projects`
files, so higher layers can add settings without replacing the shared file.
The shared file sets `user.useConfigOnly`. Put author identities in the
appropriate private include. For etckeeper, the exact `/etc/.git` route loads
`~/.gitconfig-etckeeper` so Git can infer the committer name when etckeeper
supplies the email. Other repositories, including repositories nested under
`/etc`, still require an explicit identity.

## Install

### What you need

- Git, zsh, Perl 5.16 or newer, and `hostname`. Bash is optional; it gets a
  smaller setup than zsh (see [After the install](#after-the-install)).
- Standard Unix tools, including `find`, `readlink` and `xargs`. Some helper
  functions also use `realpath` and `sort`. The configuration writers need
  `jq` to read an export inventory.
- GNU Stow 2.4.1 installed at exactly `/opt/stow-2.4.1/bin/stow`, together
  with its matching Perl modules. A `stow` found elsewhere on `PATH` is not
  used.
- For the checks only: Python 3 and Gitleaks 8.16.0.

Linux is tested. macOS and FreeBSD have not been verified yet and may need GNU
versions of some tools.

Try the first install in a disposable user account, and read `common/`,
`parts/` and `rules/` before you apply anything. Installed applications
select their settings automatically. Rule scripts and the `hostname` command
run even during a preview, so only use sources you trust. The tree needs no
package manager and no secret store; optional packages need their
applications.

### Steps

```mermaid
flowchart LR
    clone["1. Clone dotfiles<br/>and envmaker"] --> stow["2. Install and check<br/>GNU Stow 2.4.1"]
    stow --> preview["3. Preview<br/>plan and --dry-run"]
    preview --> apply["4. Apply<br/>execstow restow"]
    apply --> shell["5. Start a new shell"]
```

1. Clone this repository and envmaker:

   ```bash
   git clone https://github.com/sasuw/dotfiles "$HOME/dotfiles"
   git clone https://github.com/sasuw/envmaker "$HOME/envmaker"
   export DOTFILE_DIR="$HOME/dotfiles"
   ```

   `DOTFILE_DIR` names this generic checkout. Its default is `$HOME/dotfiles`.

2. Install GNU Stow 2.4.1 under `/opt` as described in envmaker's
   [Stow prerequisite guide](https://github.com/sasuw/envmaker/blob/90004deb4b9c328163bdcb2f0f6ceb25b4111d13/docs/prerequisites.md).
   In short: download and verify `stow-2.4.1.tar.gz` from GNU, then in the
   extracted source run:

   ```bash
   ./configure --prefix=/opt/stow-2.4.1
   make
   sudo make install
   ```

   Only the last command needs administrator rights. Then check that the
   executable and its modules match. envmaker runs Stow with the Perl named on
   the first line of the Stow executable, so run the probe with that Perl:

   ```bash
   cd "$HOME/envmaker"
   /opt/stow-2.4.1/bin/stow --version
   head -n 1 /opt/stow-2.4.1/bin/stow
   # Replace /usr/bin/perl with the interpreter that the previous line printed;
   # for "#!/usr/bin/env perl", use perl.
   /usr/bin/perl bin/stow_probe.pl /opt/stow-2.4.1/bin/stow 2.4.1
   ```

   The probe prints JSON. It must report version `2.4.1` and an existing
   `Stow.pm`.

3. Preview what will be linked. Use a one-source stack even if you have no
   personal repository yet; you can add one later without migrating links:

   ```bash
   bash "$HOME/envmaker/envmaker.sh" --source generic="$DOTFILE_DIR" listdirs
   bash "$HOME/envmaker/envmaker.sh" --source generic="$DOTFILE_DIR" plan
   bash "$HOME/envmaker/envmaker.sh" --source generic="$DOTFILE_DIR" --dry-run execstow restow
   ```

   `listdirs` shows the selected directories, and `plan` shows which file
   each link will point to. The preview checks selection and ownership but
   does not run the full Stow simulation, so a successful preview is not a
   guarantee. Files you edit between preview and apply are used as they are
   at apply time.

4. Apply, then list the links envmaker recorded:

   ```bash
   bash "$HOME/envmaker/envmaker.sh" --source generic="$DOTFILE_DIR" execstow restow
   bash "$HOME/envmaker/envmaker.sh" ls
   ```

   envmaker refuses to replace existing files or links it does not own.
   Move such a file out of the way yourself, then apply again. Equal content
   does not count as ownership. If your home already has links from an older
   Stow setup, [migrate them](#move-from-existing-stow-links) instead. Do
   not run plain `stow` to get around a refusal.

5. Start a new shell:

   ```bash
   exec zsh
   ```

   Bash users run `exec bash` instead.

### After the install

- zsh loads everything in `~/.shellinclude/`: first all `*.sh` files, then all
  `*.zsh` files, each in name order. Bash does not read that directory; it
  loads only `00-personal-root.sh`, `01-personal-env.sh`, `java-exports.sh`
  and the Maven includes from it. The helper scripts below and
  `zz-personal-settings.sh` therefore affect zsh only.
- The SSH shell include resets terminal colors after an interactive `ssh`
  command exits. Open a new zsh after restowing to load the `ssh` function.
- `.zshenv` loads `.zshvars`, `.zshversions`, `.bin/common.sh` and
  `.bin/lib/dotfiles_root.sh`. If your personal repository overrides one of
  these files, keep it compatible with the others.
- Put early personal environment settings into
  `~/.shellinclude/01-personal-env.sh`. Both shells load it before the prompt
  is set up.
- Interactive zsh adds `~/.bin` to `PATH`. In other shells, call
  `"$HOME/.bin/command"` or set `PATH` yourself. `bash -c` inherits its
  parent's `PATH`.
- After you add files, preview and run `execstow restow` again before you
  reload the shell. After editing files that are already linked, a new shell
  is enough.
- If your generic checkout is not at `$HOME/dotfiles`, set `DOTFILE_DIR` in
  your environment or in `~/.shellinclude/00-personal-root.sh`. A value from
  the environment wins. Paths with spaces work. zsh exports the result, so a
  shell started from another one keeps the old value; change
  `00-personal-root.sh` and then open a new terminal.
- Tool versions are pinned in the tree: Stow and JMeter in
  `common/zsh/.zshversions`, LEGO in `common/zsh/.zshvars`. The rule scripts
  read the pins from their own repository, so they work before anything is
  linked. If your personal repository overrides one of these files, the
  generic rules still use the generic pins.
- The optional `stow`, `jmeter` and `lego` parts expect
  `/opt/stow-VERSION`, `/opt/apache-jmeter-VERSION` and
  `/opt/lego_vVERSION_OS_ARCH/lego`. Set `STOW_INSTALL_ROOT`,
  `JMETER_INSTALL_ROOT` or `LEGO_INSTALL_ROOT` to use another directory
  instead of `/opt`, and export it both where you run envmaker and in your
  shell, for example in `01-personal-env.sh`. `STOW_INSTALL_ROOT` only changes
  the Stow that the `stow` part adds to `PATH`; envmaker itself always uses
  `/opt/stow-2.4.1/bin/stow`.
- In zsh, the prompt uses plain spacing when the character set is not UTF-8.
  The Bash prompt always uses a thin Unicode space and needs a UTF-8 locale.

## Add your personal configuration

```mermaid
flowchart LR
    subgraph generic["generic: ~/dotfiles"]
        g_zshrc[".zshrc"]
        g_alias[".shellinclude/aliases.sh"]
    end
    subgraph personal["personal: ~/dotfiles-personal"]
        p_zshrc[".zshrc"]
        p_settings[".shellinclude/zz-personal-settings.sh"]
    end
    subgraph home["$HOME"]
        h_zshrc["~/.zshrc"]
        h_alias["~/.shellinclude/aliases.sh"]
        h_settings["~/.shellinclude/zz-personal-settings.sh"]
    end
    h_zshrc -->|links to| p_zshrc
    h_alias -->|links to| g_alias
    h_settings -->|links to| p_settings
    g_zshrc -.-|hidden| p_zshrc
```

1. Create an empty private repository with the same layout:

   ```bash
   bash "$HOME/envmaker/envmaker.sh" init "$HOME/dotfiles-personal"
   ```

   This runs `git init` locally. It creates no remote and publishes nothing.
   Keep credentials out of Git.

2. Register both repositories, lowest priority first. Keep a copy of any
   existing configuration, then put these lines into
   `${XDG_CONFIG_HOME:-$HOME/.config}/envmaker/config` (create the
   directory if needed):

   ```text
   source.generic="$HOME/dotfiles"
   source.personal="$HOME/dotfiles-personal"
   ```

   Remove an old `dotfiles_dir` line; envmaker refuses a file that has both.
   The file is data, not shell code: only a leading `~`, `$HOME` or `${HOME}`
   is expanded. To keep only the generic layer, keep just the first line.
   Every registered directory must exist.

3. Add packages under `common/`, `parts/` and `rules/` of your personal
   repository, as in this one. Then preview and apply the stack:

   ```bash
   bash "$HOME/envmaker/envmaker.sh" listdirs
   bash "$HOME/envmaker/envmaker.sh" plan
   bash "$HOME/envmaker/envmaker.sh" explain .zshrc
   bash "$HOME/envmaker/envmaker.sh" --dry-run execstow restow
   bash "$HOME/envmaker/envmaker.sh" execstow restow
   bash "$HOME/envmaker/envmaker.sh" ls
   exec zsh
   ```

   `explain` shows which repository provides a file and which copies it
   hides. `ls` shows the recorded links without looking at the repositories
   again.

   For a single run, repeated `--source ID=PATH` options replace the whole
   configured list, in order:

   ```bash
   bash "$HOME/envmaker/envmaker.sh" \
     --source generic="$DOTFILE_DIR" \
     --source personal="$HOME/dotfiles-personal" explain .zshrc
   ```

   `--source` cannot be combined with `--dotfiles-dir`, which selects
   envmaker's single-repository mode.

### Which copy wins

- The higher repository wins a whole file, even if both copies are
  identical. If you copied a file into your personal repository and never
  changed it, later generic updates to that file do not reach you.
- Files are not merged. Editing `~/.zshrc` edits the copy that currently wins.
  An editor that replaces the link with a regular file makes envmaker refuse
  the next apply until you move that file.
- Delete, ignore or deselect your personal copy, and the next apply links the
  generic one again. An empty personal repository changes nothing.
- Removing a repository from the list removes its recorded links on the next
  apply. This is not a general cleanup of your home directory.
- Two copies of the same file in one repository, or a file in one repository
  where the other has a directory, are errors. Package names do not affect
  priority.
- Rules and hooks belong to their own repository. A rule in one repository
  never disables a package in the other. Hooks run in repository order; hooks
  with the same name run in both.
- For personal zsh settings, use
  `common/personal/.shellinclude/zz-personal-settings.sh` in your personal
  repository. Its name makes it load after the generic `*.sh` includes, but
  before the generic `*.zsh` includes and before the rest of `.zshrc`. Bash
  does not load it.

### Helper scripts that write configuration

`add_to_path.sh` adds a directory to `PATH`, and `add_function_for_cmd.sh`
adds a shell function. Both refuse to write to a file that may be published
unless you ask for it with `--public`. This repository is published, so its
files count as published. Your personal repository from step 1 counts as
unknown until it lists its include files as personal. Do that once before
the first write. You create, stage and commit three files yourself:
`common/shellutil/.shellinclude/zz-personal-paths.sh`,
`common/alias/.shellinclude/zz-personal-aliases.sh` and
`docs/plans/public_release_inventory.json`. First check the repository. This
block only reads: it writes, stages and commits nothing, and it stops at the
first problem.

```sh
(
  export GIT_OPTIONAL_LOCKS=0
  stop() { echo "Stop: $*" >&2; exit 1; }
  cd "$HOME/dotfiles-personal" || stop 'no ~/dotfiles-personal'
  top=$(git rev-parse --show-toplevel) || stop 'not a Git checkout'
  here=$(pwd -P)
  [ "$top" = "$here" ] || stop "the checkout starts at $top"
  [ ! -e .dotfiles-public-export ] || stop 'this is the published checkout'
  for op in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply; do
    op_path=$(git rev-parse --git-path "$op") || stop 'git rev-parse failed'
    [ ! -e "$op_path" ] || stop "finish or abort the merge, rebase or cherry-pick ($op)"
  done
  inventory=docs/plans/public_release_inventory.json
  todo=
  for file in common/shellutil/.shellinclude/zz-personal-paths.sh \
    common/alias/.shellinclude/zz-personal-aliases.sh "$inventory"; do
    part=$file
    while :; do
      [ ! -L "$part" ] || stop "$part is a symlink"
      case $part in */*) part=${part%/*} ;; *) break ;; esac
    done
    [ -f "$file" ] || [ ! -e "$file" ] || stop "$file is not a regular file"
    [ -e "$file" ] || todo=yes
    tag=$(git ls-files -v -- "$file") || stop 'git ls-files failed'
    case $tag in [[:lower:]]* | S*) stop "$file is marked assume-unchanged or skip-worktree" ;; esac
    change=$(git status --porcelain --no-renames --untracked-files=all -- "$file") ||
      stop 'git status failed'
    case $change in D* | ?D*) stop "$file is deleted in Git; restore it or commit the deletion" ;; esac
    [ -z "$change" ] || { echo "$change"; todo=yes; }
    if git check-ignore -q -- "$file"; then stop "$file is ignored by Git"
    elif [ "$?" -ne 1 ]; then stop 'git check-ignore failed'; fi
  done
  if [ -e "$inventory" ]; then
    jq -e '.files | type == "array"' "$inventory" > /dev/null ||
      stop "$inventory is empty or invalid; repair it and commit nothing until then"
    for file in common/shellutil/.shellinclude/zz-personal-paths.sh \
      common/alias/.shellinclude/zz-personal-aliases.sh; do
      layers=$(jq -c --arg s "$file" '[.files[] | objects | select(.source == $s) | .layer]' \
        "$inventory") || stop "cannot read $inventory"
      echo "$file: $layers"
      case $layers in
        '[]') todo=yes ;;
        '["personal"]') ;;
        *) stop "$inventory has conflicting rows for $file; review them" ;;
      esac
    done
  fi
  [ -n "$todo" ] || { echo 'Setup is complete; nothing to change or commit.'; exit 0; }
  echo 'Continue with the steps below.'
)
```

The check is advisory: it describes the repository at the moment it runs.
Keep other editors and Git commands away from `~/dotfiles-personal` until
you have committed, and run the check again right before each step below.
Stop whenever the check, a command or a diff shows a path or a change you
did not expect.

- `Stop:` names what to fix, for example a deleted include, a symlink, an
  ignored path, a file that Git is told not to check for changes (set
  directly or through `core.ignoreStat`; clear it with
  `git update-index --no-assume-unchanged -- FILE` and
  `git update-index --no-skip-worktree -- FILE`) or an unfinished merge.
  Fix it, then run the check again.
- `Setup is complete` means the three files are committed and the inventory
  lists each include once as personal. Nothing needs to change or be
  committed.
- For an empty or invalid inventory, fix the JSON by hand or restore the
  committed version with
  `git restore -- docs/plans/public_release_inventory.json`. Commit nothing
  until the check passes.
- Otherwise the check lists the `git status` lines of the three files and,
  for an existing inventory, the layers it lists for each include. A status
  line comes from your own edits or an earlier attempt, for example a commit
  that a hook refused. Make sure the file and its content are yours before
  you go on, and skip the steps for files that already exist.

Step 1: create the include files that are missing. `set -C` makes the shell
refuse to replace a file that appeared in the meantime.

```sh
(
  set -eC
  cd "$HOME/dotfiles-personal"
  for file in common/shellutil/.shellinclude/zz-personal-paths.sh \
    common/alias/.shellinclude/zz-personal-aliases.sh; do
    if [ ! -e "$file" ]; then mkdir -p "${file%/*}"; : > "$file"; fi
  done
)
```

Step 2, without an inventory: write a draft, check it, and only then link it
to its final name. `ln` refuses to replace an existing file.

```sh
(
  set -eC
  cd "$HOME/dotfiles-personal"
  draft=docs/plans/public_release_inventory.json.new
  mkdir -p docs/plans
  cat > "$draft" <<'EOF'
{
  "files": [
    {"source": "common/shellutil/.shellinclude/zz-personal-paths.sh", "layer": "personal"},
    {"source": "common/alias/.shellinclude/zz-personal-aliases.sh", "layer": "personal"}
  ]
}
EOF
  jq -e '.files | length == 2' "$draft" > /dev/null
  ln "$draft" docs/plans/public_release_inventory.json
  rm "$draft"
)
```

If this stops, the inventory is unchanged and nothing is staged. Delete the
draft `docs/plans/public_release_inventory.json.new`, fix the cause and run
the step again.

Step 2, with an existing inventory: keep it. Add only the rows that the
check showed as `[]` to its `files` list by hand, and leave its other rows
as they are. Afterwards the check shows `["personal"]` for both includes.

```json
{"source": "common/shellutil/.shellinclude/zz-personal-paths.sh", "layer": "personal"},
{"source": "common/alias/.shellinclude/zz-personal-aliases.sh", "layer": "personal"}
```

Step 3: look at all pending changes, stage the three files and read the
staged diff of exactly these files.

```sh
(
  cd "$HOME/dotfiles-personal" || exit 1
  git status --short --untracked-files=all
  git add -- common/shellutil/.shellinclude/zz-personal-paths.sh \
    common/alias/.shellinclude/zz-personal-aliases.sh \
    docs/plans/public_release_inventory.json &&
  git diff --cached -- common/shellutil/.shellinclude/zz-personal-paths.sh \
    common/alias/.shellinclude/zz-personal-aliases.sh \
    docs/plans/public_release_inventory.json
)
```

The diff may show only new include files and the two inventory rows. If it
shows anything else, stop and review it before you commit.

Step 4: commit the three files. Other staged or unstaged changes stay as
they are.

```sh
(
  cd "$HOME/dotfiles-personal" || exit 1
  git commit -m 'Mark the personal includes as private' -- \
    common/shellutil/.shellinclude/zz-personal-paths.sh \
    common/alias/.shellinclude/zz-personal-aliases.sh \
    docs/plans/public_release_inventory.json
)
```

If you already keep PATH entries in a personal `path_additions.sh`,
`add_to_path.sh` writes to the new `zz-personal-paths.sh` from now on; keep
that file and move the entries from `path_additions.sh` into it before the
first write.

Then tell the helpers which repository to change:

```sh
add_to_path.sh --source personal --no-git "$HOME/tools/bin"
add_function_for_cmd.sh --source personal --no-git show_root 'git rev-parse --show-toplevel'
```

To leave out `--source personal`, add this line to the registry
`${XDG_CONFIG_HOME:-$HOME/.config}/envmaker/config`:

```text
writer.default_source=personal
```

```sh
add_to_path.sh --no-git "$HOME/other/bin"
```

To change this repository on purpose, name it and add `--public`:

```sh
add_to_path.sh --source generic --public --no-git "$HOME/tools/bin"
add_function_for_cmd.sh --layer-root "$HOME/dotfiles" --public --no-git show_top 'git rev-parse --show-toplevel'
```

- `--source personal` writes into the root of `source.personal`.
  `add_to_path.sh` uses `common/shellutil/.shellinclude/zz-personal-paths.sh`
  there if it exists, otherwise `path_additions.sh` in the same directory.
  `add_function_for_cmd.sh` uses
  `common/alias/.shellinclude/zz-personal-aliases.sh`, otherwise `aliases.sh`.
  If neither exists, the helper refuses. Create and commit that file first,
  or pass `--file` with a file inside that repository.
- Without a registered stack, name the repository with `--layer-root DIR`, or
  a file with `--file FILE`. `--source` and `--layer-root` cannot be
  combined. With both `--layer-root` and `--file`, the file must be inside
  that root and belong to its Git repository.
- Without `--source`, `--layer-root` or `--file`, the helpers use the source
  named by `writer.default_source`, exactly as `--source ID` would. Without
  that line, or with an empty value, they refuse and ask for a destination.
  An ID that is not registered, a line that appears twice, and the line in a
  registry without `source.*` entries are errors; the helpers never fall back
  to another repository. envmaker ignores the line.
- How the helpers decide whether the final file, after following symlinks,
  is published:
  1. A `.dotfiles-public-export` file in the file's directory or in any
     directory above it marks it as published. This repository has one at
     its root.
  2. Otherwise only `docs/plans/public_release_inventory.json` at the root of
     the file's Git checkout counts. Its `files` row for the file's path
     decides: `personal` and `excluded` are private, `generic` is published.
     A file without a row is unknown, and so is a file outside any Git
     checkout. An inventory in a subdirectory is ignored.
  3. A file listed as private that has more than one hard link is unknown:
     its other names might be published.

  The helpers read only `source` and `layer` of each `files` row; reading the
  inventory needs `jq`.

- A published or unknown file needs an explicit destination and `--public`.
  The default never writes there, even with `--public`.
- Just before appending, and before a preview, the helpers check the file
  again: the same file, reached through the same directories, with the same
  result. Otherwise they stop without writing.
- `--dry-run` shows the change. Without `--no-git`, the helper stages,
  commits and pushes the changed file. Before that it checks that the file is
  tracked and unchanged, that the branch is not detached and that a push
  remote exists; a `--dry-run` without `--no-git` runs these checks too.
  A refusal leaves the file, the Git index and the branch unchanged in every
  mode.
- `add_function_for_cmd.sh` refuses a function name that its own repository
  or any registered repository already defines in its shell startup files or
  includes, and a name that is already a zsh command or builtin unless you
  pass `--force`. It refuses to run while the registry is invalid, whichever
  destination option you use. It also refuses when it cannot read a scanned
  repository, a directory below its `common/` or `parts/`, or a shell file
  there, or cannot resolve a symlink among them, because the duplicate check
  would be incomplete.

For a new application include, run
`dotfiles_add_application_config <layer-root> <application-name> [config-name]`
in an interactive zsh. It creates
`parts/application/APP/CONFIG/.shellinclude/CONFIG_APP.sh`, or `APP.sh` when
`CONFIG` equals `APP` (`CONFIG` defaults to `default`). It never overwrites a
file and does not touch Git. The repository
needs a `parts/application` directory; without it the function only reports
"Invalid destination or configuration name".

## Move from existing Stow links

If your home already has links from plain Stow or from envmaker's
single-repository mode, register the repository that owns them first, as
above. A normal apply refuses to take over such links. Then migrate them.
Replace `generic` with the ID of the repository that owns the old links:

```bash
bash "$HOME/envmaker/envmaker.sh" --yes --dry-run migrate --from generic
bash "$HOME/envmaker/envmaker.sh" --yes migrate --from generic
bash "$HOME/envmaker/envmaker.sh" ls
```

Only exact relative Stow links into selected packages of that repository
qualify; equal content or an absolute link does not. The switch is not
atomic: if it stops after the old links were removed, recover as described
below. After a successful migration, use the normal preview and
`execstow restow` for updates.

## Recover an interrupted operation

```mermaid
flowchart LR
    stopped(["Apply or migration<br/>was interrupted"]) --> inspect["recover inspect<br/>read the report"]
    inspect --> resume["recover resume<br/>finish the new state"]
    inspect --> restore["recover restore<br/>go back to the old links"]
```

Keep `HOME` and `XDG_STATE_HOME` as they were for the interrupted run, and
read the report first:

```bash
bash "$HOME/envmaker/envmaker.sh" recover inspect
```

Then choose **one** action:

```bash
# Finish the recorded new state (needs the recorded repositories):
bash "$HOME/envmaker/envmaker.sh" recover resume

# Or put back the previous links or the original migrated links:
bash "$HOME/envmaker/envmaker.sh" recover restore
```

`restore` also works when a repository is missing; the restored links then
point nowhere until it is back. Recovery refuses to touch files that someone
replaced and refuses while a recorded process is still running. Do not delete
envmaker's journal, state or lock files, and do not rerun a failed operation
blindly. envmaker's
[state and recovery reference](https://github.com/sasuw/envmaker/blob/90004deb4b9c328163bdcb2f0f6ceb25b4111d13/docs/overlay_state.md)
and [migration guide](https://github.com/sasuw/envmaker/blob/90004deb4b9c328163bdcb2f0f6ceb25b4111d13/docs/migrate_overlay.md)
have the details.

## Checks and license

Before you send a change, run:

```bash
bash tests/add_to_path_test.sh
python3 -I tests/explicit_destinations_test.py
python3 -I tests/startup_discovery_test.py
python3 -I scripts/scan_public.py --root .
```

The tests cover the PATH helper, the helpers' destination options, and
`DOTFILE_DIR` and version-pin handling. The scan needs Gitleaks 8.16.0 and is
the only check CI runs; see the [scan policy](docs/public_scan.md). Check changed shell files with `bash -n`
and `shellcheck`, or `zsh -n` for zsh files. There is nothing to compile.
Before each release, the maintainers also run a private check for names and
terms that must not be published.

The original content is MIT licensed; see [LICENSE](LICENSE). The owner has
confirmed the right to redistribute it. External programs and plugins keep
their own licenses; that confirmation does not cover dependencies you install
separately.
