#!/usr/bin/env bash
# Stage 3 of the onboarding: show what envmaker would link. Changes nothing.
set -euo pipefail

ONBOARD_NAME=${0##*/}
# shellcheck source=lib/onboard_lib.sh
source "$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/lib/onboard_lib.sh"

usage() {
  cat <<EOF
Usage: $ONBOARD_NAME [--list] [-h|--help]

Stage 3 of 5. Asks envmaker which packages apply to this machine and which
links it would create in your home directory, then runs envmaker's dry run.
Nothing is changed. The full plan goes to a log file.

The preview checks package selection and file ownership. It does not run
the full Stow simulation, so apply (stage 4) can still refuse; it then
changes nothing it does not own.

Options:
      --list     Also print every link that would be created
  -h, --help     Show this help
EOF
}

ONBOARD_ALLOW_LIST=1
onboard_parse "$@"
[ "$ONBOARD_STATUS" = 0 ] || { say 'a preview has no done state'; exit 1; }

heading 'Stage 3: preview'
preview_stack
say ''
say 'Stage 3 done. Nothing was changed.'
