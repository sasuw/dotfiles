# Captured envmaker and Stow output for the onboarding tests

Real output of the programs the onboarding scripts (`onboard/*.sh`) call, kept
so `tests/onboard_test.py` replays what they print instead of what a test
author expects them to print.

| Item        | Value                                                                                 |
| ----------- | ------------------------------------------------------------------------------------- |
| Program     | envmaker, public `sasuw/envmaker` revision `90004deb4b9c328163bdcb2f0f6ceb25b4111d13` |
| Stow        | 2.4.1 at `/opt/stow-2.4.1/bin/stow`, the version envmaker runs                        |
| Perl        | v5.40.1 for the probe; envmaker used the interpreter named in `plan.*.json`           |
| Captured    | 2026-12-09 on Linux                                                                   |
| Method      | `capture_onboard_fixtures.sh --envmaker DIR --out DIR` (this folder's parent)         |
| Environment | `env -i`, disposable HOME and XDG roots, `PATH=/usr/bin:/bin`, `LC_ALL=C`             |

The capture runs the real programs in a disposable HOME. Nothing outside the
disposable root is read or written. Re-run the script to refresh the files for a
new envmaker revision, put them into a new folder named after its short
revision, and point `FIXTURES` in the test at it.

## Scrubbing

Only four strings are rewritten, everywhere they occur, and everything else
stays as the program printed it:

- The disposable root becomes `@ROOT@`. The test replaces it with its own
  fixture root when it replays a file.
- The capturing machine's Perl interpreter becomes `@PERL@`.
- The capturing machine's Stow module path becomes `@STOW_MODULE@`.
- The capturing machine's envmaker checkout becomes `@ENVMAKER@`.

The scrubbing keeps spacing, key order and structure, so the parsers see what
they saw on the capturing machine. Generation and operation IDs are as printed.

## States

Each state has `NAME.json` (standard output, or `.txt` or `.stdout`),
`NAME.stderr` when the program printed to standard error, and `NAME.rc` with
the exit status. `capture.tsv` lists the command and status of each.

| State                                                                                                 | What it is                                                                                                                                                                                                                                                                                                                             |
| ----------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ls.initial`                                                                                          | `ls` before any apply: generation `null`, no targets, exit 0                                                                                                                                                                                                                                                                           |
| `plan.first`, `dry_run.first`                                                                         | One source `generic`, one file (`.zshrc`)                                                                                                                                                                                                                                                                                              |
| `apply.first`, `ls.first`                                                                             | First apply and the record it leaves                                                                                                                                                                                                                                                                                                   |
| `apply.noop`                                                                                          | A second apply of the same plan: `noop` is 1                                                                                                                                                                                                                                                                                           |
| `plan.added`, `apply.added`, `ls.added`                                                               | A second file (`.bashrc`) in package `common/base`                                                                                                                                                                                                                                                                                     |
| `plan.moved`, `apply.moved`, `ls.moved`                                                               | That file moved to package `common/replacement` of the same source                                                                                                                                                                                                                                                                     |
| `plan.unowned`, `ls.unowned`, `dry_run.unowned`, `apply.unowned`, `apply.restored`                    | After the moved state, a regular file replaces the link of `.bashrc` and its source is removed. `ls` keeps both records, with `owned` false for `.bashrc`; the dry run and the apply exit 2 with the conflict. `apply.restored` repairs it                                                                                             |
| `ls.pending`, `plan.pending`, `dry_run.pending`, `apply.pending`, `recover.pending`, `driver.pending` | An apply stopped before Stow ran, by envmaker's test driver with failpoint `before-stow` (`tests/overlay_state_driver.pl`, in an `envmaker-state.X/N/home` test HOME). `ls` reports `pending` true, no generation and no targets; the dry run exits 2 with "recovery required before preview" and the apply with "run recover inspect" |
| `listdirs.missing`                                                                                    | A registry whose source directory does not exist: exit 1 with "Source directory not found"                                                                                                                                                                                                                                             |
| `reject.dry_run`, `reject.apply`                                                                      | A regular file `~/.zshrc` where a link belongs: both runs exit 2 and change nothing                                                                                                                                                                                                                                                    |
| `init`                                                                                                | `envmaker init` of a second repository                                                                                                                                                                                                                                                                                                 |
| `listdirs.ok`                                                                                         | Registry with sources `generic` and `personal`                                                                                                                                                                                                                                                                                         |
| `plan.stack`, `apply.stack`, `ls.stack`                                                               | The same two sources, personal includes marked private by `mark_personal_includes.sh`                                                                                                                                                                                                                                                  |
| `listdirs.duplicate`                                                                                  | A registry that names source `generic` twice: exit 1 with "Duplicate source ID"                                                                                                                                                                                                                                                        |
| `probe.ok`                                                                                            | `stow_probe.pl` with the right version: JSON with executable, interpreter, module and version                                                                                                                                                                                                                                          |
| `probe.mismatch`                                                                                      | `stow_probe.pl` with version 9.9.9: exit 255, "Stow module version mismatch"                                                                                                                                                                                                                                                           |

The plan and `ls` entries for one target carry the same `owner` object, including
`source_entry`, the file inside the source. A file that moves inside one source
changes `owner.package_relative` and `owner.source_entry` and nothing else, which
is what `plan.moved` against `ls.added` shows.

## Not captured

- Other envmaker revisions and other Stow versions.
- macOS and FreeBSD.
- The interactive confirmation of `execstow stow` and `delete`, which the
  onboarding scripts never call.
- A real `sudo make install` of Stow.
