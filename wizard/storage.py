"""Safe on-disk writes: backups, secrets file, and verified zshrc saves."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from wizard.paths import WizardPaths
from wizard.zshrc.locate import ZshrcLocation
from wizard.zshrc.masking import mask_text

_SECRETS_HEADER = "# Managed by ZSH Terminal Setup Wizard. Do not share this file."
_TS_FMT = "%Y%m%d-%H%M%S-%f"
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Exactly the line form write_secrets produces. Anything else in the file is
# the user's own and is kept verbatim.
_EXPORT_RE = re.compile(r'^export ([A-Za-z_][A-Za-z0-9_]*)="((?:[^"\\$`]|\\[\\"$`])*)"$')
_ENC = "utf-8"
_ERR = "surrogateescape"


class StaleFileError(Exception):
    """The file changed on disk since it was read."""


class VerifyError(Exception):
    def __init__(self, stderr: str) -> None:
        super().__init__(stderr)
        self.stderr = stderr


@dataclass
class SaveResult:
    backup_id: Optional[str]
    verified: bool
    warning: Optional[str]


@dataclass
class BackupInfo:
    id: str
    label: str
    created: datetime


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(dest: Path, data: bytes, mode: int) -> None:
    """Write data to a 0o600 temp file beside dest, then replace dest."""
    fd, tmp = tempfile.mkstemp(dir=str(dest.parent), prefix=".zw-", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def create_backup(paths: WizardPaths, src: Path, label: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "-", label) or "backup"
    data = src.read_bytes()
    paths.backups.mkdir(parents=True, exist_ok=True)
    dest = paths.backups / f"{datetime.now().strftime(_TS_FMT)}-{safe}"
    fd = os.open(str(dest), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return dest


def list_backups(paths: WizardPaths) -> List[BackupInfo]:
    out: List[BackupInfo] = []
    if not paths.backups.is_dir():
        return out
    for p in paths.backups.iterdir():
        parts = p.name.split("-", 3)
        if len(parts) != 4:
            continue
        try:
            created = datetime.strptime("-".join(parts[:3]), _TS_FMT)
        except ValueError:
            continue
        out.append(BackupInfo(id=p.name, label=parts[3], created=created))
    out.sort(key=lambda b: b.id, reverse=True)
    return out


SECRETS_LABEL = "secrets"


class SecretsBackupError(ValueError):
    """A backup of the secrets file can only go back to the secrets file."""


def is_secrets_backup(backup_id: str) -> bool:
    return backup_id.endswith("-" + SECRETS_LABEL)


def restore_backup(paths: WizardPaths, backup_id: str, target: Path) -> Optional[Path]:
    if not backup_id or "/" in backup_id or "\\" in backup_id or ".." in backup_id:
        raise ValueError(f"invalid backup id: {backup_id!r}")
    src = paths.backups / backup_id
    # Exact-name match: on case-insensitive filesystems a case variant would
    # open the same file while dodging the secrets-backup check below.
    try:
        known = os.listdir(paths.backups)
    except FileNotFoundError:
        known = []
    if backup_id not in known or not src.is_file():
        raise FileNotFoundError(f"no such backup: {backup_id}")
    if is_secrets_backup(backup_id) and Path(os.path.realpath(target)) != Path(
        os.path.realpath(paths.secrets_file)
    ):
        raise SecretsBackupError(backup_id)
    data = src.read_bytes()
    real = Path(os.path.realpath(target))
    if real.exists():
        new_backup: Optional[Path] = create_backup(paths, real, "pre-restore")
        mode = real.stat().st_mode & 0o777
    else:
        new_backup = None
        mode = 0o644
        real.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(real, data, mode)
    return new_backup


def _unescape(v: str) -> str:
    return re.sub(r"\\(.)", r"\1", v)


def _escape(v: str) -> str:
    for ch in ("\\", '"', "$", "`"):
        v = v.replace(ch, "\\" + ch)
    return v


def _secret_lines(paths: WizardPaths) -> Optional[List[str]]:
    """Lines of the secrets file (without the "\n"), or None if it doesn't exist."""
    if not paths.secrets_file.exists():
        return None
    text = paths.secrets_file.read_bytes().decode(_ENC, errors=_ERR)
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _managed(line: str) -> Optional[Tuple[str, str]]:
    """(name, value) if this is a line the wizard manages, else None."""
    m = _EXPORT_RE.match(line[:-1] if line.endswith("\r") else line)
    return (m.group(1), _unescape(m.group(2))) if m else None


