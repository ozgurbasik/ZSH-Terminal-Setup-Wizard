#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found."
  if [ "$(uname -s)" = "Darwin" ]; then
    echo "Install it on macOS with: xcode-select --install"
  fi
  echo "On Debian/Ubuntu/WSL install it with: sudo apt install python3 python3-venv"
  exit 1
fi

ver="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
major="${ver%%.*}"
minor="${ver#*.}"
if [ "$major" -lt 3 ] || { [ "$major" -eq 3 ] && [ "$minor" -lt 9 ]; }; then
  echo "Python 3.9 or newer is required (found $ver)."
  exit 1
fi

if [ -e .venv ] && { [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import sys' >/dev/null 2>&1; }; then
  echo "Rebuilding the Python environment (.venv)..."
  rm -rf .venv
fi

if [ ! -d .venv ]; then
  venv_err=""
  if ! venv_err="$(python3 -m venv .venv 2>&1)"; then
    rm -rf .venv
    if ! command -v apt-get >/dev/null 2>&1; then
      echo "Python's venv module isn't working. Reinstall Python 3 (macOS: xcode-select --install or brew install python) and run start.sh again."
      if [ -n "$venv_err" ]; then
        echo "The error was:"
        echo "$venv_err"
      fi
      exit 1
    fi
    echo "Python's venv module is missing. Install it with: sudo apt install python3-venv"
    printf "Run it now? [y/N] "
    answer=""
    read -r answer || answer=""
    case "$answer" in
      y|Y)
        if ! { sudo apt update && sudo apt install -y python3-venv; }; then
          echo "Installing python3-venv failed. Run: sudo apt update && sudo apt install python3-venv"
          exit 1
        fi
        python3 -m venv .venv || { echo "Creating the virtual environment failed."; exit 1; }
        ;;
      *)
        exit 1
        ;;
    esac
  fi
fi

if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  echo "Installing dependencies..."
  if ! .venv/bin/python -m pip install -q -r requirements.txt; then
    echo "Installing dependencies failed. Check your internet connection (or proxy) and run start.sh again."
    exit 1
  fi
  touch .venv/.installed
fi

exec .venv/bin/python -m wizard "$@"
