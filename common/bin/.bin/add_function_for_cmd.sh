#!/usr/bin/env zsh
#
# Append a shell function (or alias) to a selected layer, source or file, or to
# the source that writer.default_source names.
# See add_function_for_cmd.sh --help.

set -euo pipefail

script_name="${0:t}"
# Resolve the stowed script link to locate the shared editing library; the
# checkout that holds the script is also scanned for duplicate definitions.
repo_root="${0:A:h:h:h:h}"
source "${0:A:h}/lib/dotfiles_edit_lib.zsh"

usage() {
  cat <<HELP
Usage: $script_name [OPTIONS] NAME COMMAND

Append a function NAME that runs COMMAND to a selected file:

  function NAME(){
    COMMAND
  }

Quote COMMAND as one argument. Every COMMAND line is indented by two spaces.

Options:
  -a, --alias      Write alias NAME='COMMAND' instead of a function
  -A, --pass-args  Append "\$@" to COMMAND, so NAME forwards its arguments
                   (a function only; an alias always forwards them)
      --layer-root DIR  Select a layer and its standard aliases include
      --source ID       Select the layer root registered as source.ID in
                        \${XDG_CONFIG_HOME:-\$HOME/.config}/envmaker/config;
                        its include is common/alias/.shellinclude/
                        zz-ID-aliases.sh if present, else aliases.sh
  -f, --file FILE       Write to an explicit existing shell include file;
                        with --layer-root or --source, FILE must be inside
                        that root and its Git repository
      --public          Allow an explicit destination that is exported to
                        the public repository or cannot be classified
      --force      Allow a NAME that is already a command, builtin, or
                   reserved word for zsh
  -n, --dry-run    Print the definition and target file; change nothing
      --no-git     Append only; skip staging, committing, and pushing
  -h, --help       Show this help

Without --layer-root, --source or --file, the source that
writer.default_source=ID in that registry names is used as with --source ID;
without that entry the run is refused. An unknown ID fails.
The final file is exported when a .dotfiles-public-export marker sits in its
directory or any directory above it. Otherwise the export inventory
docs/plans/public_release_inventory.json at the root of its Git checkout
decides: layer personal or excluded is private, generic is exported, a file
without a row, or with several hard links, is unclassified. An exported or
unclassified file needs an explicit destination and --public. So a personal
source needs its include listed as personal in its own inventory first;
onboard/mark_personal_includes.sh does that. See docs/helper_scripts.md.
--source excludes --layer-root.
The run is refused when NAME is invalid, NAME is already defined in FILE, in
the shell files of the selected root, of this script's checkout or of any
source in the registry, or when the file would not pass zsh -n. An invalid
registry is refused, also without --source. So is a scan that cannot read a
scanned root, a directory below its common/ or parts/, or a shell file.
By default, stage and commit only FILE, then push the current branch to its
push remote (falling back to origin). FILE must be tracked and unchanged.
Reload interactive shells with soz afterwards.

Examples (the generic checkout ~/dotfiles is published):
  $script_name --source personal show_root 'git rev-parse --show-toplevel'
  $script_name show_top 'git rev-parse --show-toplevel'   # writer.default_source=personal
  $script_name --layer-root ~/dotfiles --public show_git_dir 'git rev-parse --git-dir'
HELP
}

die() {
  print -u2 -r -- "$script_name: $*"
  exit 1
}

usage_error() {
  print -u2 -r -- "$script_name: $*"
  print -u2 -r -- "Run '$script_name --help' for usage."
  exit 2
}

