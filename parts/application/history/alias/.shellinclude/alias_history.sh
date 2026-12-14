#!/usr/bin/env zsh

# _h0g_fit_line LINE COLUMNS MARKER: store LINE in REPLY, cut to COLUMNS display
# columns including MARKER when it is wider.
# zsh counts an emoji presentation selector (U+FE0F) as no column, but terminals
# may show the character before it two columns wide. Terminals also differ on
# joined emoji and skin tones. Count the wider form.
_h0g_fit_line() {
  local line="$1" marker="$3" char
  local -i columns=$2 limit=$(( $2 - ${#marker} ))
  local -i i code width used=0 cut=0 base_width=0 join_next=0 linker flag=0

  REPLY="$line"
  if [[ "$line" != *[^[:ascii:]]* ]]; then
    (( ${#line} > columns )) && REPLY="${line[1,limit]}$marker"
    return 0
  fi

  for (( i = 1; i <= ${#line}; i++ )); do
    char="${line[i]}"
    code=$(( #char ))
    width=${(m)#char}
    # Unicode 17 Indic_Conjunct_Break=Linker (DerivedCoreProperties.txt).
    # Keep a linker and subsequent combining marks with the next consonant.
    case "$char" in
      $'\u094d'|$'\u09cd'|$'\u0acd'|$'\u0b4d'|$'\u0c4d'|$'\u0d4d'|\
      $'\u1039'|$'\u17d2'|$'\u1a60'|$'\u1b44'|$'\u1bab'|$'\ua9c0'|$'\uaaf6'|\
      $'\U10a3f'|$'\U11133'|$'\U113d0'|$'\U1193e'|$'\U11a47'|$'\U11a99'|$'\U11f42')
        linker=1
        ;;
      *) linker=0 ;;
    esac
    if (( code == 0xFE0F )); then
      width=$(( base_width == 1 ))
      base_width=2
    elif (( width == 0 || join_next || linker || (code >= 0x1F3FB && code <= 0x1F3FF) )); then
      : # Combining mark, joined emoji, skin tone or conjunct: keep together.
    elif (( flag && code >= 0x1F1E6 && code <= 0x1F1FF )); then
      flag=0 # Second half of a flag: same cluster.
    else
      (( used <= limit )) && cut=$(( i - 1 ))
      base_width=$width
      flag=$(( code >= 0x1F1E6 && code <= 0x1F1FF ))
    fi
    if (( linker || code == 0x200D )); then
      join_next=1
    elif (( width > 0 )); then
      join_next=0
    fi
    used=$(( used + width ))
    if (( used > columns )); then
      REPLY="${line[1,cut]}$marker"
      return 0
    fi
  done
}

### Search history, when multiple terms given they are combined with AND
# Usage: h0g_and [-f|--full] [-b|--begin STRING] [--] [term ...]
# On a terminal, lines wider than the terminal are cut and end in " (...)".
# -f/--full shows complete lines. Redirections keep every line intact.
# -b/--begin keeps only commands that start with STRING. Like the terms, STRING
# is literal and ignores case.
# Use -- before a first search term that is itself an option.
h0g_and() {
  local full=0 begin=
  while (( $# )); do
    case "$1" in
      -f|--full) full=1; shift ;;
      -b|--begin)
        if (( $# < 2 )); then
          print -ru2 -- "hgg: $1 requires a string"
          return 2
        fi
        begin="$2"
        shift 2
        ;;
      --) shift; break ;;
      *) break ;;
    esac
  done

  local out
  out=$(history 0 |
    rg -v 'h0g ' |
    rg -v 'hgg ' |
    rg '^[[:space:]]*[0-9]+[[:space:]]+') || return

  if [[ -n "$begin" ]]; then
    # Escape regex characters: rg cannot anchor a fixed string (-F).
    setopt local_options extended_glob
    local MATCH MBEGIN MEND special='[][\\.+*?()|{}^$]'
    begin="${begin//(#m)${~special}/\\$MATCH}"
    # history prints the event number, two spaces and the command.
    out=$(print -r -- "$out" | rg -i -- "^ *[0-9]+  $begin") || return
  fi

  local term
  for term in "$@"; do
    out=$(print -r -- "$out" | rg -iF -- "$term") || return
  done

  if (( full )) || [[ ! -t 1 ]]; then
    print -r -- "$out"
    return
  fi

  local marker=' (...)'
  if (( COLUMNS <= ${#marker} )); then
    print -r -- "$out"
    return
  fi

  local line REPLY
  for line in "${(@f)out}"; do
    _h0g_fit_line "$line" "$COLUMNS" "$marker"
    print -r -- "$REPLY"
  done
}

function h0g_or(){
    local grep_args=""
    for term in "$@"; do
        grep_args="$grep_args -e \"$term\""
    done
    history 0 | rg -v 'h0g ' | rg -v 'hgg ' | eval "rg -i '[0-9]{1,}[[:space:]]+.*?''$grep_args'"
}
#hgg: history grep (the extra g is there to avoid confusion with version management tool HG, aka. Mercury)
alias hgg='h0g_and' #with multiple params and is the default behaviour; hgg -f shows complete lines, hgg -b date finds commands starting with date
alias hggo='h0g_or'

#history cmd
#finds commands executed with a program. E.g. "hcmd git" lists "git show (...)", "git add ." etc.
function hcmd(){
    local progname="$1"
    history 0 | cut -d ' ' -f3- | grep -i "^${progname} " | sort | uniq
}

#history cmd, no arguments
function hcmdna(){
    local progname="$1"
    local amount_of_arguments="${2:-2}"
    hcmd "${progname}" | cut -d ' ' -f1-$amount_of_arguments | sort | uniq
}


alias h="history"

alias h0a="history 0"

alias h0t='history 0 | tail -n'

alias h9="history -9"

function hn(){
    local history_start_entry="$1"
    local history_amount_of_entries="${2:-30}"
    history $history_start_entry | head -n "$history_amount_of_entries"
}

function hnl(){
    local history_start_entry="$1"
    history $history_start_entry | less
}

#Finds commands executed containing somewhere the given string
function history_grep_cmd(){
    local cmd_name="${1}"
    history 0 | grep -E '^[0-9]{1,6}  '"${cmd_name}" | cut -d ' ' -f3- | sort | uniq
}

hist_context() {
  local term="$1"
  local ctx="${2:-2}"

  if [[ -z "$term" ]]; then
    echo "Usage: hist_context <search_term> [number_of_context_lines]"
    echo "Example: hist_context 'git commit' 3"
    return 1
  fi

  # Get numbered history and search it with context in a single stream.
  # Prefer ripgrep if available (faster), else fall back to grep.
  if command -v rg >/dev/null 2>&1; then
    fc -l 1 | rg -F -C "$ctx" -- "$term" \
      | awk -v pat="$term" '
          $0=="--" { print "    ..."; next }
          { if (index($0, pat)) printf ">>> %s <<<\n", $0; else printf "    %s\n", $0 }'
  else
    fc -l 1 | grep -F -C "$ctx" -- "$term" \
      | awk -v pat="$term" '
          $0=="--" { print "    ..."; next }
          { if (index($0, pat)) printf ">>> %s <<<\n", $0; else printf "    %s\n", $0 }'
  fi
}

alias hog='cat $HOME/.zsh_history_bak/zsh_history_2024_06_06.bak | cut -d ";" -f 2 | grep -i '
