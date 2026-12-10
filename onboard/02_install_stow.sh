#!/usr/bin/env bash
# Stage 2 of the onboarding: build and install GNU Stow 2.4.1.
set -euo pipefail

ONBOARD_NAME=${0##*/}
# shellcheck source=lib/onboard_lib.sh
source "$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/lib/onboard_lib.sh"

# Stow 2.4.1, signed by Adam Spiers (key 942B 9075 ACCA 04E9 037C 73FE D31B
# 5563 DAC1 D4FA); the signature was checked against GNU's keyring on
# 2026-12-09. The script checks the file against this pin.
STOW_URL=${ONBOARD_STOW_URL:-https://ftp.gnu.org/gnu/stow/stow-$STOW_VERSION.tar.gz}
STOW_SHA256=2a671e75fc207303bfe86a9a7223169c7669df0a8108ebdf1a7fe8cd2b88780b

usage() {
  cat <<EOF
Usage: $ONBOARD_NAME [-y|--yes] [-n|--dry-run] [--status] [-h|--help]

Stage 2 of 5. Installs GNU Stow $STOW_VERSION into $STOW_ROOT, the only
place envmaker looks for it. Skips itself when a matching Stow is there.
Download and build run as you. Only the last step, "make install", needs
administrator rights; the script asks first and then calls sudo.

Options:
  -y, --yes      Run "make install" without asking
  -n, --dry-run  Show the plan; download and install nothing
      --status   One line; exit 0 when Stow $STOW_VERSION is installed and matches
  -h, --help     Show this help
EOF
}

onboard_parse "$@"

# The Perl named on the first line of the Stow executable, as envmaker uses it.
stow_interpreter() {
  local first
  first=$(head -n 1 -- "$STOW_ROOT/bin/stow") || return 1
  first=${first#'#!'}
  # shellcheck disable=SC2086 # split the shebang into words on purpose
  set -- $first
  if [ "${1##*/}" = env ]; then printf '%s' "${2:-perl}"; else printf '%s' "$1"; fi
}

# probe_stow: 0 when the executable and its Perl modules both report the version.
probe_stow() {
  local interpreter
  [ -x "$STOW_ROOT/bin/stow" ] || return 1
  [ -f "$ENVMAKER_DIR/bin/stow_probe.pl" ] || return 1
  interpreter=$(stow_interpreter) || return 1
  "$interpreter" "$ENVMAKER_DIR/bin/stow_probe.pl" "$STOW_ROOT/bin/stow" "$STOW_VERSION" \
    >/dev/null 2>&1
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum -- "$1" | cut -d' ' -f1
  else shasum -a 256 -- "$1" | cut -d' ' -f1
  fi
}

# Install needs administrator rights unless the destination is already yours.
needs_sudo() {
  local dir=$STOW_ROOT uid
  uid=$(id -u) || die 'cannot read the user id.'
  [ "$uid" -ne 0 ] || return 1
  while [ ! -e "$dir" ]; do dir=$(dirname -- "$dir"); done
  [ ! -w "$dir" ]
}

install_privileged() {
  if ! needs_sudo; then "$@"
  else
    command -v sudo >/dev/null 2>&1 || die "no sudo. As an administrator run: $*"
    sudo "$@"
  fi
}

if [ "$ONBOARD_STATUS" = 1 ]; then
  require_envmaker 2>&1
  if probe_stow; then say "Stow $STOW_VERSION at $STOW_ROOT"; exit 0; fi
  say "Stow $STOW_VERSION not installed at $STOW_ROOT"
  exit 1
fi

heading "Stage 2: GNU Stow $STOW_VERSION"
require_envmaker
if probe_stow; then
  ok "Stow $STOW_VERSION is installed at $STOW_ROOT and its Perl modules match"
  say ''
  say 'Stage 2 done.'
  exit 0
fi
[ ! -e "$STOW_ROOT" ] || [ -x "$STOW_ROOT/bin/stow" ] ||
  die "$STOW_ROOT exists but holds no Stow. Move it away, then run this stage again."
if [ -x "$STOW_ROOT/bin/stow" ]; then
  die "$STOW_ROOT/bin/stow exists but fails the version/module probe. Remove $STOW_ROOT as an administrator, then run this stage again."
fi

say "  download  $STOW_URL"
say "  build     in a temporary directory, prefix $STOW_ROOT"
if needs_sudo; then
  say '  install   sudo make install   (the only privileged step)'
else
  say "  install   make install   (you can already write $STOW_ROOT)"
fi
if [ "$ONBOARD_DRY" = 1 ]; then
  say ''
  say 'Dry run: nothing downloaded or installed.'
  exit 0
fi
for tool in curl tar make perl; do
  command -v "$tool" >/dev/null 2>&1 || die "missing tool: $tool. Run 01_check_requirements.sh."
done

work=$(mktemp -d "${TMPDIR:-/tmp}/onboard-stow.XXXXXX") || die 'cannot create a temporary directory.'
trap 'rm -rf -- "$work"' EXIT
archive=$work/stow-$STOW_VERSION.tar.gz
curl -fsSL --max-time 120 -o "$archive" -- "$STOW_URL" || die "download failed: $STOW_URL"
actual=$(sha256_of "$archive") || die 'cannot compute the checksum.'
[ "$actual" = "$STOW_SHA256" ] ||
  die "checksum mismatch for the download (got $actual, expected $STOW_SHA256). Nothing was installed."
ok 'download matches the pinned SHA-256'

log=$(onboard_log_dir)/stow_build.log
tar -xzf "$archive" -C "$work" || die 'cannot unpack the archive.'
{
  cd "$work/stow-$STOW_VERSION" &&
    ./configure --prefix="$STOW_ROOT" &&
    make
} >"$log" 2>&1 || { show_tail "$log"; die "build failed (log: $log)."; }
ok "built (log: $log)"

if needs_sudo; then question="Run 'sudo make install' to write $STOW_ROOT?"
else question="Run 'make install' to write $STOW_ROOT?"
fi
if ! confirm "$question"; then
  die 'not installed. Run this stage again when you are ready.'
fi
(cd "$work/stow-$STOW_VERSION" && install_privileged make install) >>"$log" 2>&1 ||
  { show_tail "$log"; die "'make install' failed (log: $log)."; }
probe_stow || die "installed, but the probe at $STOW_ROOT fails. See $ENVMAKER_DIR/docs/prerequisites.md."
ok "Stow $STOW_VERSION installed at $STOW_ROOT and verified"
say ''
say 'Stage 2 done.'
