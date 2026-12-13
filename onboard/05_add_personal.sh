#!/usr/bin/env bash
# Stage 5 of the onboarding (optional): add your private personal repository.
set -euo pipefail

ONBOARD_NAME=${0##*/}
# shellcheck source=lib/onboard_lib.sh
source "$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/lib/onboard_lib.sh"

usage() {
  cat <<USAGE
Usage: $ONBOARD_NAME [--dir DIR] [-y|--yes] [-n|--dry-run] [--status] [-h|--help]

Stage 5 of 5, optional. Adds a second, private repository (default
$PERSONAL_DIR) on top of this one. A file that exists in both is taken from
your personal copy, so you can change anything without losing updates to
the rest. This onboarding registers the public generic and personal
source IDs. The script:

  1. creates the Git repository with envmaker (local only; no remote)
  2. registers it after this repository in envmaker's config,
     $(registry_file)
  3. sets writer.default_source=personal, so add_to_path.sh and
     add_function_for_cmd.sh write to it
  4. marks its two include files private and commits them
     (mark_personal_includes.sh)
  5. links the result (stage 4)

Options:
      --dir DIR  The personal repository
  -y, --yes      Do all of it without asking
  -n, --dry-run  Show the plan; change nothing
      --status   One line; exit 0 when the personal repository is set up
  -h, --help     Show this help
USAGE
}

args=()
dir_given=0
while [ $# -gt 0 ]; do
  case $1 in
    --dir) [ $# -ge 2 ] || { usage >&2; exit 2; }; PERSONAL_DIR=$2; dir_given=1; shift ;;
    --dir=*) PERSONAL_DIR=${1#--dir=}; dir_given=1 ;;
    *) args+=("$1") ;;
  esac
  shift
done
onboard_parse ${args[@]+"${args[@]}"}

# Format a path for a new registry entry. Already registered paths go through
# envmaker's validation of the registry copy.
registry_path() {
  local problem=''
  case $1 in
    *[[:cntrl:]]*) problem='a control character (such as a line break)' ;;
    *\"*) problem='a double quote' ;;
  esac
  if [ -n "$problem" ]; then
    die "the path $(printf '%q' "$1") contains $problem. Choose a different path for the new registry entry. Nothing was created or changed."
  fi

  # shellcheck disable=SC2016 # the config file holds a literal $HOME
  case $1 in
    "$HOME") printf '"$HOME"' ;;
    "$HOME"/*) printf '"$HOME/%s"' "${1#"$HOME"/}" ;;
    *) printf '"%s"' "$1" ;;
  esac
}

# Which repository is "personal"? The registry decides: writer.default_source
# resolves through it. Without --dir a registered personal repository is the
# one to use; a different --dir is refused, before anything changes.
PERSONAL_REGISTERED=0
PERSONAL_CONFLICT=''
registry_read
if registry_root personal; then
  PERSONAL_REGISTERED=1
  canon_dir "$PERSONAL_DIR"
  wanted=$REG_VALUE
  if [ "$dir_given" = 0 ]; then
    PERSONAL_DIR=$REG_ROOT
  elif [ "$wanted" != "$REG_ROOT" ]; then
    PERSONAL_CONFLICT="the registry already points source.personal at $(tilde "$REG_ROOT"), not at $(tilde "$wanted")"
  fi
fi

if [ "$ONBOARD_STATUS" = 1 ]; then
  if [ "$PERSONAL_REGISTERED" = 0 ]; then
    say 'no personal repository yet'
    exit 1
  fi
  if [ -n "$PERSONAL_CONFLICT" ]; then
    say "$PERSONAL_CONFLICT"
    exit 1
  fi
  if "$ONBOARD_DIR/mark_personal_includes.sh" --dir "$PERSONAL_DIR" --status >/dev/null 2>&1; then
    say "personal repository registered at $(tilde "$PERSONAL_DIR")"
    exit 0
  fi
  say "personal repository at $(tilde "$PERSONAL_DIR") is registered but its includes are not marked private"
  exit 1
fi

heading 'Stage 5: personal repository'
require_envmaker
[ "$REG_LEGACY" = 0 ] ||
  die "$(registry_file) has a dotfiles_dir, dotfile_dir or bare-path line (old mode). Remove it first; see the README."
[ -z "$PERSONAL_CONFLICT" ] ||
  die "$PERSONAL_CONFLICT. Nothing was changed. Use that directory, or edit the source.personal line yourself."
generic_registry_path=''
personal_registry_path=''
if [ ${#REG_IDS[@]} -eq 0 ]; then
  generic_registry_path=$(registry_path "$ONBOARD_ROOT") || exit 1
fi
if [ "$PERSONAL_REGISTERED" = 0 ]; then
  personal_registry_path=$(registry_path "$PERSONAL_DIR") || exit 1
fi
say "  repository  $(tilde "$PERSONAL_DIR")"
say "  config      $(tilde "$(registry_file)")"
if [ "$ONBOARD_DRY" = 1 ]; then
  say ''
  say 'Dry run: nothing created.'
  exit 0
fi
confirm 'Create it, register it and make it your default target?' "${ONBOARD_PERSONAL_DEFAULT:-y}" ||
  { say 'Skipped. Run this stage later when you want it.'; exit 0; }
ONBOARD_YES=1
child_flags=(--yes)

# Preflight: nothing is created or written until envmaker accepts the
# resulting registry. The proposed registry is the existing file plus the
# lines below, on a copy; a personal repository that does not exist yet is
# stood in for by a scaffold made in a temporary directory.
if [ -e "$PERSONAL_DIR" ] && [ ! -d "$PERSONAL_DIR/.git" ]; then
  die "$PERSONAL_DIR exists but is no Git repository. Move it away or pick another --dir."
fi
config=$(registry_file)
real_lines=()
draft_lines=()
if [ -n "$generic_registry_path" ]; then
  real_lines+=("source.generic=$generic_registry_path")
  draft_lines+=("source.generic=$generic_registry_path")
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/onboard-registry.XXXXXX") || die 'cannot create a temporary directory'
trap 'rm -rf -- "$work"' EXIT
if [ -n "$personal_registry_path" ]; then
  real_lines+=("source.personal=$personal_registry_path")
  if [ -d "$PERSONAL_DIR/.git" ]; then
    draft_lines+=("source.personal=$personal_registry_path")
  else
    bash "$ENVMAKER_DIR/envmaker.sh" init "$work/scaffold" >/dev/null ||
      die 'envmaker init failed in a temporary directory'
    draft_lines+=("source.personal=\"$work/scaffold\"")
  fi
fi
default_note=''
if [ "$REG_DEFAULT_COUNT" = 0 ]; then
  real_lines+=('writer.default_source=personal')
  draft_lines+=('writer.default_source=personal')
else
  default_note="writer.default_source is already set (${REG_DEFAULT:-empty}); left as it is"
fi
registry_addition "$work/addition" ${real_lines[@]+"${real_lines[@]}"}
registry_addition "$work/draft_addition" ${draft_lines[@]+"${draft_lines[@]}"}
# Each entry adds one nonempty line. An optional leading line break separates
# the addition from the last existing line.
addition_lines=$(grep -c . "$work/addition" || true)
[ "$addition_lines" = "${#real_lines[@]}" ] ||
  die 'the lines to add to the config are not the lines planned. Nothing was created or changed.'
mkdir -p -- "$work/xdg/envmaker"
if [ -f "$config" ]; then cat -- "$config" "$work/draft_addition" >"$work/xdg/envmaker/config"
else cp -- "$work/draft_addition" "$work/xdg/envmaker/config"; fi
XDG_CONFIG_HOME=$work/xdg bash "$ENVMAKER_DIR/envmaker.sh" listdirs >"$work/listdirs.out" 2>"$work/listdirs.err" || {
  show_tail "$work/listdirs.err" "envmaker's answer"
  die "envmaker rejects the registry. Nothing was created or changed; $config is as it was."
}
ok 'envmaker accepts the registry'

# 1. the repository
if [ -d "$PERSONAL_DIR/.git" ]; then
  ok "repository exists: $(tilde "$PERSONAL_DIR")"
else
  bash "$ENVMAKER_DIR/envmaker.sh" init "$PERSONAL_DIR" >/dev/null ||
    die "envmaker init failed for $PERSONAL_DIR"
  ok "created $(tilde "$PERSONAL_DIR") (local Git repository, no remote)"
fi

# 2. and 3. the config: lines are only appended; existing bytes stay as they are.
if [ ${#real_lines[@]} -gt 0 ]; then
  mkdir -p -- "$(dirname -- "$config")"
  cat -- "$work/addition" >>"$config"
fi
ok "registered in $(tilde "$config") (personal wins over generic)"
[ -z "$default_note" ] || say "  $default_note"
[ "$REG_DEFAULT_COUNT" != 0 ] || ok 'writer.default_source=personal'

# 4. the private includes
"$ONBOARD_DIR/mark_personal_includes.sh" --dir "$PERSONAL_DIR" "${child_flags[@]}"

# 5. link
"$ONBOARD_DIR/04_apply.sh" "${child_flags[@]}"
say ''
# shellcheck disable=SC2016 # a literal example for the user
say 'Stage 5 done. Try:  add_to_path.sh "$HOME/tools/bin"   (in a new zsh)'
