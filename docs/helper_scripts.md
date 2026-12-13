# Helper scripts reference

`add_to_path.sh` and `add_function_for_cmd.sh` save a `PATH` entry or a shell
function in a repository. `mark_personal_includes.sh` prepares a personal
repository for them. For the short version, see
[Save PATH entries and shell functions](../README.md#save-path-entries-and-shell-functions).

## Choose where a helper writes

| Option             | Meaning                                                                        |
| ------------------ | ------------------------------------------------------------------------------ |
| `--source ID`      | The root of `source.ID` in envmaker's config                                   |
| `--layer-root DIR` | A repository you name; use it without a registered stack                       |
| `--file FILE`      | An existing include file; inside the root when combined with the options above |
| `--public`         | Allow an explicit shared, published or unknown destination                     |
| `--no-git`         | Save the file only; do not stage, commit or push                               |
| `-n`, `--dry-run`  | Show the change and the Git actions; change nothing                            |

- `--source` and `--layer-root` cannot be combined.
- `--source personal` writes into the root of `source.personal`.
  `add_to_path.sh` uses `common/shellutil/.shellinclude/zz-personal-paths.sh`
  there if it exists, otherwise `path_additions.sh` in the same directory.
  `add_function_for_cmd.sh` uses
  `common/alias/.shellinclude/zz-personal-aliases.sh`, otherwise `aliases.sh`.
  If neither exists, the helper refuses. Create and commit that file first,
  or pass `--file` with a file inside that repository.
- Without `--source`, `--layer-root` or `--file`, the helpers use the source
  named by `writer.default_source`, exactly as `--source ID` would. Without
  that line, or with an empty value, they refuse and ask for a destination.
  An unregistered ID, a line that appears twice, and the line in a registry
  without `source.*` entries are errors. The helpers never fall back to
  another repository. Use `writer.default_source=private` on a four-layer
  stack. envmaker ignores the line.
- A shared, published or unknown file needs an explicit destination and `--public`.
  The default never writes there, even with `--public`.
- If you already keep `PATH` entries in a personal `path_additions.sh`,
  `add_to_path.sh` writes to the new `zz-personal-paths.sh` from now on. Keep
  that file and move the entries from `path_additions.sh` into it before the
  first write.

## How a file counts as published

The helpers look at the final file, after following symlinks:

1. A `.dotfiles-public-export` file in the file's directory or in any
   directory above it marks it as published. This repository has one at its
   root.
2. Otherwise only `docs/plans/public_release_inventory.json` at the root of
   the file's Git checkout counts. Its `files` row for the file's path
   decides. A `generic` row marks a published file. When the row has a
   `stack` object, only `stack.layer=private` marks a private file. With the
   public two-source setup, `personal` and `excluded` rows mark private
   files. A tracked `docs/plans/layer_split_provenance.json` at the
   checkout root marks its non-published files as shared. A file without
   a row or that marker is unknown, as is a file outside any Git checkout.
3. A file listed as private that has more than one hard link is unknown: its
   other names might be published.

Just before appending, and before a preview, the helpers check again: the
same file, reached through the same directories, with the same result.
Otherwise they stop without writing.

## Git behavior

Without `--no-git`, a helper stages, commits and pushes the changed file.
Before that it checks that the file is tracked and unchanged, that the branch
is not detached and that a push remote exists. A `--dry-run` without
`--no-git` runs these checks too. A refusal leaves the file, the Git index
and the branch unchanged in every mode.

## Function names

`add_function_for_cmd.sh` refuses:

- a function name that its own repository or any registered repository
  already defines in its shell startup files or includes;
- a name that is already a zsh command or builtin, unless you pass `--force`;
- to run while the registry is invalid, whichever destination option you use;
- to run when it cannot read a scanned repository, a directory below its
  `common/` or `parts/`, or a shell file there, or cannot resolve a symlink
  among them, because the duplicate check would be incomplete.

## `mark_personal_includes.sh`

```bash
"$HOME/dotfiles/onboard/mark_personal_includes.sh" [--dir DIR] [--check]
```

It makes the two include files private so that the helpers accept them:
it creates `common/shellutil/.shellinclude/zz-personal-paths.sh` and
`common/alias/.shellinclude/zz-personal-aliases.sh` if missing, lists both
as `personal` in `docs/plans/public_release_inventory.json`, and commits
exactly these three files. Other staged or unstaged changes stay as they are.
An existing inventory keeps its rows; only the missing ones are added.

`--check` only reads: it writes, stages and commits nothing. The script
always checks first and stops at the first problem. The check describes the
repository at the moment it runs, so keep other editors and Git commands away
from the repository while it runs. A stop looks like `Stop: …` and changes
nothing:

| Stop message                                               | What to do                                                                                                                      |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `no DIR`, `not a Git checkout`, `the checkout starts at …` | Point `--dir` at the top level of your personal repository                                                                      |
| `this is the published checkout`                           | You pointed it at this repository; use your personal one                                                                        |
| `finish or abort the merge, rebase or cherry-pick`         | Finish or abort that operation                                                                                                  |
| `… is a symlink`, `… is not a regular file`                | Replace the symlink or odd file with a regular one                                                                              |
| `… is ignored by Git`                                      | Remove the ignore rule, or negate it with `!path`                                                                               |
| `… is marked assume-unchanged or skip-worktree`            | Run `git update-index --no-assume-unchanged -- FILE` and `git update-index --no-skip-worktree -- FILE`; check `core.ignoreStat` |
| `… is deleted in Git`                                      | Restore the file or commit the deletion                                                                                         |
| `… is empty or invalid; repair it …`                       | Fix the JSON by hand, or `git restore -- docs/plans/public_release_inventory.json`                                              |
| `… has conflicting rows for …`                             | Keep one row with layer `personal` per include                                                                                  |
| `leftover draft …`                                         | Delete the named `.new` draft, then run the script again                                                                        |

If files already show changes (your own edits, or an earlier attempt such as
a commit that a hook refused), the script lists them and asks before it
commits them. `--yes` answers for you.
