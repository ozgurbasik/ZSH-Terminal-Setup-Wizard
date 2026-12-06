"""Runs on the target machine, from inside setup.sh (standard library only).

    python3 -I apply.py <payload dir> plan  [--replace] [--abs-paths=comment|skip|add]
    python3 -I apply.py <payload dir> apply [--replace] [--abs-paths=comment|skip|add]

plan: prints how this machine differs from the manifest. apply: asks for the
secrets the setup needs, then makes the changes (see wizard/export/engine.py).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # -I leaves the script's folder off sys.path; add the payload only

from wizard.export.engine import Target  # noqa: E402
from wizard.export.cli import ask_secrets, print_plan, print_report  # noqa: E402
from wizard.zshrc.editor import ChangeError  # noqa: E402


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[2] not in ("plan", "apply"):
        print(__doc__)
        return 2
    manifest = json.loads((ROOT / "manifest.json").read_text("utf-8"))
    if manifest.get("format") != 1:
        print("This setup.sh was made by a newer version of the wizard.")
        return 1
    mode = next((a.split("=", 1)[1] for a in sys.argv[3:] if a.startswith("--abs-paths=")), "comment")
    t = Target(manifest, ROOT / "files", ROOT / "assets", replace="--replace" in sys.argv[3:], trust_scripts=True,
               abs_paths=mode if mode in ("comment", "skip", "add") else "comment")
    if sys.argv[2] == "plan":
        try:
            print_plan(t.plan())
        except ChangeError as e:
            print(f"Can't plan the .zshrc changes: {e}")
            return 1
        return 0
    res = t.apply(ask_secrets(t.secrets_needed()))
    print_report(res)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
