from __future__ import annotations

import stat
from pathlib import Path

from wizard.paths import WizardPaths


def test_ensure_tree_creates_spec_layout(tmp_path):
    """Test that WizardPaths.ensure_tree creates the specified directory layout."""
    wizard_path = tmp_path / ".zsh-wizard"
    paths = WizardPaths(wizard_path)

    # Call ensure_tree
    paths.ensure_tree()

    # Verify all expected directories exist
    expected_dirs = [
        "art/gifs",
        "art/images",
        "art/text",
        "themes",
        "plugins/my",
        "plugins/community",
        "config",
        "scripts",
        "exports",
        "backups",
        "cache",
    ]

    for dir_path in expected_dirs:
        full_path = wizard_path / dir_path
        assert full_path.exists(), f"Directory {dir_path} not created"
        assert full_path.is_dir(), f"{dir_path} is not a directory"

    # Verify config and backups have chmod 0o700
    config_path = wizard_path / "config"
    backups_path = wizard_path / "backups"

    config_mode = stat.S_IMODE(config_path.stat().st_mode)
    backups_mode = stat.S_IMODE(backups_path.stat().st_mode)

    assert config_mode == 0o700, f"config mode is {oct(config_mode)}, expected 0o700"
    assert backups_mode == 0o700, f"backups mode is {oct(backups_mode)}, expected 0o700"

    # Verify calling twice doesn't raise
    paths.ensure_tree()
