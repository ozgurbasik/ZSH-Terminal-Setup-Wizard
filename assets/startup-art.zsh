# ZSH Terminal Setup Wizard: startup art.
# This file is managed by the wizard and replaced when you change settings there.
# Settings live in ~/.zsh-wizard/config/art.zsh.
[[ -o interactive ]] || return 0
[[ -r "$HOME/.zsh-wizard/config/art.zsh" ]] || return 0
source "$HOME/.zsh-wizard/config/art.zsh"
() {
  emulate -L zsh
  [[ $ZW_ART_WHEN == off ]] && return
  if [[ $ZW_ART_WHEN != always ]]; then
    # Not over SSH, and not inside editors' built-in terminals.
    [[ -n $SSH_CONNECTION || -n $SSH_TTY ]] && return
    [[ $TERM_PROGRAM == vscode || $TERMINAL_EMULATOR == JetBrains-JediTerm || -n $INSIDE_EMACS || -n $VIM || -n $NVIM ]] && return
  fi
  if [[ $ZW_ART_WHEN == login ]]; then
    # Only the first terminal after the computer starts.
    local boot marker="${TMPDIR:-/tmp}/zsh-wizard-art-$UID"
    boot=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || sysctl -n kern.boottime 2>/dev/null)
    [[ -r $marker && "$(<$marker)" == "$boot" ]] && return
    print -r -- "$boot" >| "$marker" 2>/dev/null
  fi
  local dir=gifs f=$ZW_ART_FILE
  [[ $ZW_ART_KIND == image ]] && dir=images
  [[ $ZW_ART_KIND == text ]] && dir=text
  if [[ $ZW_ART_RANDOM == 1 ]]; then
    local -a files
    files=("$HOME/.zsh-wizard/art/$dir"/*(N.))
    (( $#files )) && f=${files[RANDOM % $#files + 1]}
  fi
  [[ -r $f ]] || return
  if [[ $ZW_ART_KIND == text ]]; then
    cat -- "$f"
    return
  fi
  (( $+commands[chafa] )) || return
  local w=${ZW_ART_SIZE:-40}
  (( w <= 0 || w > COLUMNS )) && w=$COLUMNS
  local -a opts
  opts=(--size="${w}x$(( LINES > 6 ? LINES - 4 : LINES ))")
  if [[ $ZW_ART_KIND == gif ]]; then
    opts+=(--duration="${ZW_ART_DURATION:-3}")
  else
    opts+=(--animate=off)
  fi
  chafa "${opts[@]}" -- "$f" 2>/dev/null
}
