# Shared helpers of the onboarding stage scripts. Sourced, never run.
# shellcheck shell=bash disable=SC2034 # the variables are used by the sourcing scripts
#
# Every stage script has the same contract:
#   -h, --help     print usage
#   -y, --yes      answer every question with its default
#   -n, --dry-run  show what would change; change nothing
#       --status   print one line and exit 0 when the stage is done, else 1

ONBOARD_DIR=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
ONBOARD_ROOT=$(CDPATH='' cd -- "$ONBOARD_DIR/.." && pwd -P)
ENVMAKER_DIR=${ENVMAKER_DIR:-$HOME/envmaker}
ENVMAKER_URL=${ENVMAKER_URL:-https://github.com/sasuw/envmaker}
readonly ENVMAKER_REV=05111cbab1cb96300b3b8b1d24f272f3502f87ba
PERSONAL_DIR=${ONBOARD_PERSONAL_DIR:-$HOME/dotfiles-personal}
STOW_VERSION=2.4.1
# envmaker always runs /opt/stow-2.4.1/bin/stow; the override is for tests.
STOW_ROOT=${ONBOARD_STOW_ROOT:-/opt/stow-$STOW_VERSION}
ONBOARD_NAME=${ONBOARD_NAME:-${0##*/}}
ONBOARD_YES=${ONBOARD_YES:-0}
ONBOARD_DRY=${ONBOARD_DRY:-0}
ONBOARD_STATUS=0
ONBOARD_LIST=0

die() {
  printf '%s: %s\n' "$ONBOARD_NAME" "$*" >&2
  exit 1
}

say() { printf '%s\n' "$*"; }
ok() { printf '  ok       %s\n' "$*"; }
todo() { printf '  MISSING  %s\n' "$*"; }
heading() { printf '\n== %s ==\n' "$*"; }

# onboard_parse "$@": the standard options. A script that takes --list sets
# ONBOARD_ALLOW_LIST=1 first. Needs a usage function.
onboard_parse() {
  while [ $# -gt 0 ]; do
    case $1 in
      -h | --help) usage; exit 0 ;;
      -y | --yes) ONBOARD_YES=1 ;;
      -n | --dry-run) ONBOARD_DRY=1 ;;
      --status) ONBOARD_STATUS=1 ;;
      --list) [ "${ONBOARD_ALLOW_LIST:-0}" = 1 ] || { usage >&2; exit 2; }; ONBOARD_LIST=1 ;;
      *) printf '%s: unknown option: %s\n' "$ONBOARD_NAME" "$1" >&2; usage >&2; exit 2 ;;
    esac
    shift
  done
}

# confirm QUESTION [y|n]: the default answer is the second argument (y).
# --yes takes the default. Without a terminal and without --yes it stops.
confirm() {
  local question=$1 default=${2:-y} reply hint='[Y/n]'
  [ "$default" = y ] || hint='[y/N]'
  if [ "$ONBOARD_YES" = 1 ]; then
    printf '%s %s %s (--yes)\n' "$question" "$hint" "$default"
    [ "$default" = y ]
    return
  fi
  [ -t 0 ] || die "$question needs your answer. Run it in a terminal or add --yes."
  printf '%s %s ' "$question" "$hint"
  read -r reply || reply=n
  case $reply in
    '') [ "$default" = y ] ;;
    [Yy]*) return 0 ;;
    *) return 1 ;;
  esac
}

# --- envmaker -------------------------------------------------------------

# Older envmaker versions always print JSON and do not accept --json.
envmaker_json_args() {
  ENVMAKER_JSON_ARGS=()
  local rc=0
  grep -Eq -e '^[[:space:]]+--json[[:space:])]' -- "$1" || rc=$?
  [ "$rc" -le 1 ] || return "$rc"
  [ "$rc" -ne 0 ] || ENVMAKER_JSON_ARGS=(--json)
}

registry_file() { printf '%s/envmaker/config' "${XDG_CONFIG_HOME:-$HOME/.config}"; }