def _read_secrets(paths: WizardPaths) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in _secret_lines(paths) or []:
        got = _managed(line)
        if got:
            out[got[0]] = got[1]
    return out


def read_secret_names(paths: WizardPaths) -> List[str]:
    return list(_read_secrets(paths))


def secret_changes(paths: WizardPaths, updates: Dict[str, Optional[str]]) -> List[Dict[str, str]]:
    """What write_secrets would do, without values: [{"name", "action": "set"|"delete"}].

    Deleting a name the file doesn't manage is not a change and is left out.
    """
    present = set(read_secret_names(paths))
    out: List[Dict[str, str]] = []
    for name, value in updates.items():
        if value is not None:
            out.append({"name": name, "action": "set"})
        elif name in present:
            out.append({"name": name, "action": "delete"})
    return out


def write_secrets(paths: WizardPaths, updates: Dict[str, Optional[str]]) -> None:
    """Set / delete the wizard's `export NAME="..."` lines; every other line stays as is."""
    for name, value in updates.items():
        if not _NAME_RE.fullmatch(name):
            raise ValueError(f"invalid secret name: {name!r}")
        if value is not None and ("\x00" in value or "".join(value.splitlines()) != value):
            raise ValueError(f"invalid secret value for {name}")
    existing = _secret_lines(paths)
    lines = [_SECRETS_HEADER] if existing is None else existing
    out: List[str] = []
    done = set()
    for line in lines:
        got = _managed(line)
        if got is None or got[0] not in updates:
            out.append(line)
            continue
        name = got[0]
        value = updates[name]
        if value is None or name in done:
            continue  # deleted, or a duplicate of a line already rewritten
        cr = "\r" if line.endswith("\r") else ""
        out.append(f'export {name}="{_escape(value)}"{cr}')
        done.add(name)
    for name, value in updates.items():
        if value is not None and name not in done:
            out.append(f'export {name}="{_escape(value)}"')
    paths.config.mkdir(parents=True, exist_ok=True)
    data = ("\n".join(out) + "\n").encode(_ENC, errors=_ERR)
    _atomic_write(paths.secrets_file, data, 0o600)


def snapshot_secrets(paths: WizardPaths) -> Optional[bytes]:
    """Current secrets file bytes, or None if there is no secrets file."""
    f = paths.secrets_file
    return f.read_bytes() if f.exists() else None


def restore_secrets(paths: WizardPaths, snapshot: Optional[bytes]) -> None:
    """Put the secrets file back exactly as snapshot_secrets saw it (perms 600)."""
    if snapshot is None:
        try:
            paths.secrets_file.unlink()
        except FileNotFoundError:
            pass
    else:
        paths.config.mkdir(parents=True, exist_ok=True)
        _atomic_write(paths.secrets_file, snapshot, 0o600)


_TIMED_OUT = "zsh syntax check timed out"


def default_zsh_check(path: Path) -> Tuple[bool, str]:
    try:
        r = subprocess.run(["zsh", "-n", str(path)], capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        return False, _TIMED_OUT
    return r.returncode == 0, r.stderr.decode("utf-8", errors="replace")


def safe_save(
    loc: ZshrcLocation,
    new_data: bytes,
    expected_hash: str,
    paths: WizardPaths,
    zsh_check: Callable[[Path], Tuple[bool, str]],
) -> SaveResult:
    real = loc.real_path
    existed = real.exists()
    current = real.read_bytes() if existed else b""
    if file_hash(current) != expected_hash:
        raise StaleFileError("file changed on disk since it was read")

    backup: Optional[Path] = create_backup(paths, real, "pre-save") if existed else None
    mode = (real.stat().st_mode & 0o777) if existed else 0o644
    real.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(real, new_data, mode)

    try:
        ok, stderr = zsh_check(real)
    except FileNotFoundError:
        return SaveResult(
            backup_id=backup.name if backup else None,
            verified=False,
            warning="zsh not installed — syntax not checked",
        )
    except subprocess.TimeoutExpired:
        _rollback(real, current, existed, mode)
        raise VerifyError(_TIMED_OUT)
    except BaseException:
        _rollback(real, current, existed, mode)
        raise
    if not ok:
        _rollback(real, current, existed, mode)
        raise VerifyError(mask_text(stderr))
    return SaveResult(backup_id=backup.name if backup else None, verified=True, warning=None)


def _rollback(real: Path, original: bytes, existed: bool, mode: int) -> None:
    if existed:
        _atomic_write(real, original, mode)
    else:
        try:
            real.unlink()
        except FileNotFoundError:
            pass