# Prints each definition of $1 (function, name(), or alias) in the given files.
find_definitions() {
  local name="$1"; shift
  local quoted="${name//./\\.}"
  # An alias can quote its name alone or the entire NAME=COMMAND argument.
  local pattern="^[[:space:]]*(function[[:space:]]+${quoted}([[:space:]]*\\(\\))?([[:space:]]|\\{|\$)|${quoted}[[:space:]]*\\(\\)|alias([[:space:]]+-[a-zA-Z]+)*[[:space:]]+['\"]?${quoted}['\"]?=)"
  (( $# )) || return 1
  grep -HnE -- "$pattern" "$@"
}

# The scan treats a path as absent only when it does not exist even as a
# name (lstat fails). Its parent is always checked first, so a failing lstat
# means the path is missing, not hidden behind a directory without search
# permission.
scan_path_exists() {
  [[ -e "$1" || -L "$1" ]]
}

# Dies unless PATH resolves to a directory with read and search permission;
# otherwise the scan below it would be silently incomplete. A symlink is
# followed, so its target is checked.
require_scannable_directory() {
  local reason='directory needs read and search permission'
  if [[ ! -e "$1" ]]; then
    reason='path cannot be resolved'
  elif [[ ! -d "$1" ]]; then
    reason='not a directory'
  fi
  [[ -d "$1" && -r "$1" && -x "$1" ]] || die "duplicate scan is incomplete: $reason: $1"
}

# Dies unless PATH resolves to a regular file. Whether it can be read is
# checked by the caller's grep status.
require_scannable_file() {
  local reason='not a regular file'
  [[ -e "$1" ]] || reason='path cannot be resolved'
  [[ -f "$1" ]] || die "duplicate scan is incomplete: $reason: $1"
}

# scan_tree DIR top START... | scan_tree DIR include
# Lists with find in DIR and appends the shell files to reply. top walks the
# START points (./common, ./parts): it descends into directories that are not
# hidden, and into a .shellinclude that is not inside another one, and lists
# regular files with names that are not hidden inside .shellinclude trees.
# include walks DIR, a .shellinclude reached through a symlink, the same way.
# Symlinks below the start are not followed, as with the zsh glob
# (common|parts)/**/.shellinclude/**/*(.) this replaces, except a
# .shellinclude symlink: the glob named that component literally and so
# followed it. Every directory listed must be readable and searchable, and
# find must succeed.
scan_tree() {
  emulate -L zsh
  local dir="$1" kind="$2" listing entry find_status=0
  local -a entries
  shift 2
  # Relative paths keep -path from matching inside DIR itself.
  if [[ "$kind" == top ]]; then
    listing="$(builtin cd -q -- "$dir" && command find -H "$@" \
      -type d -name '.*' \( ! -name .shellinclude -o -path '*/.shellinclude/*' \) -prune \
      -o -type d -print0 \
      -o -type l -name .shellinclude ! -path '*/.shellinclude/*' -print0 \
      -o -type f ! -name '.*' -path '*/.shellinclude/*' -print0)" || find_status=$?
  else
    listing="$(builtin cd -q -- "$dir" && command find . \
      -type d -name '.?*' -prune \
      -o -type d -print0 \
      -o -type f ! -name '.*' -print0)" || find_status=$?
  fi
  entries=(${(0)listing})
  for entry in "${entries[@]}"; do
    [[ "$entry" != . ]] || continue
    entry="$dir/${entry#./}"
    if [[ "${entry:t}" == .shellinclude && -L "$entry" ]]; then
      require_scannable_directory "$entry"
      scan_tree "$entry" include
    elif [[ -d "$entry" ]]; then
      require_scannable_directory "$entry"
    else
      reply+=("$entry")
    fi
  done
  (( ! find_status )) \
    || die "duplicate scan is incomplete: find could not list every directory below $dir (exit $find_status)"
}

# repo_shell_files ROOT
# Sets reply to the shell files of ROOT that define functions and aliases:
# the files scan_tree lists below common/ and parts/, plus the zsh and Bash
# startup files in common/zsh/ and common/bash/. ROOT must be a readable and
# searchable directory. A missing common/, parts/, common/zsh/, common/bash/
# or startup file is skipped. One that exists, also as a symlink, must
# resolve to a directory that can be listed and entered, or to a regular
# file; otherwise the scan would be incomplete and the run is refused.
repo_shell_files() {
  emulate -L zsh
  local root="$1" entry startup
  local -a starts
  reply=()
  require_scannable_directory "$root"
  for entry in common parts; do
    scan_path_exists "$root/$entry" || continue
    require_scannable_directory "$root/$entry"
    starts+=("./$entry")
  done
  (( ! ${#starts} )) || scan_tree "$root" top "${starts[@]}"
  for entry in common/zsh:.zshrc:.zshenv common/bash:.bashrc:.bash_profile; do
    scan_path_exists "$root/${entry%%:*}" || continue
    require_scannable_directory "$root/${entry%%:*}"
    for startup in "${(@)${(s.:.)entry}[2,-1]}"; do
      startup="$root/${entry%%:*}/$startup"
      scan_path_exists "$startup" || continue
      require_scannable_file "$startup"
      reply+=("$startup")
    done
  done
}

main() {
  local as_alias=0 pass_args=0 force=0 dry_run=0 use_git=1 file=''
  local dotfiles_edit_layer_option='' dotfiles_edit_file_option='' dotfiles_edit_source_option=''
  local dotfiles_edit_public_option=0
  while (( $# )); do
    case "$1" in
      -a|--alias) as_alias=1; shift ;;
      -A|--pass-args) pass_args=1; shift ;;
      --layer-root|-f|--file|--file=*|--source|--source=*|--public)
        dotfiles_edit_parse_destination_option "$@"
        shift "$REPLY" ;;
      --force) force=1; shift ;;
      -n|--dry-run) dry_run=1; shift ;;
      --no-git) use_git=0; shift ;;
      -h|--help) usage; return 0 ;;
      --) shift; break ;;
      -*) usage_error "unknown option: $1" ;;
      *) break ;;
    esac
  done
  (( $# == 2 )) || usage_error "expected NAME and COMMAND, got $# argument(s)"
  local name="$1" cmd="$2"

  [[ "$name" =~ '^[A-Za-z_][A-Za-z0-9_.-]*$' ]] \
    || die "invalid name '$name': use letters, digits, '_', '.', '-', not starting with a digit, '.' or '-'"
  [[ "$cmd" == *[^[:space:]]* ]] || die 'COMMAND is empty'
  local dotfiles_edit_file dotfiles_edit_layer dotfiles_edit_root dotfiles_edit_relative
  local dotfiles_edit_branch dotfiles_edit_remote dotfiles_edit_selected dotfiles_edit_identity
  local dotfiles_edit_class dotfiles_edit_path_ids
  dotfiles_edit_select_file "$dotfiles_edit_layer_option" "$dotfiles_edit_file_option" \
    'common/alias/.shellinclude/aliases.sh' "$dotfiles_edit_source_option" aliases \
    "$dotfiles_edit_public_option"
  file="$dotfiles_edit_file"
  local search_root="$dotfiles_edit_layer"
  if [[ -z "$search_root" ]]; then
    search_root="$(git --no-optional-locks -C "${file:h}" rev-parse --show-toplevel 2>/dev/null)" \
      || search_root="${file:h}"
  fi
  # Every registered source, so a definition in another source is found too.
  local -a dotfiles_edit_scan_roots search_roots
  dotfiles_edit_registered_roots
  search_roots=("${search_root:A}" "${repo_root:A}" "${dotfiles_edit_scan_roots[@]}")
  if (( as_alias )); then
    (( ! pass_args )) || usage_error '--pass-args applies to functions only'
    [[ "$cmd" != *$'\n'* ]] || die 'an alias must be a single line; omit --alias for a function'
  fi

  local -a search_files reply
  local root
  search_files=("$file")
  for root in "${(u)search_roots[@]}"; do
    repo_shell_files "$root"
    search_files+=("${reply[@]}")
  done
  # grep exits 1 for no match; 2 or more means a file could not be read, so
  # the scan is incomplete even when grep also printed a match.
  local existing scan_status=0
  existing="$(find_definitions "$name" "${(u)search_files[@]}")" || scan_status=$?
  case "$scan_status" in
    0) die "'$name' is already defined:"$'\n'"$existing" ;;
    1) ;;
    *) die "duplicate scan is incomplete: grep could not read every shell file (exit $scan_status)" ;;
  esac

  local kind
  kind="$(whence -w -- "$name" 2>/dev/null)" && kind="${kind#*: }" || kind=''
  if [[ -n "$kind" && "$kind" != none ]]; then
    (( force )) || die "'$name' is already a zsh $kind ($(whence -- "$name")); use --force to shadow it"
    print -u2 -r -- "$script_name: warning: '$name' shadows a zsh $kind"
  fi

  local block
  if (( as_alias )); then
    block="alias $name=${(qq)cmd}"
  else
    (( ! pass_args )) || cmd+=' "$@"'
    local line
    block="function $name(){"
    for line in "${(@f)cmd}"; do
      block+=$'\n'"${line:+  }$line"
    done
    block+=$'\n}'
  fi

  # Keep one blank line between entries, also when the file lacks a final LF.
  local prefix='' last_byte
  if [[ -s "$file" ]]; then
    last_byte="$(tail -c 1 -- "$file")" || die "could not read the last byte of $file"
    prefix=$'\n'
    [[ -z "$last_byte" ]] || prefix=$'\n\n'
  fi

  if ! { cat -- "$file"; print -rn -- "$prefix$block"$'\n'; } | zsh -n 2>/dev/null; then
    die "the result would not pass zsh -n; check the quoting of COMMAND:"$'\n'"$block"
  fi

  if (( use_git )); then
    dotfiles_edit_prepare_git "$file"
    file="$dotfiles_edit_file"
  fi

  if (( dry_run )); then
    dotfiles_edit_confirm_target
    print -r -- "Would append to $file:"
    print -r -- "$block"
    if (( use_git )); then
      dotfiles_edit_preview_git
    fi
    return 0
  fi
  dotfiles_edit_append "$prefix$block"$'\n'
  print -r -- "Appended to $file:"
  print -r -- "$block"
  if (( use_git )); then
    dotfiles_edit_publish "alias: add $name" definition
  fi
  print -r -- "Run soz to load it in this shell."
}

main "$@"
