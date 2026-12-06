#!/usr/bin/env bash
# unpack.sh: apply a .zwpkg setup package to this machine (shows the changes first).
# Needs only Python 3.9+ (standard library); the web UI doesn't have to be running.
# Usage: ./unpack.sh FILE [--dry-run] [--yes] [--replace] [--no-install] [--with-my-plugins]
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
command -v python3 >/dev/null 2>&1 || { echo "Python 3 is needed (macOS: xcode-select --install; Debian/Ubuntu: sudo apt install python3)."; exit 1; }
PYTHONPATH="$DIR${PYTHONPATH:+:$PYTHONPATH}" exec python3 -c 'import sys; from wizard.export.commands import main; sys.exit(main(sys.argv[1:]))' unpack "$@"
