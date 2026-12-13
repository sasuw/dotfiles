# Shared destination selection and Git workflow for dotfiles-editing commands.
# Source from zsh. Consumers provide die() (exit 1) and usage_error() (exit 2),
# and call prepare before changing the target.
# select sets dotfiles_edit_{file,layer,selected,identity,path_ids,class};
# prepare sets dotfiles_edit_{file,root,relative,branch,remote}. Consumers can
# localize these names in their calling function (zsh dynamic scope). Consumers change
# the target only through dotfiles_edit_append, and call
# dotfiles_edit_confirm_target before a preview.
#
# Without --layer-root, --source or --file, select uses the source that
# writer.default_source names in the registry. It then classifies the final
# file (dotfiles_edit_classify) and requires an explicit destination and
# --public for anything outside the private layer.
#
# Source registry: ${XDG_CONFIG_HOME:-$HOME/.config}/envmaker/config,
# read as data with the contract of dft_load_registry and dft_add_source in
# envmaker's bin/source_registry.sh. Nothing in it is evaluated, sourced,
# globbed or expanded, except a leading ~, $HOME or ${HOME} alone or before
# a slash. The registry functions start with
# `emulate -L zsh`, so startup-file options cannot change parsing; ERR_EXIT is
# off there, so every failure is checked explicitly.

# Option parsing for --layer-root, -f/--file, --file=, --source, --source=
# and --public. Sets REPLY to the number of arguments consumed (0: "$1" is no
# such option) and the caller's dotfiles_edit_{layer,file,source,public}_option.
# Each destination option may be given once and must not be empty; --source
# and --layer-root exclude each other. Every violation is a usage error.
dotfiles_edit_parse_destination_option() {
  emulate -L zsh
  local option="$1" value
  REPLY=0
  case "$option" in
    --public)
      dotfiles_edit_public_option=1; REPLY=1 ;;
    --layer-root)
      (( $# >= 2 )) || usage_error "$option needs a directory"
      [[ -z "$dotfiles_edit_layer_option" ]] || usage_error 'layer root was specified more than once'
      [[ -n "$2" ]] || usage_error 'layer root is empty'
      [[ -z "$dotfiles_edit_source_option" ]] || usage_error '--source cannot be combined with --layer-root'
      dotfiles_edit_layer_option="$2"; REPLY=2 ;;
    -f|--file|--file=*)
      if [[ "$option" == --file=* ]]; then
        value="${option#--file=}"; REPLY=1
      else
        (( $# >= 2 )) || usage_error "$option needs a file"
        value="$2"; REPLY=2
      fi
      [[ -z "$dotfiles_edit_file_option" ]] || usage_error 'file was specified more than once'
      [[ -n "$value" ]] || usage_error 'file is empty'
      dotfiles_edit_file_option="$value" ;;
    --source|--source=*)
      if [[ "$option" == --source=* ]]; then
        value="${option#--source=}"; REPLY=1
      else
        (( $# >= 2 )) || usage_error "$option needs a source ID"
        value="$2"; REPLY=2
      fi
      [[ -z "$dotfiles_edit_source_option" ]] || usage_error 'source was specified more than once'
      [[ -n "$value" ]] || usage_error 'source is empty'
      dotfiles_edit_valid_source_id "$value" \
        || usage_error "invalid source ID: $value (use letters, digits, '_' and '-', starting with a letter or digit)"
      [[ -z "$dotfiles_edit_layer_option" ]] || usage_error '--source cannot be combined with --layer-root'
      dotfiles_edit_source_option="$value" ;;
  esac
}

dotfiles_edit_valid_source_id() {
  emulate -L zsh
  local LC_ALL=C
  [[ "$1" =~ '^[A-Za-z0-9][A-Za-z0-9_-]*$' ]]
}

# Sets REPLY to the registry path; an empty XDG_CONFIG_HOME counts as unset.
dotfiles_edit_registry_path() {
  REPLY="${XDG_CONFIG_HOME:-$HOME/.config}/envmaker/config"
}

# Expands only ~, $HOME and ${HOME}, alone or followed by a slash; REPLY.
dotfiles_edit_expand_home() {
  emulate -L zsh
  local value="$1"
  case "$value" in
    '~'|'$HOME'|'${HOME}') REPLY="$HOME" ;;
    '~/'*) REPLY="$HOME/${value#'~/'}" ;;
    '$HOME/'*) REPLY="$HOME/${value#'$HOME/'}" ;;
    '${HOME}/'*) REPLY="$HOME/${value#'${HOME}/'}" ;;
    *) REPLY="$value" ;;
  esac
}

