#See https://www.gnupg.org/documentation/manuals/gnupg.pdf
# tty exits 1 when stdin has no terminal.
gpg_tty_rc=0
GPG_TTY="$(tty)" || gpg_tty_rc=$?
if [ "$gpg_tty_rc" -eq 0 ]; then
  export GPG_TTY
elif [ "$gpg_tty_rc" -eq 1 ]; then
  unset GPG_TTY
else
  unset GPG_TTY
  return "$gpg_tty_rc"
fi
unset gpg_tty_rc