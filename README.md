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
- GNU Stow 2.4.1 at exactly `/opt/stow-2.4.1/bin/stow`, together with its
  matching Perl modules. Stage 2 installs it. A `stow` found elsewhere on
  `PATH` is not used.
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
    clone["Clone<br/>dotfiles"] --> run["Run<br/>onboard.sh"]
    run --> s1["1 Check tools<br/>get envmaker"]
    s1 --> s2["2 Install<br/>GNU Stow"]
    s2 --> s4["3+4 Preview<br/>and apply"]
    s4 --> s5["5 Personal repository<br/>optional"]
    s5 --> shell["New shell"]
```

1. Clone this repository:

   ```bash
   git clone https://github.com/sasuw/dotfiles "$HOME/dotfiles"
   ```

2. Run the setup. It skips finished stages, so run it again after a problem:

   ```bash
   "$HOME/dotfiles/onboard/onboard.sh"
   ```

3. Start a new shell:

   ```bash
   exec zsh
   ```

   Bash users run `exec bash` instead.

The setup asks at most four questions:

| When                         | Question                                               | Default |
| ---------------------------- | ------------------------------------------------------ | ------- |
| Stage 1, envmaker is missing | Clone envmaker to `~/envmaker`?                        | yes     |
| Stage 2, Stow is missing     | Run `sudo make install`? (sudo asks for your password) | yes     |
| Stage 4                      | Apply these changes to your home directory?            | yes     |
| Stage 5                      | Set up a personal repository?                          | **no**  |

`onboard.sh --yes` takes every default, so it skips stage 5.
`onboard.sh --dry-run` previews what would happen when envmaker is available.
On a fresh install it previews the envmaker clone and defers the later
stages. Run `onboard.sh check` to get envmaker, then run
`onboard.sh --dry-run` again to preview those stages.

### The stages

Each stage is a script in `onboard/`. Run one on its own when you want only
that step. Every script takes `--help`; the stage scripts also take
`--dry-run`, `--yes` and `--status` (exit 0 when the stage is done). Stage 4
is done only while every planned link is applied, so a file you add later
makes it open again.

| #   | Script                     | What it does                                                      | What it changes                        |
| --- | -------------------------- | ----------------------------------------------------------------- | -------------------------------------- |
| 1   | `01_check_requirements.sh` | Checks the tools above and clones envmaker                        | `~/envmaker`                           |
| 2   | `02_install_stow.sh`       | Downloads Stow 2.4.1, checks its pinned SHA-256, builds, installs | `/opt/stow-2.4.1`                      |
| 3   | `03_preview.sh`            | Shows the packages and links that would change                    | nothing                                |
| 4   | `04_apply.sh`              | Shows that preview, asks, then links your home directory          | links in `$HOME`                       |
| 5   | `05_add_personal.sh`       | Optional: adds your private repository                            | `~/dotfiles-personal`, envmaker config |

`onboard.sh status` shows which stages are done. `onboard.sh preview` runs
only stage 3. Give any stage by name or number.

envmaker refuses to replace files or links it does not own. Move such a
file out of the way, then run stage 4 again. If your home already has links
from an older Stow setup, [migrate them](#move-from-existing-stow-links)
instead. Do not run plain `stow` to get around a refusal.

<details>
<summary>Prefer to type the commands yourself?</summary>

Install GNU Stow 2.4.1 under `/opt` as envmaker's
[Stow prerequisite guide](https://github.com/sasuw/envmaker/blob/05111cbab1cb96300b3b8b1d24f272f3502f87ba/docs/prerequisites.md)
describes. Use the same envmaker commit as the onboarding scripts so the
commands and linked guides match the installed version.

```bash
ENVMAKER_REV=05111cbab1cb96300b3b8b1d24f272f3502f87ba
git clone --no-checkout https://github.com/sasuw/envmaker "$HOME/envmaker" &&
  git -C "$HOME/envmaker" checkout --quiet --detach "$ENVMAKER_REV" &&
  bash "$HOME/envmaker/envmaker.sh" --source generic="$HOME/dotfiles" plan &&
  bash "$HOME/envmaker/envmaker.sh" --source generic="$HOME/dotfiles" --dry-run execstow restow &&
  bash "$HOME/envmaker/envmaker.sh" --source generic="$HOME/dotfiles" execstow restow