# dotfiles_edit_path_missing NAME
# Returns 0 when NAME does not exist, not even as a dangling symlink, because
# it is missing: its nearest existing ancestor is no directory, or one that
# can be searched. Returns 1 when NAME exists, or when that ancestor is a
# directory without search permission, which hides whether NAME exists.
# Ancestors are taken lexically from NAME, made absolute with PWD.
dotfiles_edit_path_missing() {
  emulate -L zsh
  local name="$1"
  [[ ! -e "$name" && ! -L "$name" ]] || return 1
  [[ "$name" == /* ]] || name="$PWD/$name"
  while [[ "$name" != / ]]; do
    name="${name:h}"
    if [[ -e "$name" || -L "$name" ]]; then
      [[ ! -d "$name" || -x "$name" ]]
      return
    fi
  done
  return 0
}

# Reads the registry once per process. Returns 0 when it was parsed, 1 when
# it is invalid (reason in dotfiles_edit_registry_error), 2 when it does not
# exist. Sets dotfiles_edit_registry_{file,mode,ids,roots,legacy}; mode is
# stack or legacy. Stack roots are existing directories in the canonical form
# of dotfiles_edit_canonical_path. writer.default_source is kept unquoted in
# dotfiles_edit_registry_default, and the number of such lines in
# dotfiles_edit_registry_default_count; it is checked only when it is used
# (dotfiles_edit_default_source). envmaker ignores the key.
# A registry behind a directory without search permission is invalid, not
# absent, so the duplicate scan never drops its sources silently.
dotfiles_edit_load_registry() {
  emulate -L zsh
  setopt extended_glob
  if [[ -n "${dotfiles_edit_registry_status-}" ]]; then
    return "$dotfiles_edit_registry_status"
  fi
  local config line key value id root existing legacy_seen=0
  dotfiles_edit_registry_path
  config="$REPLY"
  typeset -g dotfiles_edit_registry_file="$config" dotfiles_edit_registry_mode=''
  typeset -g dotfiles_edit_registry_legacy='' dotfiles_edit_registry_error=''
  typeset -g dotfiles_edit_registry_default=''
  typeset -gi dotfiles_edit_registry_default_count=0
  typeset -ga dotfiles_edit_registry_ids dotfiles_edit_registry_roots
  dotfiles_edit_registry_ids=()
  dotfiles_edit_registry_roots=()
  typeset -g dotfiles_edit_registry_status=1
  if [[ ! -e "$config" && ! -L "$config" ]]; then
    if ! dotfiles_edit_path_missing "$config"; then
      dotfiles_edit_registry_error="cannot check source registry (a parent directory cannot be searched): $config"
      return 1
    fi
    dotfiles_edit_registry_status=2
    return 2
  fi
  if [[ ! -f "$config" || ! -r "$config" ]]; then
    dotfiles_edit_registry_error="source registry is not a readable file: $config"
    return 1
  fi
  local -a lines
  lines=()
  # The last line counts even without a final line break.
  while IFS= read -r line || [[ -n "$line" ]]; do
    lines+=("$line")
  done <"$config" || {
    dotfiles_edit_registry_error="cannot read source registry: $config"
    return 1
  }
  for line in "${lines[@]}"; do
    line="${${line##[[:space:]]#}%%[[:space:]]#}"
    [[ -n "$line" && "$line" != '#'* ]] || continue
    if [[ "$line" == *=* ]]; then
      key="${${${line%%=*}##[[:space:]]#}%%[[:space:]]#}"
      value="${${${line#*=}##[[:space:]]#}%%[[:space:]]#}"
      case "$key" in
        source.*)
          id="${key#source.}"
          if ! dotfiles_edit_valid_source_id "$id"; then
            dotfiles_edit_registry_error="invalid source ID in $config: $id"
            return 1
          fi
          root="$value"
          # Quoting is literal pairing only; no escaping or shell evaluation.
          if [[ "$root" == [\"\']* ]]; then
            if (( ${#root} >= 2 )) && [[ "${root[1]}" == "${root[-1]}" ]]; then
              root="${root[2,-2]}"
            else
              dotfiles_edit_registry_error="unmatched source path quote for $id in $config"
              return 1
            fi
          fi
          if [[ -z "$root" ]]; then
            dotfiles_edit_registry_error="empty source path for $id in $config"
            return 1
          fi
          dotfiles_edit_expand_home "$root"
          root="$REPLY"
          if ! dotfiles_edit_canonical_path -d "$root"; then
            dotfiles_edit_registry_error="source directory not found ($id): $root"
            [[ ! -d "$root" ]] \
              || dotfiles_edit_registry_error="source directory cannot be entered ($id): $root"
            return 1
          fi
          root="$REPLY"
          for existing in "${dotfiles_edit_registry_ids[@]}"; do
            if [[ "$existing" == "$id" ]]; then
              dotfiles_edit_registry_error="duplicate source ID in $config: $id"
              return 1
            fi
          done
          for existing in "${dotfiles_edit_registry_roots[@]}"; do
            if [[ "$existing" -ef "$root" ]]; then
              dotfiles_edit_registry_error="repeated physical source root ($id): $root"
              return 1
            fi
          done
          dotfiles_edit_registry_ids+=("$id")
          dotfiles_edit_registry_roots+=("$root")
          ;;
        writer.default_source)
          dotfiles_edit_unquote "$value"
          dotfiles_edit_registry_default="$REPLY"
          (( ++dotfiles_edit_registry_default_count ))
          ;;
        dotfiles_dir|dotfile_dir)
          if (( ! legacy_seen )); then
            dotfiles_edit_unquote "$value"
            dotfiles_edit_registry_legacy="$REPLY"
          fi
          legacy_seen=1
          ;;
      esac
    else
      if (( ! legacy_seen )); then
        dotfiles_edit_unquote "$line"
        dotfiles_edit_registry_legacy="$REPLY"
      fi
      legacy_seen=1
    fi
  done
  if (( ${#dotfiles_edit_registry_ids} )); then
    if (( legacy_seen )); then
      dotfiles_edit_registry_error="cannot mix dotfiles_dir and source entries in $config"
      return 1
    fi
    dotfiles_edit_registry_mode=stack
  elif (( legacy_seen )); then
    dotfiles_edit_registry_mode=legacy
  else
    dotfiles_edit_registry_error="no source registered in $config"
    return 1
  fi
  dotfiles_edit_registry_status=0
}

# dotfiles_edit_lexical_directory NAME
# Sets REPLY to the path that Bash `cd -L -- NAME` tries first: NAME made
# absolute with the logical working directory, then reduced left to right.
# An empty or `.` component is dropped, `..` drops the component before it
# (none at the root), and every other component must make the path so far an
# existing directory. Returns 1 when one does not: Bash has no such path then
# and changes to NAME as the kernel resolves it.
dotfiles_edit_lexical_directory() {
  emulate -L zsh
  local name="$1" working="$PWD" part
  local -a parts
  if [[ "$name" != /* ]]; then
    # PWD is the logical directory only while it names the current one.
    if [[ "$working" != /* || ! "$working" -ef . ]]; then
      dotfiles_edit_physical_directory . || return 1
      working="$REPLY"
    fi
    name="$working/$name"
  fi
  for part in "${(@s:/:)name}"; do
    case "$part" in
      ''|.) ;;
      ..) (( ! ${#parts} )) || parts[-1]=() ;;
      *)
        parts+=("$part")
        [[ -d "/${(j:/:)parts}" ]] || return 1 ;;
    esac
  done
  REPLY="/${(j:/:)parts}"
}

# dotfiles_edit_physical_directory DIRECTORY
# Changes to DIRECTORY in a subshell, as the kernel resolves it, and sets REPLY
# to the working directory the kernel then reports (`pwd -P`). Returns 1 when
# the change fails (not a directory, no search permission, a symlink loop, a
# name that is too long) or the reported path is not that directory.
dotfiles_edit_physical_directory() {
  emulate -L zsh
  local directory="$1" resolved
  # A leading ./ keeps -, +N and -N from naming a directory-stack entry.
  [[ "$directory" == /* ]] || directory="./$directory"
  # The x keeps a line break at the end of the path from being stripped.
  resolved="$(
    cdpath=()
    builtin cd -q -P -- "$directory" >/dev/null 2>&1 && builtin pwd -P && print -n x
  )" || return 1
  resolved="${resolved%$'\n'x}"
  [[ "$resolved" == /* && "$resolved" -ef "$directory" ]] || return 1
  REPLY="$resolved"
}

# dotfiles_edit_canonical_path -d|-f NAME
# Sets REPLY to the canonical path of directory (-d) or regular file (-f)
# NAME, or returns 1. A directory follows dft_add_source step by step:
#   1. NAME must be an existing directory by kernel resolution (`[[ -d ]]`);
#   2. `cd -- NAME` must succeed. Bash `cd -L` changes to the lexical path
#      (dotfiles_edit_lexical_directory) when it has one and can enter it,
#      otherwise to NAME as the kernel resolves it;
#   3. the result is `pwd -P` there.
# The change is a real `cd`, so missing search permission, a symlink loop and
# an over-long name fail here as they do there. Two differences: a directory
# named `-` is refused, because Bash `cd -- -` changes to OLDPWD, not to it
# (write ./-); and a leading // that Bash keeps in its result is one slash
# here, as the kernel reports the same directory.
# A file is a regular file by kernel resolution; its directory is resolved
# as above, and a symlink in the last component is then followed. The result
# is a physical directory plus a name that is not a symlink.
# Shared by every registry root, layer and file.
dotfiles_edit_canonical_path() {
  emulate -L zsh
  local kind="$1" name="${2-}" directory base='' candidate file linked
  local -a candidates
  case "$kind" in
    -d|-f) ;;
    *) die "internal error: dotfiles_edit_canonical_path kind $kind" ;;
  esac
  [[ -n "$name" ]] || return 1
  if [[ "$kind" == -d ]]; then
    [[ "$name" != - && -d "$name" ]] || return 1
    directory="$name"
  else
    [[ -f "$name" ]] || return 1
    directory="${name:h}" base="${name:t}"
  fi
  candidates=()
  if dotfiles_edit_lexical_directory "$directory"; then
    candidates+=("$REPLY")
  fi
  candidates+=("$directory")
  for candidate in "${candidates[@]}"; do
    dotfiles_edit_physical_directory "$candidate" || continue
    [[ "$kind" == -f ]] || return 0
    file="${REPLY%/}/$base"
    [[ -f "$file" ]] || continue
    if [[ -L "$file" ]]; then
      # Follow the link, then take its directory from the kernel again.
      linked="${file:P}"
      dotfiles_edit_physical_directory "${linked:h}" || return 1
      linked="${REPLY%/}/${linked:t}"
      [[ -f "$linked" && ! -L "$linked" && "$linked" -ef "$file" ]] || return 1
      file="$linked"
    fi
    REPLY="$file"
    return 0
  done
  return 1
}

# Sets REPLY to $1 without one matching pair of outer quotes (dft_unquote).
dotfiles_edit_unquote() {
  emulate -L zsh
  REPLY="$1"
  if (( ${#REPLY} >= 2 )) && [[ "${REPLY[1]}" == [\"\'] && "${REPLY[1]}" == "${REPLY[-1]}" ]]; then
    REPLY="${REPLY[2,-2]}"
  fi
}

# Sets REPLY to the canonical registered root of source ID, or dies.
dotfiles_edit_source_root() {
  emulate -L zsh
  local id="$1" index
  dotfiles_edit_valid_source_id "$id" || die "invalid source ID: $id"
  dotfiles_edit_load_registry
  case $? in
    0) ;;
    2) die "--source requires a source registry: $dotfiles_edit_registry_file not found" ;;
    *) die "$dotfiles_edit_registry_error" ;;
  esac
  [[ "$dotfiles_edit_registry_mode" == stack ]] \
    || die "--source requires stack configuration (source.<id> entries) in $dotfiles_edit_registry_file"
  index="${dotfiles_edit_registry_ids[(Ie)$id]}"
  (( index )) || die "unknown destination source: $id"
  REPLY="${dotfiles_edit_registry_roots[$index]}"
}

# Sets the caller's dotfiles_edit_scan_roots to every registered root:
# all stack roots, or the home-expanded legacy root. Empty without a registry.
# An invalid registry, a missing legacy root or a root that cannot be listed
# dies, so a duplicate scan never silently skips a source. The last check is
# stricter than envmaker, which accepts a root it can enter but not read.
dotfiles_edit_registered_roots() {
  emulate -L zsh
  local reason root
  local invalid='source registry is invalid; the duplicate check cannot cover all sources'
  dotfiles_edit_scan_roots=()
  dotfiles_edit_load_registry
  case $? in
    0) ;;
    2) return 0 ;;
    *) die "$invalid: $dotfiles_edit_registry_error" ;;
  esac
  if [[ "$dotfiles_edit_registry_mode" == stack ]]; then
    dotfiles_edit_scan_roots=("${dotfiles_edit_registry_roots[@]}")
  else
    dotfiles_edit_expand_home "$dotfiles_edit_registry_legacy"
    reason="legacy source directory not found: $REPLY"
    [[ ! -d "$REPLY" ]] || reason="legacy source directory cannot be entered: $REPLY"
    [[ -n "$REPLY" ]] || reason="legacy source path is empty in $dotfiles_edit_registry_file"
    dotfiles_edit_canonical_path -d "$REPLY" || die "$invalid: $reason"
    dotfiles_edit_scan_roots=("$REPLY")
  fi
  for root in "${dotfiles_edit_scan_roots[@]}"; do
    [[ -r "$root" ]] || die "$invalid: source directory is not readable: $root"
  done
}

# Sets REPLY to the source ID that writer.default_source names, or dies.
# A missing registry, or a missing or blank value, refuses as without the
# key. A repeated key, a value in a legacy registry, an invalid ID and an
# unknown ID fail; nothing falls back to another root.
dotfiles_edit_default_source() {
  emulate -L zsh
  local refusal='specify --layer-root, --source or --file' value index
  dotfiles_edit_load_registry
  case $? in
    0) ;;
    2) die "$refusal (or set writer.default_source=ID in $dotfiles_edit_registry_file)" ;;
    *) die "$refusal; writer.default_source cannot be read: $dotfiles_edit_registry_error" ;;
  esac
  (( dotfiles_edit_registry_default_count <= 1 )) \
    || die "writer.default_source is set more than once in $dotfiles_edit_registry_file"
  value="$dotfiles_edit_registry_default"
  [[ "$value" == *[^[:space:]]* ]] \
    || die "$refusal (or set writer.default_source=ID in $dotfiles_edit_registry_file)"
  [[ "$dotfiles_edit_registry_mode" == stack ]] \
    || die "writer.default_source requires stack configuration (source.<id> entries) in $dotfiles_edit_registry_file"
  dotfiles_edit_valid_source_id "$value" \
    || die "invalid writer.default_source in $dotfiles_edit_registry_file: $value"
  index="${dotfiles_edit_registry_ids[(Ie)$value]}"
  (( index )) \
    || die "writer.default_source names an unknown source: $value (registered: ${(j:, :)dotfiles_edit_registry_ids})"
  REPLY="$value"
}

# The marker file at the root of a standalone public clone. The export
# writes it from export/public/dotfiles-public-export.
dotfiles_edit_public_marker='.dotfiles-public-export'
# The export inventory, relative to the root of the checkout that holds it.
dotfiles_edit_inventory='docs/plans/public_release_inventory.json'
# The splitter tracks this file at the root of each shared checkout.
dotfiles_edit_split_provenance='docs/plans/layer_split_provenance.json'

# dotfiles_edit_classify FILE
# Sets REPLY to exported, shared, private or unclassified for FILE, and
# dotfiles_edit_class_basis to the metadata that decided it:
#   1. The public-export marker in the directory of FILE or in any directory
#      above it, up to /, makes FILE exported. A marker wins over every
#      inventory, so metadata nested inside a public clone cannot hide it.
#   2. Otherwise the checkout that owns FILE decides: the nearest directory
#      above FILE that holds .git, which must also be the top level that Git
#      reports when git is installed. Without one, FILE is unclassified.
#   3. Only the export inventory at the root of that checkout counts. Its
#      exact files row for the path of FILE relative to that root decides:
#      layer generic is exported. A tracked split provenance file marks all
#      other files in the checkout as shared. Otherwise stack.layer decides
#      on four-layer rows; legacy personal and excluded rows are private.
#      Without a row or tracked provenance, FILE is unclassified.
#   4. A private FILE with more than one hard link is unclassified: its
#      other names may be exported, and they cannot be found.
# An inventory that cannot be read, is no regular file, or has a malformed
# or repeated row dies.
dotfiles_edit_classify() {
  emulate -L zsh
  zmodload -F zsh/stat b:zstat 2>/dev/null || die 'the zsh/stat module is required'
  local file="$1" dir="${1:h}" base marker inventory relative answer root='' git_root
  local provenance split=false
  local -A info
  typeset -g dotfiles_edit_class_basis=''
  while :; do
    base="${dir%/}"
    marker="$base/$dotfiles_edit_public_marker"
    if [[ -e "$marker" || -L "$marker" ]]; then
      dotfiles_edit_class_basis="public-export marker $marker"
      REPLY=exported
      return 0
    fi
    [[ -n "$root" || ( ! -e "$base/.git" && ! -L "$base/.git" ) ]] || root="${base:-/}"
    [[ -n "$base" ]] || break
    dir="${dir:h}"
  done
  REPLY=unclassified
  if [[ -z "$root" ]]; then
    dotfiles_edit_class_basis="it is in no Git checkout, and no $dotfiles_edit_public_marker marker covers it"
    return 0
  fi
  if (( $+commands[git] )); then
    git_root="$(command git --no-optional-locks -C "${file:h}" rev-parse --show-toplevel 2>/dev/null)" \
      || git_root=''
    if [[ -z "$git_root" || ! "$git_root" -ef "$root" ]]; then
      dotfiles_edit_class_basis="Git does not report $root as the top level of its checkout"
      return 0
    fi
  fi
  inventory="${root%/}/$dotfiles_edit_inventory"
  provenance="${root%/}/$dotfiles_edit_split_provenance"
  if [[ -e "$provenance" || -L "$provenance" ]]; then
    (( $+commands[git] )) || die "cannot classify $file: git is required to check $provenance"
    if command git --no-optional-locks -C "$root" --literal-pathspecs ls-files \
      --error-unmatch -- "$dotfiles_edit_split_provenance" >/dev/null 2>&1; then
      split=true
    elif (( $? != 1 )); then
      die "cannot classify $file: cannot check whether $provenance is tracked"
    fi
  fi
  if [[ ! -e "$inventory" && ! -L "$inventory" ]]; then
    if [[ "$split" == true ]]; then
      dotfiles_edit_class_basis="tracked split provenance $provenance"
      REPLY=shared
      return 0
    fi
    dotfiles_edit_class_basis="its checkout $root has no $dotfiles_edit_inventory, and no $dotfiles_edit_public_marker marker covers it"
    return 0
  fi
  [[ -f "$inventory" && ! -L "$inventory" && -r "$inventory" ]] \
    || die "cannot classify $file: export inventory is not a readable regular file: $inventory"
  (( $+commands[jq] )) \
    || die "cannot classify $file: jq is required to read $inventory"
  relative="${file#"${root%/}/"}"
  answer="$(command jq -r --arg p "$relative" --argjson split "$split" '
    if (.files | type) != "array" then "invalid"
    else [.files[] | select(type == "object" and .source == $p)]
      | if length > 1 then "repeated"
        elif .[0].layer == "generic" then "exported"
        elif $split then "shared"
        elif length == 0 then "unclassified"
        elif .[0].layer == "personal" or .[0].layer == "excluded" then
          .[0].stack | if type != "object" or .layer == "private" then "private"
          else "shared" end
        else "invalid" end
    end' "$inventory" </dev/null 2>/dev/null)" \
    || die "cannot classify $file: $inventory is not valid JSON"
  case "$answer" in
    shared)
      if [[ "$split" == true ]]; then
        dotfiles_edit_class_basis="tracked split provenance $provenance"
      else
        dotfiles_edit_class_basis="$inventory classifies $relative as shared"
      fi ;;
    exported|private)
      dotfiles_edit_class_basis="$inventory classifies $relative as $answer" ;;
    unclassified)
      dotfiles_edit_class_basis="$inventory has no row for $relative" ;;
    repeated) die "cannot classify $file: $inventory has more than one row for $relative" ;;
    *) die "cannot classify $file: $inventory has no valid row for $relative" ;;
  esac
  if [[ "$answer" == private ]]; then
    zstat -L -H info -- "$file" 2>/dev/null || die "cannot classify $file: it cannot be examined"
    if (( info[nlink] > 1 )); then
      dotfiles_edit_class_basis="$inventory classifies $relative as private, but it has ${info[nlink]} hard links whose other names cannot be classified"
      answer=unclassified
    fi
  fi
  REPLY="$answer"
}

# Sets REPLY to DEVICE:INODE of NAME itself (lstat), or returns 1.
dotfiles_edit_identity_of() {
  emulate -L zsh
  zmodload -F zsh/stat b:zstat 2>/dev/null || die 'the zsh/stat module is required'
  local -A info
  zstat -L -H info -- "$1" 2>/dev/null || return 1
  REPLY="${info[device]}:${info[inode]}"
}

# Sets REPLY to the identities (dotfiles_edit_identity_of) of the absolute
# NAME and of every directory above it up to /, or returns 1.
dotfiles_edit_path_identity() {
  emulate -L zsh
  local name="$1"
  local -a ids
  while :; do
    dotfiles_edit_identity_of "$name" || return 1
    ids+=("$name=$REPLY")
    [[ "$name" != / ]] || break
    name="${name:h}"
  done
  REPLY="${(pj:\0:)ids}"
}

# dotfiles_edit_guard IMPLICIT PUBLIC
# Records the identity of the selected file and of every directory above it,
# and its class, then enforces the public guard: a private file is always
# allowed; any other file needs an explicit destination
# (IMPLICIT 0) and --public.
dotfiles_edit_guard() {
  emulate -L zsh
  local implicit="$1" public="$2" file="$dotfiles_edit_file" refusal guidance=''
  dotfiles_edit_identity_of "$file" || die "file not found: $file"
  typeset -g dotfiles_edit_selected="$file" dotfiles_edit_identity="$REPLY"
  dotfiles_edit_path_identity "$file" || die "file not found: $file"
  typeset -g dotfiles_edit_path_ids="$REPLY"
  dotfiles_edit_classify "$file"
  typeset -g dotfiles_edit_class="$REPLY"
  case "$dotfiles_edit_class" in
    private) return 0 ;;
    exported) refusal='is exported to the public repository' ;;
    shared) refusal='is in a shared layer' ;;
    *) refusal='is not known to be private' ;;
  esac
  if (( implicit )); then
    if [[ "$dotfiles_edit_class" == shared ]] ||
       (( dotfiles_edit_registry_ids[(Ie)private] || dotfiles_edit_registry_ids[(Ie)site] )); then
      guidance=' Set writer.default_source=private on a four-layer stack.'
    fi
    die "the default destination $refusal: $file ($dotfiles_edit_class_basis); name it with --layer-root, --source or --file and add --public to write there.$guidance"
  fi
  (( public )) && return 0
  if [[ "$dotfiles_edit_class" == unclassified ]]; then
    die "cannot tell whether $file is published ($dotfiles_edit_class_basis); add --public to write there"
  fi
  die "$file $refusal ($dotfiles_edit_class_basis); add --public to write there"
}

# dotfiles_edit_confirm_target [FD]
# Dies unless the class of the selected file is unchanged, the selected path
# still resolves to itself (no directory above it was replaced by a symlink
# or moved), the file and every directory above it are still the same
# (device and inode), and FILE as prepared for Git still names it. With FD,
# the open descriptor must be that file too. Runs in every mode, before a
# preview and around the append.
# The classification runs first because it starts git and jq; the identity
# checks after it use only zsh builtins (and a forked subshell for cd), so no
# external program runs between the last check and the caller's write.
dotfiles_edit_confirm_target() {
  emulate -L zsh
  local fd="${1-}" file="$dotfiles_edit_selected" changed
  changed="destination changed after it was selected; nothing was written: $file"
  [[ -n "$file" && -n "$dotfiles_edit_identity" && -n "$dotfiles_edit_path_ids" ]] \
    || die 'internal error: no destination was selected'
  [[ "$dotfiles_edit_file" == "$file" && -f "$file" && ! -L "$file" ]] || die "$changed"
  dotfiles_edit_classify "$file"
  [[ "$REPLY" == "$dotfiles_edit_class" ]] \
    || die "destination class changed from $dotfiles_edit_class to $REPLY after it was selected; nothing was written: $file"
  # Nothing below may start an external program.
  dotfiles_edit_canonical_path -f "$file" || die "$changed"
  [[ "$REPLY" == "$file" ]] || die "$changed"
  dotfiles_edit_path_identity "$file" || die "$changed"
  [[ "$REPLY" == "$dotfiles_edit_path_ids" ]] || die "$changed"
  if [[ -n "$fd" ]]; then
    local -A info
    zstat -H info -f "$fd" 2>/dev/null || die "$changed"
    [[ "${info[device]}:${info[inode]}" == "$dotfiles_edit_identity" ]] || die "$changed"
  fi
}

# dotfiles_edit_append TEXT
# Appends TEXT to the selected file after dotfiles_edit_confirm_target, through
# a descriptor opened without following a symlink or creating a file. The
# whole check runs again with the open descriptor, so the path that was
# opened still resolves, component by component, to the selected file.
dotfiles_edit_append() {
  emulate -L zsh
  local text="$1" fd
  zmodload -F zsh/system b:sysopen 2>/dev/null || die 'the zsh/system module is required'
  dotfiles_edit_confirm_target
  sysopen -a -w -o nofollow -u fd -- "$dotfiles_edit_selected" 2>/dev/null \
    || die "cannot open the destination for appending; nothing was written: $dotfiles_edit_selected"
  dotfiles_edit_confirm_target "$fd"
  print -rn -- "$text" >&$fd || die "appending to $dotfiles_edit_selected failed"
  exec {fd}>&-
}

# dotfiles_edit_select_file LAYER FILE RELATIVE [SOURCE KIND [PUBLIC]]
# Selects the target from --layer-root LAYER, --file FILE or --source SOURCE;
# without any of them, from the writer.default_source registry entry as if
# it were SOURCE. RELATIVE is the standard include under a layer. With SOURCE
# and no FILE, prefer the renamed private include in a legacy personal root,
# then ROOT/${RELATIVE:h}/zz-SOURCE-KIND.sh and ROOT/RELATIVE.
# Then dotfiles_edit_guard checks the final file.
# Sets dotfiles_edit_file (canonical) and dotfiles_edit_layer (the canonical
# selected root, or empty for FILE alone).
dotfiles_edit_select_file() {
  emulate -L zsh
  local layer="$1" file="$2" relative="$3" source_id="${4-}" kind="${5-}" public="${6:-0}"
  local resolved_layer='' owning_root candidate implicit=0
  if [[ -z "$layer" && -z "$file" && -z "$source_id" ]]; then
    dotfiles_edit_default_source
    source_id="$REPLY" implicit=1
  fi
  [[ -z "$layer" || -z "$source_id" ]] \
    || die '--source cannot be combined with --layer-root'
  if [[ -n "$source_id" ]]; then
    [[ -n "$kind" ]] || die 'internal error: no include kind for --source'
    dotfiles_edit_source_root "$source_id"
    resolved_layer="$REPLY"
    if [[ -z "$file" ]]; then
      local -a candidates
      candidates=()
      if [[ "$source_id" == personal ]]; then
        candidates+=("$resolved_layer/${relative:h}/zz-private-$kind.sh")
      fi
      candidates+=("$resolved_layer/${relative:h}/zz-$source_id-$kind.sh" "$resolved_layer/$relative")
      for candidate in "${candidates[@]}"; do
        if [[ -f "$candidate" ]]; then
          file="$candidate"
          break
        fi
      done
      if [[ -z "$file" ]]; then
        local guidance=''
        if (( implicit && (dotfiles_edit_registry_ids[(Ie)private] || dotfiles_edit_registry_ids[(Ie)site]) )); then
          guidance=' Set writer.default_source=private on a four-layer stack.'
        fi
        die "source $source_id has no include: neither ${(j: nor :)candidates} exists; create one or pass --file.$guidance"
      fi
    fi
  elif [[ -n "$layer" ]]; then
    dotfiles_edit_canonical_path -d "$layer" || die 'layer root must be an existing directory'
    resolved_layer="$REPLY"
    [[ -n "$file" ]] || file="$resolved_layer/$relative"
  fi
  dotfiles_edit_canonical_path -f "$file" || die "file not found: $file"
  dotfiles_edit_file="$REPLY"
  # The duplicate and syntax checks read FILE; unread, they would pass.
  [[ -r "$dotfiles_edit_file" ]] || die "file is not readable: $file"
  dotfiles_edit_layer="$resolved_layer"
  if [[ -n "$resolved_layer" ]]; then
    [[ "$dotfiles_edit_file" == "$resolved_layer/"* ]] \
      || die 'FILE resolves outside the selected layer root'
    if (( $+commands[git] )) &&
       owning_root="$(git --no-optional-locks -C "${dotfiles_edit_file:h}" rev-parse --show-toplevel 2>/dev/null)"; then
      [[ "${owning_root:A}" == "$resolved_layer" ]] \
        || die 'FILE belongs to a different Git repository than the selected layer root'
    fi
  fi
  dotfiles_edit_guard "$implicit" "$public"
}

# Read-only Git preflight. --no-optional-locks keeps git status from
# refreshing the index, so a refused or previewed run leaves it byte for byte
# unchanged.
dotfiles_edit_prepare_git() {
  (( $+commands[git] )) || die 'git is required; use --no-git to append only'
  local git=(git --no-optional-locks)
  dotfiles_edit_file="${1:A}"
  dotfiles_edit_root="$("${git[@]}" -C "${dotfiles_edit_file:h}" rev-parse --show-toplevel)" \
    || die 'FILE must be in a Git working tree; use --no-git to append only'
  dotfiles_edit_relative="${dotfiles_edit_file#"$dotfiles_edit_root/"}"
  "${git[@]}" -C "$dotfiles_edit_root" --literal-pathspecs ls-files --error-unmatch -- "$dotfiles_edit_relative" >/dev/null 2>&1 \
    || die 'FILE must be tracked; use --no-git to append only'
  local git_state
  git_state="$("${git[@]}" -C "$dotfiles_edit_root" --literal-pathspecs status --porcelain -- "$dotfiles_edit_relative")" \
    || die 'cannot check FILE for existing changes'
  [[ -z "$git_state" ]] \
    || die 'FILE has existing changes; commit them first or use --no-git'
  dotfiles_edit_branch="$("${git[@]}" -C "$dotfiles_edit_root" symbolic-ref --quiet --short HEAD)" \
    || die 'cannot push from a detached HEAD; use --no-git to append only'
  dotfiles_edit_remote="$("${git[@]}" -C "$dotfiles_edit_root" config --get "branch.$dotfiles_edit_branch.pushRemote")" \
    || dotfiles_edit_remote="$("${git[@]}" -C "$dotfiles_edit_root" config --get remote.pushDefault)" \
    || dotfiles_edit_remote="$("${git[@]}" -C "$dotfiles_edit_root" config --get "branch.$dotfiles_edit_branch.remote")" \
    || dotfiles_edit_remote=origin
  [[ "$dotfiles_edit_remote" != . ]] \
    || die 'push remote is local (.); configure a push remote or use --no-git'
  "${git[@]}" -C "$dotfiles_edit_root" remote get-url --push --all "$dotfiles_edit_remote" >/dev/null \
    || die 'no push remote configured; use --no-git to append only'
}

dotfiles_edit_preview_git() {
  print -r -- "Would stage and commit $dotfiles_edit_relative, then push $dotfiles_edit_branch to $dotfiles_edit_remote."
}

dotfiles_edit_publish() {
  local message="$1" noun="$2"
  git -C "$dotfiles_edit_root" --literal-pathspecs add -- "$dotfiles_edit_relative" \
    || die "$noun appended, but staging failed; changes were kept"
  git -C "$dotfiles_edit_root" --literal-pathspecs commit --only -m "$message" -- "$dotfiles_edit_relative" \
    || die "$noun appended, but commit failed; changes were kept"
  git -C "$dotfiles_edit_root" push "$dotfiles_edit_remote" "HEAD:refs/heads/$dotfiles_edit_branch" \
    || die "$noun committed, but push failed; retry the push after resolving the error"
}