# The registry is read the way envmaker's bin/source_registry.sh reads it
# (dft_load_registry_from_file): as data, one line at a time; blank lines and
# lines starting with # are ignored; whitespace around the key and the value
# is trimmed; a line without = is a legacy bare path. Nothing is evaluated.
# registry_read sets REG_EXISTS (0|1), REG_IDS and REG_ROOTS (source.ID lines,
# in file order; the value unquoted but not expanded), REG_LEGACY (1 for a
# dotfiles_dir, dotfile_dir or bare-path line), REG_DEFAULT (the last
# writer.default_source value, unquoted) and REG_DEFAULT_COUNT.
REG_EXISTS=0 REG_IDS=() REG_ROOTS=() REG_LEGACY=0 REG_DEFAULT='' REG_DEFAULT_COUNT=0
REG_TRIM='' REG_VALUE='' REG_ROOT=''

reg_trim() { # reg_trim TEXT -> REG_TRIM
  REG_TRIM=${1#"${1%%[![:space:]]*}"}
  REG_TRIM=${REG_TRIM%"${REG_TRIM##*[![:space:]]}"}
}

reg_unquote() { # reg_unquote TEXT -> REG_VALUE (matching quotes only)
  case $1 in
    \"*\" | \'*\') REG_VALUE=${1:1:${#1}-2} ;;
    *) REG_VALUE=$1 ;;
  esac
}

# reg_expand TEXT -> REG_VALUE: only a leading ~, $HOME or ${HOME} expands.
# shellcheck disable=SC2016,SC2088 # literal config prefixes, expanded by hand
reg_expand() {
  case $1 in
    '~' | '$HOME' | '${HOME}') REG_VALUE=$HOME ;;
    '~/'*) REG_VALUE=$HOME/${1#'~/'} ;;
    '$HOME/'*) REG_VALUE=$HOME/${1#'$HOME/'} ;;
    '${HOME}/'*) REG_VALUE=$HOME/${1#'${HOME}/'} ;;
    *) REG_VALUE=$1 ;;
  esac
}

# canon_dir PATH -> REG_VALUE: the physical path of an existing directory, else
# PATH as written.
canon_dir() {
  local physical
  if physical=$(CDPATH='' cd -P -- "$1" 2>/dev/null && pwd -P); then
    REG_VALUE=$physical
  else
    REG_VALUE=$1
  fi
}

registry_read() {
  local file line key value
  REG_EXISTS=0 REG_IDS=() REG_ROOTS=() REG_LEGACY=0 REG_DEFAULT='' REG_DEFAULT_COUNT=0
  file=$(registry_file)
  [ -f "$file" ] || return 0
  REG_EXISTS=1
  while IFS= read -r line || [ -n "$line" ]; do
    reg_trim "$line"
    line=$REG_TRIM
    case $line in '' | '#'*) continue ;; esac
    case $line in
      *=*)
        reg_trim "${line%%=*}"
        key=$REG_TRIM
        reg_trim "${line#*=}"
        value=$REG_TRIM
        case $key in
          source.*)
            reg_unquote "$value"
            REG_IDS+=("${key#source.}")
            REG_ROOTS+=("$REG_VALUE")
            ;;
          writer.default_source)
            reg_unquote "$value"
            REG_DEFAULT=$REG_VALUE
            REG_DEFAULT_COUNT=$((REG_DEFAULT_COUNT + 1))
            ;;
          dotfiles_dir | dotfile_dir) REG_LEGACY=1 ;;
        esac
        ;;
      *) REG_LEGACY=1 ;;
    esac
  done <"$file"
}