```

`plan` shows which file each link will point to. The preview checks
selection and ownership but does not run the full Stow simulation, so a
successful preview is not a guarantee. `listdirs` shows the selected
directories and `ls` the links envmaker recorded.

</details>

### After the install

- Bash and zsh load the optional early includes in this order:
  `00-private-values.sh`, `00-private-root.sh`, `01-personal-env.sh`,
  `01-site-env.sh` and `01-private-env.sh`. Bash also loads `java-exports.sh`
  and the Maven includes. zsh loads the remaining readable `*.sh` files
  followed by `*.zsh` files in name order. `zz-personal-settings.sh` affects
  zsh only.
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
  your environment or in `~/.shellinclude/00-private-root.sh`. A value from
  the environment wins. Paths with spaces work. zsh exports the result, so a
  shell started from another one keeps the old value; change
  `00-private-root.sh` and then open a new terminal.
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

Run stage 5 (the setup offers it at the end):

```bash
"$HOME/dotfiles/onboard/05_add_personal.sh"
```

It asks once, then does five things:

1. Creates `~/dotfiles-personal` as a local Git repository. It has no remote
   and publishes nothing. Keep credentials out of Git. `--dir DIR` picks
   another place.
2. Registers it after this repository in
   `${XDG_CONFIG_HOME:-$HOME/.config}/envmaker/config`, so it wins. It only
   adds lines at the end and checks the result with envmaker first. If the
   file already registers a personal repository, the script uses that one
   and refuses a different `--dir`. When adding a source, choose a path without
   control characters or double quotes. Envmaker checks existing source paths.
3. Makes it the default target of the [helper scripts](#save-path-entries-and-shell-functions)
   with `writer.default_source=personal`.
4. Marks the two include files of the helper scripts as private and commits
   them (`mark_personal_includes.sh`; this is why the helpers accept the
   repository).
5. Links the result (stage 4).

Then add packages under `common/`, `parts/` and `rules/` of your personal
repository, as in this one, and run `onboard.sh apply`. To see which
repository provides a file and which copies it hides, run:

```bash
bash "$HOME/envmaker/envmaker.sh" explain .zshrc
```

<details>
<summary>Prefer to do it by hand?</summary>

Create the repository with `bash "$HOME/envmaker/envmaker.sh" init
"$HOME/dotfiles-personal"`. Register both repositories, lowest priority
first, in `${XDG_CONFIG_HOME:-$HOME/.config}/envmaker/config` (keep a copy of
an existing file):

```text
source.generic="$HOME/dotfiles"
source.personal="$HOME/dotfiles-personal"
writer.default_source=personal
```

Remove an old `dotfiles_dir` line; envmaker refuses a file that has both.
The file is data, not shell code: only a leading `~`, `$HOME` or `${HOME}`
is expanded. Every registered directory must exist. Then run
`"$HOME/dotfiles/onboard/mark_personal_includes.sh"` to make the include
files private, and `onboard.sh apply`.

For a single run, repeated `--source ID=PATH` options replace the whole
configured list, in order. `--source` cannot be combined with
`--dotfiles-dir`, which selects envmaker's single-repository mode.

</details>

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

### Save PATH entries and shell functions

Two commands save a change in your personal repository for you:

```bash
add_to_path.sh --no-git "$HOME/tools/bin"
add_function_for_cmd.sh --no-git show_root 'git rev-parse --show-toplevel'
```

| Command                   | What it saves         | Where                                                |
| ------------------------- | --------------------- | ---------------------------------------------------- |
| `add_to_path.sh`          | A directory on `PATH` | `zz-personal-paths.sh` in your personal repository   |
| `add_function_for_cmd.sh` | A shell function      | `zz-personal-aliases.sh` in your personal repository |

Open a new zsh, or run `soz`, to load the change. `--no-git` only saves the
file. Without it, the command also commits and pushes, which needs a remote
on your personal repository. `--dry-run` shows the change first.

The commands refuse to write into a file that may be published, and this
repository counts as published. Stage 5 prepares your personal repository so
that they accept it. To change this repository on purpose, name it and add
`--public`:

```bash
add_to_path.sh --source generic --public --no-git "$HOME/tools/bin"
```

The [helper scripts reference](docs/helper_scripts.md) lists every option,
explains how a file counts as published, and says what to do when
`mark_personal_includes.sh` stops.

For a new application include, run
`dotfiles_add_application_config <layer-root> <application-name> [config-name]`
in an interactive zsh. It creates
`parts/application/APP/CONFIG/.shellinclude/CONFIG_APP.sh`, or `APP.sh` when
`CONFIG` equals `APP` (`CONFIG` defaults to `default`). It never overwrites a
file and does not touch Git. The repository needs a `parts/application`
directory; without it the function only reports "Invalid destination or
configuration name".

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
[state and recovery reference](https://github.com/sasuw/envmaker/blob/05111cbab1cb96300b3b8b1d24f272f3502f87ba/docs/overlay_state.md)
and [migration guide](https://github.com/sasuw/envmaker/blob/05111cbab1cb96300b3b8b1d24f272f3502f87ba/docs/migrate_overlay.md)
have the details.

## Checks and license

Before you send a change, run:

```bash
bash tests/add_to_path_test.sh
python3 -I tests/explicit_destinations_test.py
python3 -I tests/onboard_test.py
python3 -I tests/startup_discovery_test.py
python3 -I scripts/scan_public.py --root .
```

The tests cover the PATH helper, the helpers' destination options, the
onboarding scripts, and `DOTFILE_DIR` and version-pin handling. The scan needs Gitleaks 8.16.0 and is
the only check CI runs; see the [scan policy](docs/public_scan.md). Check changed shell files with `bash -n`
and `shellcheck`, or `zsh -n` for zsh files. There is nothing to compile.
Before each release, the maintainers also run a private check for names and
terms that must not be published.

The original content is MIT licensed; see [LICENSE](LICENSE). The owner has
confirmed the right to redistribute it. External programs and plugins keep
their own licenses; that confirmation does not cover dependencies you install
separately.
