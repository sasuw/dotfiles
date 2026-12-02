# Initialize completion once per shell.
#
# Within 24 hours of the last full check, load ~/.zcompdump without checks
# (compinit -C, ~15 ms). Otherwise run the checked compinit: it runs compaudit,
# rescans $fpath when the number of completion files changed, and rewrites the
# dump. The touch restarts the 24-hour window when the dump was still valid.
#
# Completions installed in the meantime appear after that window, or at once
# after `rm ~/.zcompdump` and a new shell.
#
# Pass compinit flags separately: it stops parsing at a combined "-CD".
#
# For root, the checked compinit adds -i: it skips directories and files that
# compaudit reports as insecure instead of prompting. On macOS, Homebrew's
# /usr/local/share/zsh/site-functions belongs to the installing user, so every
# root shell (`sudo -i`) would otherwise ask "Ignore insecure directories".
# Root then simply lacks those completions; it never loads them.
() {
  setopt local_options extended_glob

  if (( ${+functions[compdef]} ))
  then
    return 0
  fi

  local zcompdump="${ZDOTDIR:-$HOME}/.zcompdump"
  local -a compinit_flags=()

  if (( EUID == 0 ))
  then
    compinit_flags=(-i)
  fi

  autoload -Uz compinit

  if [[ -n ${zcompdump}(#qN.mh-24) ]]
  then
    compinit -C -d "$zcompdump"
  else
    compinit "${compinit_flags[@]}" -d "$zcompdump" && touch "$zcompdump"
  fi
}