# registry_root ID: sets REG_ROOT to the canonical root registered for ID;
# fails when ID is not registered. Run registry_read first.
registry_root() {
  local i
  for ((i = 0; i < ${#REG_IDS[@]}; i++)); do
    if [ "${REG_IDS[i]}" = "$1" ]; then
      reg_expand "${REG_ROOTS[i]}"
      canon_dir "$REG_VALUE"
      REG_ROOT=$REG_VALUE
      return 0
    fi
  done
  return 1
}

# registry_addition OUTFILE LINE...: write the bytes to append to the config:
# a line break first when the file does not end with one, then the lines.
# The existing bytes are never rewritten.
registry_addition() {
  local out=$1 file last
  shift
  file=$(registry_file)
  : >"$out" || die "cannot write $out"
  if [ -s "$file" ]; then
    last=$(tail -c 1 -- "$file") || die "cannot read $file"
    [ -z "$last" ] || printf '\n' >>"$out"
  fi
  [ $# -eq 0 ] || printf '%s\n' "$@" >>"$out"
}

require_envmaker() {
  local actual
  if [ ! -e "$ENVMAKER_DIR" ] && [ ! -L "$ENVMAKER_DIR" ]; then
    die "no envmaker at $ENVMAKER_DIR. Run 01_check_requirements.sh first."
  fi
  # Resolve the .git directory or worktree file at this path, without discovery.
  if ! actual=$(git -C "$ENVMAKER_DIR" --git-dir=.git rev-parse --verify 'HEAD^{commit}' 2>/dev/null); then
    die "cannot resolve envmaker HEAD at $ENVMAKER_DIR (expected $ENVMAKER_REV)."
  fi
  [ "$actual" = "$ENVMAKER_REV" ] ||
    die "envmaker at $ENVMAKER_DIR: expected HEAD $ENVMAKER_REV, found $actual."
  [ -f "$ENVMAKER_DIR/envmaker.sh" ] ||
    die "$ENVMAKER_DIR has no envmaker.sh."
}

# envmaker OPTIONS FUNCTION [ARGS]: without registered sources it uses this
# checkout as a one-source stack, as the README's manual commands did.
envmaker() {
  require_envmaker
  local -a ENVMAKER_JSON_ARGS
  envmaker_json_args "$ENVMAKER_DIR/envmaker.sh" || die 'cannot inspect envmaker options.'
  registry_read
  if [ ${#REG_IDS[@]} -gt 0 ]; then
    bash "$ENVMAKER_DIR/envmaker.sh" ${ENVMAKER_JSON_ARGS[@]+"${ENVMAKER_JSON_ARGS[@]}"} "$@"
  else
    bash "$ENVMAKER_DIR/envmaker.sh" ${ENVMAKER_JSON_ARGS[@]+"${ENVMAKER_JSON_ARGS[@]}"} --source "generic=$ONBOARD_ROOT" "$@"
  fi
}

onboard_log_dir() {
  local dir=${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles-onboard
  mkdir -p -- "$dir" || die "cannot create $dir"
  printf '%s' "$dir"
}

# show_tail LOG [LABEL]: the last lines of a failed command's log.
show_tail() {
  printf 'Last lines of %s:\n' "${2:-$1}" >&2
  tail -n 12 -- "$1" | cut -c1-300 | sed 's/^/    /' >&2
}

# tilde PATH: PATH with a leading $HOME shortened to ~.
tilde() {
  case $1 in
    "$HOME") printf '~' ;;
    "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;;
    *) printf '%s' "$1" ;;
  esac
}

# stack_load: compare envmaker's plan with what it recorded. The plan and
# `envmaker ls` both name, per link target, the owning source and the source
# file (owner.source_entry), so a file that moved inside one source counts as
# a change. A recorded link that envmaker no longer owns (owned false) is
# not applied: it counts as an addition when the plan wants the target and as
# a removal when it does not, so envmaker gets to refuse or repair it. Sets PLAN_PACKAGES, PLAN_TOTAL, PLAN_SOURCES, PLAN_ADDED,
# PLAN_REMOVED, PLAN_CHANGED, PLAN_CHANGES (their sum), PLAN_RECORDED (links
# envmaker recorded and still owns) and PLAN_PENDING (true or false). The raw
# JSON stays in the log directory. Returns 1 when envmaker cannot plan.
stack_load() {
  local dir plan_log ls_log counts
  dir=$(onboard_log_dir) || exit 1
  plan_log=$dir/plan.json
  ls_log=$dir/recorded.json
  envmaker plan >"$plan_log" 2>"$dir/plan.err" || return 1
  # What envmaker recorded earlier; a first run has no generation and no links.
  envmaker ls >"$ls_log" 2>/dev/null || printf '{"pending":false,"targets":[]}\n' >"$ls_log"
  counts=$(jq -rn --slurpfile plan "$plan_log" --slurpfile old "$ls_log" '
    def owners: map({key: .target, value: .owner}) | from_entries;
    ($plan[0].targets | owners) as $new |
    ($old[0].targets // [] | owners) as $recorded |
    ($old[0].targets // [] | map(select(.owned != false)) | owners) as $was |
    [($plan[0].packages | length), ($new | length),
     ($new | keys | map(select($was[.] == null)) | length),
     ($recorded | keys | map(select($new[.] == null)) | length),
     ($new | keys | map(select($was[.] != null and $was[.] != $new[.])) | length),
     ($was | length), ($old[0].pending // false),
     ([$plan[0].targets[].owner.source_id] | group_by(.) |
        map("\(.[0]): \(length)") | join(", "))] | @tsv') ||
    die "cannot read $plan_log or $ls_log"
  local IFS=$'\t'
  read -r PLAN_PACKAGES PLAN_TOTAL PLAN_ADDED PLAN_REMOVED PLAN_CHANGED PLAN_RECORDED \
    PLAN_PENDING PLAN_SOURCES <<<"$counts"
  PLAN_CHANGES=$((PLAN_ADDED + PLAN_REMOVED + PLAN_CHANGED))
}

# preview_stack: print what the stack would change and run envmaker's dry
# run. Sets the PLAN_* variables of stack_load. Full output goes to logs;
# --list prints every link.
preview_stack() {
  local dir plan_log dry_log
  require_envmaker
  dir=$(onboard_log_dir) || exit 1
  plan_log=$dir/plan.json
  dry_log=$dir/dry_run.json
  stack_load || {
    show_tail "$dir/plan.err"
    die 'envmaker could not plan the links (see above).'
  }
  if [ "$PLAN_PENDING" = true ]; then
    die 'an earlier apply was interrupted. Run: bash "'"$ENVMAKER_DIR"'/envmaker.sh" recover inspect  (README: "Recover an interrupted operation").'
  fi
  say "  packages selected  $PLAN_PACKAGES"
  say "  links in total     $PLAN_TOTAL ($PLAN_SOURCES)"
  if [ "$PLAN_CHANGES" = 0 ]; then
    say '  changes            none; everything is applied already'
  else
    say "  changes            $PLAN_ADDED to add, $PLAN_REMOVED to remove, $PLAN_CHANGED to update"
  fi
  envmaker --dry-run execstow restow >"$dry_log" 2>"$dir/dry_run.err" || {
    show_tail "$dir/dry_run.err"
    die 'envmaker refused the dry run (see above).'
  }
  ok "envmaker accepts the plan (details: $(tilde "$plan_log"))"
  if [ "$ONBOARD_LIST" = 1 ]; then
    jq -r '.targets[] | "  ~/\(.target)  <-  \(.owner.source_id)"' "$plan_log"
  fi
}

# Warn when the checkout is not where the shell expects it.
warn_dotfile_dir() {
  local expected
  expected=$(CDPATH='' cd -- "$HOME/dotfiles" 2>/dev/null && pwd -P) || expected=
  [ "$expected" = "$ONBOARD_ROOT" ] && return 0
  say ''
  say "Note: this checkout is not ~/dotfiles. Put this line into"
  say "  ~/.shellinclude/00-private-root.sh (or your environment):"
  say "  export DOTFILE_DIR=\"$ONBOARD_ROOT\""
}
