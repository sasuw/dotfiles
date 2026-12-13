#!/usr/bin/env bash
# Capture the real envmaker and Stow output the onboarding scripts act on.
# The captures feed tests/onboard_test.py. See PROVENANCE.md next to them.

# Keep the caller's working directory and protect trailing line breaks from
# command substitution. Prefix relative operands so a literal "-" stays a path.
capture_physical_dir() {
  local dir=$1 resolved
  [[ $dir == /* ]] || dir=./$dir
  resolved=$(CDPATH='' cd -P -- "$dir" && pwd -P && printf '.') || return 1
  printf -v "$2" '%s' "${resolved%$'\n.'}"
}

capture_script_dir() {
  local script_path=${BASH_SOURCE[0]}
  [[ $script_path == */* ]] || script_path=./$script_path
  capture_physical_dir "${script_path%/*}/" "$1"
}

# Sourcing this file lets the fixture tests exercise the publication boundary.
publish_captures() {
  local script_dir=''
  capture_script_dir script_dir || return 1
  python3 -I -B "$script_dir/../capture_scrub.py" publish-onboard "$@"
}

if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
  return
fi

set -euo pipefail
umask 022

script_name="${0##*/}"
SCRIPT_DIR='' REPO_ROOT=''
capture_script_dir SCRIPT_DIR
capture_physical_dir "$SCRIPT_DIR/../../.." REPO_ROOT

usage() {
  cat <<HELP
Usage: $script_name [-n|--dry-run] --envmaker DIR --out DIR [--onboard DIR]

Run the envmaker checkout DIR (envmaker.sh and bin/stow_probe.pl) and the
pinned Stow in a disposable HOME, and write scrubbed captures into --out,
which must not exist. STOW_VERSION (default 2.4.1) selects
/opt/stow-<version>/bin/stow, as envmaker does.

Everything runs under env -i with the disposable HOME, XDG roots and TMPDIR,
PATH=/usr/bin:/bin and LC_ALL=C, from an empty working directory, so nothing
of the caller's home or configuration is read or written. The disposable root
becomes @ROOT@ in every capture; the Perl interpreter, the Stow module path and
the envmaker checkout of this machine become @PERL@, @STOW_MODULE@ and
@ENVMAKER@. In recover inspect, the boot ID and nonempty filesystem UUIDs
become @BOOT_ID@ and @FS_UUID@. The producer also normalizes the journal IDs,
process and filesystem numbers, and timestamps. A failed capture, invalid identifier
or remaining UUID-shaped token prevents publication.

States captured, in the order they happen:
  ls.initial        ls before any apply
  plan.first        plan for one source with one file; dry_run.first
  apply.first       first apply; ls.first after it; apply.noop on a second run
  plan.added        a second file in the same source; apply.added; ls.added
  plan.moved        that file moved to another package of the same source;
                    apply.moved; ls.moved
  unowned           after the moved state, a regular file takes the place of a
                    recorded link and that link's source is removed: plan,
                    ls (owned false), dry run and apply; then it is restored
  pending           an apply stopped by envmaker's test driver (failpoint
                    before-stow) in an envmaker-state test HOME: ls, plan,
                    dry run, apply and recover inspect
  reject.*          dry run and apply with a regular file where a link goes
  init.stdout       envmaker init of a second repository
  plan.stack        two sources (generic, personal) with the personal
                    includes marked by $script_name's --onboard scripts;
                    apply.stack; ls.stack; listdirs.ok.txt
  listdirs.duplicate  a registry that names one source ID twice
  listdirs.missing  a registry whose source directory does not exist
  probe.ok          stow_probe.pl with the right version
  probe.mismatch    stow_probe.pl with a wrong version
  capture.tsv       the command and exit status of every capture

Options:
      --envmaker DIR  envmaker checkout at the supported revision
      --out DIR       New directory for the captures
      --onboard DIR   Onboarding scripts that mark the personal includes
                      (default: export/public/onboard or onboard next to the tests)
  -n, --dry-run       Check the arguments and tools; capture nothing
  -h, --help          Show this help
HELP
}

die() {
  printf '%s: %s\n' "$script_name" "$*" >&"${die_fd:-2}"
  exit 1
}

envmaker_dir='' out='' onboard='' dry_run=false
while (($#)); do
  case "$1" in
    --envmaker | --out | --onboard)
      (($# >= 2)) && [[ -n "$2" ]] || die "$1 needs a value"
      case "$1" in
        --envmaker) envmaker_dir=$2 ;;
        --out) out=$2 ;;
        --onboard) onboard=$2 ;;
      esac
      shift 2
      ;;
    -n | --dry-run) dry_run=true; shift ;;
    -h | --help) usage; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[[ -n "$envmaker_dir" && -n "$out" ]] || { usage >&2; exit 2; }
