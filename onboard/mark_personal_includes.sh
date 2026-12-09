#!/usr/bin/env bash
# Mark the personal include files as private in the personal repository.
set -euo pipefail

ONBOARD_NAME=${0##*/}
# shellcheck source=lib/onboard_lib.sh
source "$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/lib/onboard_lib.sh"

PATHS_INCLUDE=common/shellutil/.shellinclude/zz-personal-paths.sh
ALIASES_INCLUDE=common/alias/.shellinclude/zz-personal-aliases.sh
INVENTORY=docs/plans/public_release_inventory.json
COMMIT_MESSAGE='Mark the personal includes as private'
CHECK_ONLY=0

usage() {
  cat <<EOF
Usage: $ONBOARD_NAME [--dir DIR] [--check] [-y|--yes] [-n|--dry-run] [-h|--help]

Prepares the personal repository (default $PERSONAL_DIR) for the helper
scripts add_to_path.sh and add_function_for_cmd.sh. They refuse to write a
file that may be published. This script makes two include files known as
private:

  $PATHS_INCLUDE
  $ALIASES_INCLUDE

It creates them if missing, lists both as "personal" in
$INVENTORY, and commits exactly those three files.
Other changes in the repository stay as they are. Run it once.

Before it writes anything it checks the repository and stops on anything odd:
a symlink, an ignored or deleted file, an unfinished merge or rebase, or an
inventory it cannot read. A stop names the fix; change nothing else first.

Options:
      --dir DIR  The personal repository
      --check    Only look: write, stage and commit nothing
  -y, --yes      Also commit files that already have uncommitted changes
  -n, --dry-run  Look, then say what would be written
      --status   Like --check; exit 0 only when the setup is complete
  -h, --help     Show this help
EOF
}

# Own option loop: --dir takes an argument, --check is specific to this script.
args=()
while [ $# -gt 0 ]; do
  case $1 in
    --dir) [ $# -ge 2 ] || { usage >&2; exit 2; }; PERSONAL_DIR=$2; shift ;;
    --dir=*) PERSONAL_DIR=${1#--dir=} ;;
    --check) CHECK_ONLY=1 ;;
    *) args+=("$1") ;;
  esac
  shift
done
onboard_parse ${args[@]+"${args[@]}"}

export GIT_OPTIONAL_LOCKS=0
stop() { printf 'Stop: %s\n' "$*" >&2; exit 1; }

PENDING=''         # status lines and layers, for --check
PENDING_STATUS=''  # only the status lines of the three files
TODO=''     # non-empty while something is left to do
MISSING_ROWS=''

