# Captured envmaker and Stow output for the onboarding tests

Real output of the programs the onboarding scripts (`onboard/*.sh`) call, kept
so `tests/onboard_test.py` replays what they print instead of what a test
author expects them to print.

| Item        | Value                                                                                 |
| ----------- | ------------------------------------------------------------------------------------- |
| Program     | envmaker, public `sasuw/envmaker` revision `dcc5fccc9ef0fea21e4d63f5acb1ad157869f36c` |
| Stow        | 2.4.1 at `/opt/stow-2.4.1/bin/stow`, the version envmaker runs                        |
| Perl        | v5.40.1 for the probe; envmaker used the interpreter named in `plan.*.json`           |
| Captured    | 2026-12-10 on Linux (workstation hostname redacted)                                   |
| Method      | `capture_onboard_fixtures.sh --envmaker DIR --out DIR` (this folder's parent)         |
| Environment | `env -i`, disposable HOME, XDG roots and TMPDIR, `PATH=/usr/bin:/bin`, `LC_ALL=C`     |

The capture runs the real programs in a disposable HOME. The checkout, installed Stow and system tools are read-only inputs. The
programs write only inside the disposable root. Re-run the script to refresh the files for a
new envmaker revision, then replace the contents of `current/`. Update the
release inventory if the set of files changes.

## Scrubbing

The capture rewrites these paths wherever they occur:

- The disposable root becomes `@ROOT@`. The test replaces it with its own
  fixture root when it replays a file.
- The capturing machine's Perl interpreter becomes `@PERL@`.
- The capturing machine's Stow module path becomes `@STOW_MODULE@`.
- The capturing machine's envmaker checkout becomes `@ENVMAKER@`.

In `recover.pending.txt`, the boot ID in `parents_before_filesystem.boot_id`
becomes `@BOOT_ID@`. Every nonempty UUID in
`parents_before_filesystem.devices` becomes `@FS_UUID@`. Empty or absent
filesystem context is preserved. The capture publishes files only after
checking the recovery journal and scanning every file for UUID-shaped tokens.

The scrubbing preserves spacing, key order, JSON types and relationships
between IDs. Generation and operation IDs use numbered hexadecimal
placeholders, including copies in link text and journal paths. PIDs,
device/inode pairs, manifest digests and journal times use fixed synthetic
values. Git uses a fixed commit date for the personal fixture repository.
The capture date is UTC with a fixed time of midnight. Recaptures that
match the committed payload and program versions retain its provenance and
date.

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