if [[ -z "$onboard" ]]; then
  for candidate in "$REPO_ROOT/export/public/onboard" "$REPO_ROOT/onboard"; do
    [[ -d "$candidate" ]] && { onboard=$candidate; break; }
  done
fi
STOW_VERSION=${STOW_VERSION:-2.4.1}
stow_exe=${STOW_BIN:-/opt/stow-$STOW_VERSION/bin/stow}
hash python3 2>&- || die 'Python 3 is required'
for tool in jq git perl sed cmp; do
  command -v "$tool" >/dev/null 2>&1 || die "$tool is required"
done
[[ -f "$envmaker_dir/envmaker.sh" && -f "$envmaker_dir/bin/stow_probe.pl" ]] ||
  die "$envmaker_dir is no envmaker checkout"
[[ -x "$stow_exe" ]] || die "$stow_exe is not installed"
[[ -x "$onboard/mark_personal_includes.sh" ]] || die "no onboarding scripts at $onboard"
[[ -f "$onboard/lib/onboard_lib.sh" ]] || die "no onboarding library at $onboard/lib/onboard_lib.sh"
[[ ! -e "$out" && ! -L "$out" ]] || die "$out exists"
capture_physical_dir "$envmaker_dir" envmaker_dir || die "cannot resolve envmaker directory: $envmaker_dir"
envmaker_rev=$(git -C "$envmaker_dir" rev-parse HEAD 2>/dev/null) || envmaker_rev=unknown
if [[ "$dry_run" == true ]]; then
  printf 'Would capture envmaker %s and %s into %s\n' "$envmaker_rev" "$stow_exe" "$out"
  exit 0
fi

# Reuse the published onboarding compatibility detection. The library replaces
# die and STOW_VERSION. A dry run stops above and runs nothing from --onboard.
capture_stow_version=$STOW_VERSION
# shellcheck disable=SC1091 # --onboard chooses the library at runtime
source "$onboard/lib/onboard_lib.sh"
die() {
  printf '%s: %s\n' "$script_name" "$*" >&"${die_fd:-2}"
  exit 1
}
STOW_VERSION=$capture_stow_version
envmaker_json_args "$envmaker_dir/envmaker.sh" || die 'cannot inspect envmaker options'

root=$(mktemp -d "${TMPDIR:-/tmp}/onboard-capture.XXXXXX") || die 'cannot create a temporary directory'
root=$(CDPATH='' cd -- "$root" && pwd -P)
trap 'rm -rf -- "$root"' EXIT
# Keep capture writes under the disposable root until validation succeeds.
destination=$out
out=$root/captures

home=$root/home
generic=$home/dotfiles
personal=$home/dotfiles-personal
cwd=$root/cwd
mkdir -p -- "$out" "$home" "$cwd" "$root/tmp" "$generic/common/base" "$generic/common/replacement" \
  "$generic/parts" "$generic/rules"
touch "$generic/parts/.gitkeep" "$generic/rules/.gitkeep"
printf '# zshrc\n' >"$generic/common/base/.zshrc"

emit_env() {
  printf '%s\n' "HOME=$1" "XDG_CONFIG_HOME=$1/.config" "XDG_STATE_HOME=$1/.local/state" \
    "XDG_DATA_HOME=$1/.local/share" "XDG_CACHE_HOME=$1/.cache" "TMPDIR=$root/tmp" \
    PATH=/usr/bin:/bin LC_ALL=C \
    "GIT_CONFIG_GLOBAL=$1/.gitconfig" GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=Capture \
    GIT_COMMITTER_NAME=Capture GIT_AUTHOR_EMAIL=capture@example.invalid \
    GIT_COMMITTER_EMAIL=capture@example.invalid \
    GIT_AUTHOR_DATE=2000-01-01T00:00:00Z GIT_COMMITTER_DATE=2000-01-01T00:00:00Z \
    "STOW_VERSION=$STOW_VERSION"
}

tsv=$out/capture.tsv
printf 'name\tstatus\tcommand\n' >"$tsv"

