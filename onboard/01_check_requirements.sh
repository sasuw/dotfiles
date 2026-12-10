#!/usr/bin/env bash
# Stage 1 of the onboarding: check the tools and get envmaker.
set -euo pipefail

ONBOARD_NAME=${0##*/}
# shellcheck source=lib/onboard_lib.sh
source "$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/lib/onboard_lib.sh"

usage() {
  cat <<EOF
Usage: $ONBOARD_NAME [-y|--yes] [-n|--dry-run] [--status] [-h|--help]

Stage 1 of 5. Checks that the needed tools exist and that envmaker is
checked out at \$ENVMAKER_DIR (default ~/envmaker). If envmaker is missing,
it offers to clone $ENVMAKER_URL there and check out $ENVMAKER_REV.
It installs no packages: it prints one command for you instead.

Options:
  -y, --yes      Clone envmaker without asking
  -n, --dry-run  Check only; clone nothing
      --status   One line; exit 0 when everything is in place
  -h, --help     Show this help
EOF
}

onboard_parse "$@"

# Commands the stages need, then the ones only building Stow needs.
CORE='git zsh perl hostname find readlink xargs realpath sort jq'
BUILD='make tar curl'
MISSING=''

have() { command -v "$1" >/dev/null 2>&1; }

check_tool() { # check_tool NAME [QUIET]
  local name=$1 quiet=${2:-0} version=''
  if ! have "$name"; then
    MISSING="$MISSING $name"
    [ "$quiet" = 1 ] || todo "$name"
    return 0
  fi
  if [ "$name" = perl ] && ! perl -e 'exit($] >= 5.016 ? 0 : 1)'; then
    MISSING="$MISSING perl"
    [ "$quiet" = 1 ] || todo 'perl 5.16 or newer'
    return 0
  fi
  case $name in
    git | zsh | jq | perl | make) version=$("$name" --version 2>/dev/null | sed -n '1p') || version= ;;
  esac
  [ "$quiet" = 1 ] || ok "$name${version:+  ($version)}"
}

package_for() { # tool name -> package name
  case $1 in
    find | xargs) echo findutils ;;
    readlink | realpath | sort) echo coreutils ;;
    hostname) if have pacman; then echo inetutils; else echo hostname; fi ;;
    *) echo "$1" ;;
  esac
}

install_hint() {
  local tool packages='' package install
  for tool in $MISSING; do
    package=$(package_for "$tool")
    case " $packages " in *" $package "*) ;; *) packages="$packages $package" ;; esac
  done
  if have apt-get; then install='sudo apt install'
  elif have dnf; then install='sudo dnf install'
  elif have pacman; then install='sudo pacman -S'
  elif have zypper; then install='sudo zypper install'
  elif have brew; then install='brew install'
  elif have pkg; then install='sudo pkg install'
  else install=''
  fi
  if [ -n "$install" ]; then
    say ''
    say "Install them with:  $install$packages"
  else
    say ''
    say "Install with your package manager:$packages"
  fi
}

stow_installed() { [ -x "$STOW_ROOT/bin/stow" ]; }

legacy_registry() { registry_read; [ "$REG_LEGACY" = 1 ]; }

if [ "$ONBOARD_STATUS" = 1 ]; then
  for tool in $CORE; do check_tool "$tool" 1; done
  [ -z "$MISSING" ] || { say "missing:$MISSING"; exit 1; }
  require_envmaker 2>&1
  legacy_registry && { say 'envmaker config uses the old dotfiles_dir mode'; exit 1; }
  say 'tools and envmaker are in place'
  exit 0
fi

heading 'Stage 1: requirements'
for tool in $CORE; do check_tool "$tool"; done
if ! stow_installed; then
  say '  (for building Stow in stage 2:)'
  for tool in $BUILD; do check_tool "$tool"; done
fi
if [ -n "$MISSING" ]; then
  install_hint
  die 'install the missing tools, then run this stage again.'
fi

if [ -e "$ENVMAKER_DIR" ] || [ -L "$ENVMAKER_DIR" ]; then
  require_envmaker
  ok "envmaker  ($ENVMAKER_DIR)"
else
  todo "envmaker  (not found at $ENVMAKER_DIR)"
  if confirm "Clone $ENVMAKER_URL to $ENVMAKER_DIR?"; then
    if [ "$ONBOARD_DRY" = 1 ]; then
      printf '  would run: git clone --quiet --no-checkout -- %q %q\n' "$ENVMAKER_URL" "$ENVMAKER_DIR"
      printf '  would run: git -C %q checkout --quiet --detach %s\n' "$ENVMAKER_DIR" "$ENVMAKER_REV"
    else
      git clone --quiet --no-checkout -- "$ENVMAKER_URL" "$ENVMAKER_DIR" || die 'git clone failed.'
      git -C "$ENVMAKER_DIR" checkout --quiet --detach "$ENVMAKER_REV" ||
        die "cannot check out envmaker revision $ENVMAKER_REV at $ENVMAKER_DIR."
      require_envmaker
      ok "envmaker cloned to $ENVMAKER_DIR"
    fi
  else
    die "envmaker is needed. Clone it to $ENVMAKER_DIR or set ENVMAKER_DIR."
  fi
fi

if legacy_registry; then
  todo "$(registry_file) still has a dotfiles_dir or bare-path line (the old single-repository mode)"
  say '  envmaker refuses a config that has both dotfiles_dir and source lines.'
  say '  Your home may already have Stow links: see "Move from existing Stow links" in the README.'
  exit 1
fi
say ''
say 'Stage 1 done.'
