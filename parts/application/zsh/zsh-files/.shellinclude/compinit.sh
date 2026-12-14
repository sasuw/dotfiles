# Initialize completion once per shell, from trusted directories only.
#
# Every start runs compaudit and removes from $fpath each directory that it
# reports, or whose parent directory it reports: another account could change
# the completions in there. On macOS this affects Homebrew's
# /usr/local/share/zsh/site-functions, which belongs to the installing user, so
# root and every other account lack those completions. The shell never asks
# about them. Plain compinit would ask, and without a terminal it would give
# the shell no completion at all.
#
# The helpers compaudit, compinit and compdump are only loaded from files that
# nobody but root and the current user can change. zsh's compinit and compdump
# end by looking the helpers up in $fpath again, so the checked ones are
# restored afterwards, for later snippets and for manual use. As in zsh, the
# modes of single completion files are not checked.
#
# The last line of ~/.zcompdump lists what was skipped when the dump was built.
# For 24 hours, the dump is loaded without rescanning $fpath (compinit -C,
# ~15 ms), unless compaudit now reports anything that is not in that line. That
# covers a dump without the line, which another program wrote. In every other
# case the old dump is not read: completion is set up from $fpath, and a new
# dump replaces the old one. If that is not possible, for example in a
# read-only home directory, completion still works, but every start rescans.
#
# Completions installed or trusted again in the meantime appear after those 24
# hours, or at once after `rm ~/.zcompdump` and a new shell.
#
# Pass compinit flags separately: it stops parsing at a combined "-CD".
#
# `tail -n 1 ~/.zcompdump` shows what was skipped. Running compaudit in the
# started shell does not, because $fpath no longer has these directories.
() {
  setopt local_options extended_glob

  if (( ${+functions[compdef]} ))
  then
    return 0
  fi

  local zcompdump="${ZDOTDIR:-$HOME}/.zcompdump"
  local audit audit_rc=0 dir name last_line='' new_dump
  local -a insecure skipped unexpected trusted
  local -A helpers

  # Autoload function $1 from the first of the given directories where nobody else
  # can change it, and remember the file in $helpers.
  _compinit_load_helper() {
    local name=$1 dir
    local -a files safe_files
    shift
    for dir in "$@"
    do
      [[ $dir == /* && -r $dir/$name ]] || continue
      # Autoload prefers the compiled .zwc files.
      files=($dir ${dir:h} $dir.zwc $dir/$name $dir/$name.zwc)
      safe_files=(${^files}(N-u0f:go-w:,-u${EUID}f:go-w:))
      files=(${^files}(N))
      if (( $#files == $#safe_files ))
      then
        helpers[$name]=$dir/$name
        # An earlier autoload of this name keeps its own $fpath lookup. This one
        # keeps the absolute path, also when the name is autoloaded again.
        (( ! ${+functions[$name]} )) || unfunction $name
        autoload -Uz $dir/$name
        return
      fi
    done
    print -u2 -r -- "compinit.sh: no trusted $name found, completion is not initialized"
    return 1
  }

  {
    # The system directories help when zsh's own directory is not trusted, as
    # with a Homebrew zsh that another account installed.
    _compinit_load_helper compaudit $fpath \
      /usr/share/zsh/functions/Completion /usr/share/zsh/*/functions(N) || return 1

    # compaudit returns 1 with a heading and one path per line when it reports
    # something. Without the heading, the audit itself failed.
    audit=$(compaudit 2>&1) || audit_rc=$?
    if (( audit_rc ))
    then
      if [[ $audit != *'There are insecure '* ]]
      then
        print -u2 -r -- "compinit.sh: compaudit failed, completion is not initialized: $audit"
        return 1
      fi
      insecure=(${${(f)audit}:#There are insecure *})
    fi

    # compinit -i alone keeps a directory when only its parent is insecure.
    for dir in $fpath
    do
      if (( ! ${insecure[(Ie)$dir]} && ! ${insecure[(Ie)${dir:h}]} ))
      then
        trusted+=("$dir")
      fi
    done
    fpath=($trusted)
    _compinit_load_helper compinit $fpath || return 1
    _compinit_load_helper compdump $fpath || return 1

    if [[ -r $zcompdump ]]
    then
      last_line=$(<"$zcompdump")
      last_line=${last_line##*$'\n'}
    fi
    skipped=(${(Q)${(z)last_line#\#compaudit:}})
    unexpected=(${insecure:|skipped})
    if (( ! $#unexpected )) && [[ -r $zcompdump && -n ${zcompdump}(#qN.mh-24) ]]
    then
      compinit -C -d "$zcompdump"
      return
    fi

    # With -D, compinit reads no dump and writes none. The new dump gets its
    # audit line before it replaces the old one.
    new_dump="$zcompdump.new.$$"
    compinit -i -d "$new_dump" -D || return
    if compdump && [[ -s $new_dump ]] &&
      print -r -- "#compaudit: ${(j: :)${(@q+)insecure}}" >>"$new_dump"
    then
      command mv -f -- "$new_dump" "$zcompdump"
    else
      command rm -f -- "$new_dump"
    fi
    typeset -g _comp_dumpfile="$zcompdump"
  } always {
    for name in ${(k)helpers}
    do
      (( ! ${+functions[$name]} )) || unfunction $name
      autoload -Uz ${helpers[$name]}
    done
    unfunction _compinit_load_helper
  }
}
