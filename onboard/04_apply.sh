#!/usr/bin/env bash
# Stage 4 of the onboarding: link the dotfiles into $HOME with envmaker.
set -euo pipefail

ONBOARD_NAME=${0##*/}
# shellcheck source=lib/onboard_lib.sh
source "$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/lib/onboard_lib.sh"

usage() {
  cat <<EOF
Usage: $ONBOARD_NAME [-y|--yes] [-n|--dry-run] [--status] [-h|--help]

Stage 4 of 5. Shows the preview from stage 3, asks once, then runs
"envmaker.sh execstow restow". Run it again after you add files to a
repository; an unchanged stack is a no-op.

envmaker refuses to replace files or links it does not own. Move such a
file out of the way and run this stage again. If your home has links from
an older Stow setup, migrate them instead (README, "Move from existing Stow
links"). Never run plain stow to get around a refusal.

Options:
  -y, --yes      Apply without asking
  -n, --dry-run  Preview only
      --status   One line; exit 0 when every planned link is applied and current
  -h, --help     Show this help
EOF
}

onboard_parse "$@"

if [ "$ONBOARD_STATUS" = 1 ]; then
  [ -f "$ENVMAKER_DIR/envmaker.sh" ] || { say 'envmaker is not cloned'; exit 1; }
  stack_load 2>/dev/null || { say 'envmaker cannot plan the links yet'; exit 1; }
  if [ "$PLAN_PENDING" = true ]; then
    say 'an earlier apply was interrupted'
    exit 1
  fi
  if [ "$PLAN_CHANGES" -gt 0 ]; then
    say "$PLAN_CHANGES link changes are not applied yet (03_preview.sh shows them)"
    exit 1
  fi
  if [ "$PLAN_RECORDED" -gt 0 ]; then
    say "$PLAN_RECORDED links applied and current"
    exit 0
  fi
  say 'no links applied yet'
  exit 1
fi

heading 'Stage 4: apply'
preview_stack
[ "$ONBOARD_DRY" = 0 ] || { say ''; say 'Dry run: nothing applied.'; exit 0; }
dir=$(onboard_log_dir)
if [ "$PLAN_CHANGES" = 0 ]; then
  say ''
  say 'Stage 4 done. Nothing to apply.'
  exit 0
fi
say ''
confirm 'Apply these changes to your home directory?' || die 'nothing applied.'
envmaker execstow restow >"$dir/apply.json" 2>"$dir/apply.err" || {
  show_tail "$dir/apply.err"
  die "envmaker refused to apply (log: $dir/apply.err). Nothing it does not own was changed."
}
noop=$(jq -r '.noop // empty' "$dir/apply.json") || die "cannot read $dir/apply.json"
if [ "$noop" = 1 ]; then
  ok 'envmaker found nothing to change'
else
  ok 'links applied'
fi
# The proof: what envmaker recorded now equals the plan.
stack_load || die 'envmaker cannot plan the links after the apply.'
if [ "$PLAN_CHANGES" != 0 ] || [ "$PLAN_PENDING" = true ]; then
  die "after the apply, $PLAN_CHANGES link changes still differ from the plan. Run 03_preview.sh --list and compare."
fi
ok "envmaker records $PLAN_RECORDED links, all current"
warn_dotfile_dir
say ''
say 'Stage 4 done. Open a new shell to use them:  exec zsh   (Bash: exec bash)'
