# Lines ending in "# nested" must never be reported as top level.
export BEFORE=1
if [ -d "$HOME/bin" ]; then # nested
  export PATH="$HOME/bin:$PATH" # nested
fi # nested
f() { alias x=y } # nested
g() { # nested
  alias z=w # nested
} # nested
case "$OSTYPE" in # nested
  darwin*) export A=1 ;; # nested
  *) export A=2 ;; # nested
esac # nested
cat <<EOF > /dev/null # nested
export IN_HEREDOC=1 # nested
alias in_heredoc=1 # nested
EOF
export LONG=a:\
b:c # nested
export MSG="first # nested
second # nested
third" # nested
plugins=(
  git # nested
  aws # nested
) # nested
export AFTER_NESTED=1
