# Shared Bash/zsh initialization. Optional private policy precedes the neutral
# fallback; explicit nonempty caller overrides always win.
dotfiles_init_root() {
  local caller_root="${DOTFILE_DIR:-}"
  local root_include="$HOME/.shellinclude/00-private-root.sh"
  # Rule callers supply their own checkout; interactive startups keep the
  # neutral home default. A nonempty caller override always wins.
  if [ -z "${DOTFILE_DIR:-}" ] && [ -n "${1:-}" ]; then
    DOTFILE_DIR=$(CDPATH='' cd -- "$1" && pwd -P) || return
  fi
  # Older personal repositories can still ship the original root include.
  [ -r "$root_include" ] || root_include="$HOME/.shellinclude/00-personal-root.sh"
  # shellcheck source=/dev/null
  [ ! -r "$HOME/.shellinclude/00-private-values.sh" ] || . "$HOME/.shellinclude/00-private-values.sh"
  # shellcheck source=/dev/null
  [ ! -r "$root_include" ] || . "$root_include"
  [ -z "$caller_root" ] || DOTFILE_DIR=$caller_root
  DOTFILE_DIR="${DOTFILE_DIR:-$HOME/dotfiles}"
  export DOTFILE_DIR
}

dotfiles_source_layer_env() {
  local include
  # shellcheck source=/dev/null
  for include in "$HOME/.shellinclude/01-personal-env.sh" \
    "$HOME/.shellinclude/01-site-env.sh" "$HOME/.shellinclude/01-private-env.sh"; do
    [ ! -r "$include" ] || . "$include"
  done
}

# Used by the later interactive glob to avoid running early includes twice.
dotfiles_is_early_include() {
  case "$1" in
    "$HOME"/.shellinclude/00-private-values.sh|"$HOME"/.shellinclude/00-private-root.sh|\
    "$HOME"/.shellinclude/00-personal-root.sh|"$HOME"/.shellinclude/01-personal-env.sh|\
    "$HOME"/.shellinclude/01-site-env.sh|"$HOME"/.shellinclude/01-private-env.sh) return 0 ;;
    *) return 1 ;;
  esac
}
