#!/usr/bin/env bash
# Run the onboarding stages in order, skipping the ones that are done.
set -euo pipefail

ONBOARD_NAME=${0##*/}
# shellcheck source=lib/onboard_lib.sh
source "$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/lib/onboard_lib.sh"

usage() {
  cat <<EOF
Usage: $ONBOARD_NAME [-y|--yes] [-n|--dry-run] [STAGE...]
       $ONBOARD_NAME status

Sets up the dotfiles in your home directory in stages. Without a stage it
runs 1, 2 and 4, skips what is already done, and then offers stage 5.
It stops at the first problem; fix it and run it again.

Stages (each is also a script in this directory):
  1  check      01_check_requirements.sh  tools; clone envmaker
  2  stow       02_install_stow.sh        GNU Stow $STOW_VERSION (one sudo step)
  3  preview    03_preview.sh             what would be linked; changes nothing
  4  apply      04_apply.sh               link it (asks once)
  5  personal   05_add_personal.sh        optional private repository

The stage scripts take the same options: -y, -n, --status, -h.
"status" shows which stages are done.

Options:
  -y, --yes      Take the default answer to every question (stage 5 stays off
                 unless you name it)
  -n, --dry-run  Show what would happen
                 Without envmaker, preview stage 1 and defer later stages
      --list     With preview: print every link
  -h, --help     Show this help
EOF
}

script_for() {
  case $1 in
    1 | check) echo 01_check_requirements.sh ;;
    2 | stow) echo 02_install_stow.sh ;;
    3 | preview) echo 03_preview.sh ;;
    4 | apply) echo 04_apply.sh ;;
    5 | personal) echo 05_add_personal.sh ;;
    *) return 1 ;;
  esac
}

flags=()
stages=()
want_status=0
while [ $# -gt 0 ]; do
  case $1 in
    -h | --help) usage; exit 0 ;;
    -y | --yes | -n | --dry-run | --list) flags+=("$1") ;;
    status) want_status=1 ;;
    -*) printf '%s: unknown option: %s\n' "$ONBOARD_NAME" "$1" >&2; usage >&2; exit 2 ;;
    *)
      script_for "$1" >/dev/null ||
        { printf '%s: unknown stage: %s\n' "$ONBOARD_NAME" "$1" >&2; usage >&2; exit 2; }
      stages+=("$1")
      ;;
  esac
  shift
done

if [ "$want_status" = 1 ]; then
  for stage in 1 2 4 5; do
    script=$(script_for "$stage")
    if line=$("$ONBOARD_DIR/$script" --status 2>/dev/null); then state='done'; else state=todo; fi
    printf '  %s  %-5s %s\n' "$stage" "$state" "$line"
  done
  exit 0
fi

has_flag() { # has_flag NAME...
  local f want
  for f in ${flags[@]+"${flags[@]}"}; do
    for want in "$@"; do [ "$f" = "$want" ] && return 0; done
  done
  return 1
}

# --list belongs to the preview only; the other stages do not take it.
flags_for() { # flags_for SCRIPT
  local f
  for f in ${flags[@]+"${flags[@]}"}; do
    [ "$f" != --list ] || [ "$1" = 03_preview.sh ] || continue
    printf '%s\n' "$f"
  done
}

run_stage() { # run_stage STAGE
  local script f stage_flags=()
  script=$(script_for "$1")
  while IFS= read -r f; do stage_flags+=("$f"); done < <(flags_for "$script")
  "$ONBOARD_DIR/$script" ${stage_flags[@]+"${stage_flags[@]}"} || {
    say ''
    say "Stopped in stage $1 ($script). Fix the problem and run $ONBOARD_NAME again;"
    say 'finished stages are skipped.'
    exit 1
  }
}

if [ ${#stages[@]} -gt 0 ]; then
  for stage in "${stages[@]}"; do run_stage "$stage"; done
  exit 0
fi

for stage in 1 2 4; do
  script=$(script_for "$stage")
  if line=$("$ONBOARD_DIR/$script" --status 2>/dev/null); then
    printf '\nStage %s: done (%s)\n' "$stage" "$line"
  else
    run_stage "$stage"
  fi
  if [ "$stage" = 1 ] && has_flag -n --dry-run &&
    [ ! -e "$ENVMAKER_DIR" ] && [ ! -L "$ENVMAKER_DIR" ]; then
    say ''
    say 'Later stages are deferred until envmaker is available.'
    say "Run $ONBOARD_NAME check to get envmaker, then $ONBOARD_NAME --dry-run to preview them."
    say 'Dry run: nothing was changed.'
    exit 0
  fi
done

if "$ONBOARD_DIR/05_add_personal.sh" --status >/dev/null 2>&1; then
  printf '\nStage 5: done (personal repository set up)\n'
elif ! has_flag -y --yes -n --dry-run; then
  say ''
  ONBOARD_PERSONAL_DEFAULT=n run_stage 5
fi
say ''
if has_flag -n --dry-run; then
  say 'Dry run: nothing was changed.'
else
  say 'All set. Open a new shell:  exec zsh   (Bash: exec bash)'
fi