# cap NAME HOME [--stdout-ext EXT] -- ARGS...: run envmaker with the stack
# arguments in ARGS; store stdout as NAME.json and stderr and status as
# NAME.stderr and NAME.rc when they are not empty / always the status.
cap() {
  local name=$1 h=$2 ext=json status
  shift 2
  if [[ "$1" == --ext ]]; then ext=$2; shift 2; fi
  local json_args=()
  if [[ "$ext" == json || "$name" == recover.pending ]]; then
    json_args=(${ENVMAKER_JSON_ARGS[@]+"${ENVMAKER_JSON_ARGS[@]}"})
  fi
  local env_args=()
  while IFS= read -r line; do env_args+=("$line"); done < <(emit_env "$h")
  set +e
  (cd -- "$cwd" && env -i "${env_args[@]}" bash "$envmaker_dir/envmaker.sh" ${json_args[@]+"${json_args[@]}"} "$@") \
    >"$out/$name.$ext" 2>"$out/$name.stderr"
  status=$?
  set -e
  printf '%s\n' "$status" >"$out/$name.rc"
  [[ -s "$out/$name.stderr" ]] || rm -f -- "$out/$name.stderr"
  [[ -s "$out/$name.$ext" ]] || rm -f -- "$out/$name.$ext"
  {
    printf '%s\t%s\tenvmaker.sh ' "$name" "$status"
    if (( ${#json_args[@]} )); then printf '%s ' "${json_args[@]}"; fi
    printf '%s\n' "$*"
  } >>"$tsv"
}

first_stack=(--source "generic=$generic")

cap ls.initial "$home" "${first_stack[@]}" ls
cap plan.first "$home" "${first_stack[@]}" plan
cap dry_run.first "$home" "${first_stack[@]}" --dry-run "execstow" "restow"
cap apply.first "$home" "${first_stack[@]}" "execstow" "restow"
cap ls.first "$home" "${first_stack[@]}" ls
cap apply.noop "$home" "${first_stack[@]}" "execstow" "restow"

printf '# bashrc\n' >"$generic/common/base/.bashrc"
cap plan.added "$home" "${first_stack[@]}" plan
cap apply.added "$home" "${first_stack[@]}" "execstow" "restow"
cap ls.added "$home" "${first_stack[@]}" ls

mv -- "$generic/common/base/.bashrc" "$generic/common/replacement/.bashrc"
cap plan.moved "$home" "${first_stack[@]}" plan
cap apply.moved "$home" "${first_stack[@]}" "execstow" "restow"
cap ls.moved "$home" "${first_stack[@]}" ls

# An unowned recorded link: a regular file replaces the link of .bashrc, whose
# source is removed. envmaker keeps the record, with owned false.
rm -f -- "$home/.bashrc"
printf 'mine\n' >"$home/.bashrc"
rm -f -- "$generic/common/replacement/.bashrc"
cap plan.unowned "$home" "${first_stack[@]}" plan
cap ls.unowned "$home" "${first_stack[@]}" ls
cap dry_run.unowned "$home" "${first_stack[@]}" --dry-run "execstow" "restow"
cap apply.unowned "$home" "${first_stack[@]}" "execstow" "restow"
rm -f -- "$home/.bashrc"
printf '# bashrc\n' >"$generic/common/replacement/.bashrc"
cap apply.restored "$home" "${first_stack[@]}" "execstow" "restow"

# A regular file where a link belongs: a second, separate home.
home2=$root/home2
mkdir -p -- "$home2"
printf 'mine\n' >"$home2/.zshrc"
cp -R -- "$generic" "$home2/dotfiles"
mv -- "$home2/dotfiles/common/replacement/.bashrc" "$home2/dotfiles/common/base/.bashrc"
cap reject.dry_run "$home2" --source "generic=$home2/dotfiles" --dry-run "execstow" "restow"
cap reject.apply "$home2" --source "generic=$home2/dotfiles" "execstow" "restow"

# An interrupted apply. envmaker's own test driver stops the apply before
# Stow runs; it only works in a HOME named like envmaker-state.X/N/home.
pend_home=$root/envmaker-state.capture/1/home
mkdir -p -- "$pend_home/dotfiles/common/base" "$pend_home/dotfiles/parts" \
  "$pend_home/dotfiles/rules" "$pend_home/.config/envmaker"
touch "$pend_home/dotfiles/parts/.gitkeep" "$pend_home/dotfiles/rules/.gitkeep"
printf '# zshrc\n' >"$pend_home/dotfiles/common/base/.zshrc"
printf 'fixture' >"$pend_home/.overlay-state-test"
# shellcheck disable=SC2016 # the registry holds a literal $HOME
printf 'source.generic="$HOME/dotfiles"\n' >"$pend_home/.config/envmaker/config"
pend_env=()
while IFS= read -r line; do pend_env+=("$line"); done < <(emit_env "$pend_home")
# Parser diagnostics may contain raw bytes from the capture.
exec 3>&2 2>&-
die_fd=3
interpreter=$(jq -r '.stow.interpreter' "$out/plan.first.json") || die 'cannot read the plan'
module=$(jq -r '.stow.module' "$out/plan.first.json") || die 'cannot read the plan'
exec 2>&3 3>&-
die_fd=2
[[ -x "$interpreter" && -f "$module" ]] || die 'cannot resolve recorded tool paths'
set +e
(cd -- "$cwd" && env -i "${pend_env[@]}" "$interpreter" \
  "$envmaker_dir/tests/overlay_state_driver.pl" apply before-stow) >/dev/null 2>"$out/driver.pending.stderr"
status=$?
set -e
printf '%s\n' "$status" >"$out/driver.pending.rc"
printf 'driver.pending\t%s\toverlay_state_driver.pl apply before-stow\n' "$status" >>"$tsv"
cap ls.pending "$pend_home" ls
cap plan.pending "$pend_home" plan
cap dry_run.pending "$pend_home" --dry-run "execstow" "restow"
cap apply.pending "$pend_home" "execstow" "restow"
cap recover.pending "$pend_home" --ext txt "recover" "inspect"

# The stack: init a personal repository, mark its includes, register both.
cap init "$home" --ext stdout init "$personal"
env_args=()
while IFS= read -r line; do env_args+=("$line"); done < <(emit_env "$home")
tool_path=$(dirname -- "$(command -v jq)"):$(dirname -- "$(command -v git)"):/usr/bin:/bin
{
  (cd -- "$cwd" && env -i "${env_args[@]}" PATH="$tool_path" \
  bash "$onboard/mark_personal_includes.sh" --dir "$personal" --yes >/dev/null)
} 2>"$root/marker.stderr" || die 'cannot mark personal includes'
mkdir -p -- "$home/.config/envmaker"
# shellcheck disable=SC2016 # the registry holds a literal $HOME
printf 'source.generic="$HOME/dotfiles"\nsource.personal="$HOME/dotfiles-personal"\n' \
  >"$home/.config/envmaker/config"
cap listdirs.ok "$home" --ext txt listdirs
cap plan.stack "$home" plan
cap apply.stack "$home" "execstow" "restow"
cap ls.stack "$home" ls
# shellcheck disable=SC2016 # the registry holds a literal $HOME
printf 'source.generic="$HOME/dotfiles"\nsource.generic="$HOME/dotfiles-personal"\n' \
  >"$home/.config/envmaker/config"
cap listdirs.duplicate "$home" --ext txt listdirs
# shellcheck disable=SC2016 # the registry holds a literal $HOME
printf 'source.generic="$HOME/no-such-checkout"\n' >"$home/.config/envmaker/config"
cap listdirs.missing "$home" --ext txt listdirs

# The Stow probe, with the interpreter envmaker itself reports.
probe() { # probe NAME VERSION
  local status
  set +e
  env -i PATH=/usr/bin:/bin LC_ALL=C "$interpreter" "$envmaker_dir/bin/stow_probe.pl" \
    "$stow_exe" "$2" >"$out/$1.json" 2>"$out/$1.stderr"
  status=$?
  set -e
  printf '%s\n' "$status" >"$out/$1.rc"
  [[ -s "$out/$1.stderr" ]] || rm -f -- "$out/$1.stderr"
  [[ -s "$out/$1.json" ]] || rm -f -- "$out/$1.json"
  printf '%s\t%s\tstow_probe.pl %s %s\n' "$1" "$status" "$stow_exe" "$2" >>"$tsv"
}
probe probe.ok "$STOW_VERSION"
probe probe.mismatch 9.9.9

perl_version=$(perl -e 'print $^V') || die 'cannot read the Perl version'
captured_at=$(date -u +%Y-%m-%dT00:00Z) || die 'cannot read the date'
printf 'envmaker\t%s\nstow\t%s\nperl\t%s\ncaptured\t%s\n' "$envmaker_rev" "$STOW_VERSION" \
  "$perl_version" "$captured_at" >"$out/VERSIONS.tsv"
publish_captures "$out" "$destination" "$root" "$module" "$interpreter" "$envmaker_dir" "$SCRIPT_DIR/current" ||
  die 'cannot publish captures'
printf 'Captured %s files into %s\n' "$(find "$destination" -type f | wc -l | tr -d ' ')" "$destination"
