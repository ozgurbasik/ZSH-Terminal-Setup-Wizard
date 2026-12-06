# Prompt and startup banner
eval "$(oh-my-posh init zsh --config $HOME/terminal_config/clean-detailed.omp.json)"
chafa --duration=3 $HOME/terminal_config/terminal_art/tornado.gif

# Path to your oh-my-zsh installation.
export ZSH="$HOME/.oh-my-zsh"

# ZSH_THEME="robbyrussell"

# Uncomment the following line to enable command auto-correction.
ENABLE_CORRECTION="true"

plugins=(git aws python node docker sudo extract autojump fzf command-not-found zsh-completions zsh-syntax-highlighting)

source $ZSH/oh-my-zsh.sh

# >>> conda initialize >>>
# !! Contents within this block are managed by 'conda init' !!
__conda_setup="$('$HOME/miniconda3/bin/conda' 'shell.zsh' 'hook' 2> /dev/null)"
if [ $? -eq 0 ]; then
    eval "$__conda_setup"
else
    if [ -f "$HOME/miniconda3/etc/profile.d/conda.sh" ]; then
        . "$HOME/miniconda3/etc/profile.d/conda.sh"
    else
        export PATH="$HOME/miniconda3/bin:$PATH"
    fi
fi
unset __conda_setup
# <<< conda initialize <<<

alias nano="/opt/homebrew/bin/nano"

export PATH="$PATH:$HOME/flutter/bin"
export PATH="$PATH:$HOME/Desktop/Graph Engine/Api"
export CLAUDE_CODE_USE_FOUNDRY="1"
export PATH="$HOME/.local/bin:$PATH"
export ANTHROPIC_FOUNDRY_BASE_URL=https://example.invalid/anthropic
