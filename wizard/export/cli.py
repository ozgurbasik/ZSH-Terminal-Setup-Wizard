"""Terminal output and prompts shared by setup.sh and `python -m wizard unpack` (stdlib only)."""

from __future__ import annotations

import getpass
from pathlib import Path
from typing import Dict, List, Mapping


def has_tty() -> bool:
    try:
        with open("/dev/tty"):
            return True
    except OSError:
        return False


def print_plan(plan: Mapping[str, object], replace: bool = False) -> None:
    where = str(plan["zshrc"]).replace(str(Path.home()), "~", 1)
    print(f"Config ({where}{'' if plan['exists'] else ', will be created'}):")
    lines: List[str] = list(plan["lines"]) + list(plan["files"])  # type: ignore[arg-type]
    if plan["secrets_needed"]:
        lines.append("secrets to enter (you can skip): " + ", ".join(plan["secrets_needed"]))  # type: ignore[arg-type]
    for ln in lines or ["nothing to change"]:
        print("  " + ln)
    if plan["kept"]:
        print("  kept (already here, not in the setup): " + "; ".join(plan["kept"])  # type: ignore[arg-type]
              + ("" if replace else "  [--replace removes them]"))
    for w in plan["warnings"]:  # type: ignore[union-attr]
        print("  note: " + str(w))


def ask_secrets(names: List[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not names:
        return out
    if not has_tty():
        print("Secrets skipped (no terminal): " + ", ".join(names))
        return out
    print("\nSecrets: type each one (it isn't shown), or press Enter to skip.")
    for n in names:
        try:
            v = getpass.getpass(f"  {n}: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if v and "\n" not in v:
            out[n] = v
    return out


def print_report(res: Mapping[str, object]) -> None:
    print("\nSummary:")
    for r in res["report"]:  # type: ignore[union-attr]
        print("  " + str(r))