# inspect: read-only. Stops at the first problem.
inspect() {
  local op op_path top here file part tag change layers
  cd -- "$PERSONAL_DIR" 2>/dev/null || stop "no $PERSONAL_DIR"
  top=$(git rev-parse --show-toplevel) || stop 'not a Git checkout'
  here=$(pwd -P)
  [ "$top" = "$here" ] || stop "the checkout starts at $top"
  [ ! -e .dotfiles-public-export ] || stop 'this is the published checkout'
  for op in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply; do
    op_path=$(git rev-parse --git-path "$op") || stop 'git rev-parse failed'
    [ ! -e "$op_path" ] || stop "finish or abort the merge, rebase or cherry-pick ($op)"
  done
  for file in $PATHS_INCLUDE $ALIASES_INCLUDE $INVENTORY; do
    part=$file
    while :; do
      [ ! -L "$part" ] || stop "$part is a symlink"
      case $part in */*) part=${part%/*} ;; *) break ;; esac
    done
    [ -f "$file" ] || [ ! -e "$file" ] || stop "$file is not a regular file"
    [ -e "$file" ] || TODO=yes
    tag=$(git ls-files -v -- "$file") || stop 'git ls-files failed'
    case $tag in [[:lower:]]* | S*) stop "$file is marked assume-unchanged or skip-worktree" ;; esac
    # Git warns about the missing directory of a file that does not exist yet;
    # the exit status still reports a real failure.
    change=$(git status --porcelain --no-renames --untracked-files=all -- "$file" 2>/dev/null) ||
      stop 'git status failed'
    case $change in D* | ?D*) stop "$file is deleted in Git; restore it or commit the deletion" ;; esac
    if [ -n "$change" ]; then
      PENDING="$PENDING$change"$'\n'
      PENDING_STATUS="$PENDING_STATUS$change"$'\n'
      TODO=yes
    fi
    if git check-ignore -q -- "$file"; then stop "$file is ignored by Git"
    elif [ "$?" -ne 1 ]; then stop 'git check-ignore failed'; fi
  done
  MISSING_ROWS=''
  if [ -e "$INVENTORY" ]; then
    jq -e '.files | type == "array"' "$INVENTORY" >/dev/null ||
      stop "$INVENTORY is empty or invalid; repair it and commit nothing until then"
    for file in $PATHS_INCLUDE $ALIASES_INCLUDE; do
      layers=$(jq -c --arg s "$file" '[.files[] | objects | select(.source == $s) | .layer]' \
        "$INVENTORY") || stop "cannot read $INVENTORY"
      PENDING="$PENDING$file: $layers"$'\n'
      case $layers in
        '[]') MISSING_ROWS="$MISSING_ROWS $file"; TODO=yes ;;
        '["personal"]') ;;
        *) stop "$INVENTORY has conflicting rows for $file; review them" ;;
      esac
    done
  else
    MISSING_ROWS=" $PATHS_INCLUDE $ALIASES_INCLUDE"
  fi
}

create_includes() {
  local file
  for file in $PATHS_INCLUDE $ALIASES_INCLUDE; do
    if [ ! -e "$file" ]; then
      mkdir -p -- "$(dirname -- "$file")"
      # noclobber: refuse if the file appeared in the meantime
      (set -C; : >"$file") || stop "cannot create $file"
    fi
  done
}

# write_inventory: add the missing rows. The new content goes to a draft
# first, is checked, and only then replaces the inventory.
write_inventory() {
  local draft=$INVENTORY.new rows file before=0 after want
  [ -n "$MISSING_ROWS" ] || return 0
  if [ -e "$draft" ] || [ -L "$draft" ]; then
    stop "leftover draft $draft; delete it, fix the cause and run this script again"
  fi
  rows='[]'
  for file in $MISSING_ROWS; do
    rows=$(jq -c --arg s "$file" '. + [{source: $s, layer: "personal"}]' <<<"$rows") ||
      stop 'jq failed'
  done
  mkdir -p -- "$(dirname -- "$INVENTORY")"
  if [ -e "$INVENTORY" ]; then
    before=$(jq '.files | length' "$INVENTORY") || stop "cannot read $INVENTORY"
    (set -C; jq --indent 2 --argjson add "$rows" '.files += $add' "$INVENTORY" >"$draft") ||
      stop "cannot write $draft; $INVENTORY is unchanged"
  else
    (set -C; jq -n --indent 2 --argjson add "$rows" '{files: $add}' >"$draft") ||
      stop "cannot write $draft; nothing was installed"
  fi
  after=$(jq --argjson n "$before" '.files | length - $n' "$draft") ||
    stop "the draft $draft is not valid JSON; $INVENTORY is unchanged"
  want=$(jq 'length' <<<"$rows") || stop 'jq failed'
  [ "$after" = "$want" ] ||
    stop "the draft $draft is incomplete; $INVENTORY is unchanged"
  if [ -e "$INVENTORY" ]; then
    mv -f -- "$draft" "$INVENTORY"
  else
    ln -- "$draft" "$INVENTORY" || stop "cannot install $INVENTORY"
    rm -- "$draft"
  fi
}

inspect
if [ "$ONBOARD_STATUS" = 1 ] || [ "$CHECK_ONLY" = 1 ]; then
  [ -z "$PENDING" ] || printf '%s' "$PENDING"
  if [ -z "$TODO" ]; then say 'Setup is complete; nothing to change or commit.'; exit 0; fi
  say "Pending setup in $(tilde "$PERSONAL_DIR"). Run this script without --check to finish it."
  [ "$ONBOARD_STATUS" = 0 ] || exit 1
  exit 0
fi

heading 'Personal includes'
if [ -z "$TODO" ]; then
  ok 'both includes are already private and committed'
  exit 0
fi
if [ "$ONBOARD_DRY" = 1 ]; then
  say "Would create the missing include files, add inventory rows for:${MISSING_ROWS:- (none)}"
  say "and commit $PATHS_INCLUDE, $ALIASES_INCLUDE and $INVENTORY."
  say 'Dry run: nothing written.'
  exit 0
fi
if [ -n "$PENDING_STATUS" ]; then
  say 'These files already have changes (from you or an earlier attempt):'
  printf '%s' "$PENDING_STATUS" | sed 's/^/    /'
  confirm 'Commit them with the new setup?' || die 'nothing written.'
fi

create_includes
write_inventory
git add -- "$PATHS_INCLUDE" "$ALIASES_INCLUDE" "$INVENTORY"
say 'Staged:'
git diff --cached --name-status -- "$PATHS_INCLUDE" "$ALIASES_INCLUDE" "$INVENTORY" | sed 's/^/    /'
git commit -q -m "$COMMIT_MESSAGE" -- "$PATHS_INCLUDE" "$ALIASES_INCLUDE" "$INVENTORY" || {
  die 'the commit failed (a hook? missing user.name or user.email?). The files stay staged; fix the cause and run this script again.'
}
ok "committed: $COMMIT_MESSAGE"
