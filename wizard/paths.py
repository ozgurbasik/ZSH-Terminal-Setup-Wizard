from __future__ import annotations

import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class WizardPaths:
    """Manages the directory structure for the zsh wizard."""

    root: Path

    @property
    def art_gifs(self) -> Path:
        """Path to art/gifs directory."""
        return self.root / "art" / "gifs"

    @property
    def art_images(self) -> Path:
        """Path to art/images directory."""
        return self.root / "art" / "images"

    @property
    def art_text(self) -> Path:
        """Path to art/text directory."""
        return self.root / "art" / "text"

    @property
    def themes(self) -> Path:
        """Path to themes directory."""
        return self.root / "themes"

    @property
    def plugins_my(self) -> Path:
        """Path to plugins/my directory."""
        return self.root / "plugins" / "my"

    @property
    def plugins_community(self) -> Path:
        """Path to plugins/community directory."""
        return self.root / "plugins" / "community"

    @property
    def config(self) -> Path:
        """Path to config directory."""
        return self.root / "config"

    @property
    def choices_file(self) -> Path:
        """Path to config/choices.json file."""
        return self.config / "choices.json"

    @property
    def secrets_file(self) -> Path:
        """Path to config/secrets.zsh file."""
        return self.config / "secrets.zsh"

    @property
    def scripts(self) -> Path:
        """Path to scripts directory."""
        return self.root / "scripts"

    @property
    def exports(self) -> Path:
        """Path to exports directory."""
        return self.root / "exports"

    @property
    def backups(self) -> Path:
        """Path to backups directory."""
        return self.root / "backups"

    @property
    def cache(self) -> Path:
        """Path to cache directory."""
        return self.root / "cache"

    @classmethod
    def default(cls) -> WizardPaths:
        """Create a WizardPaths with the default root directory."""
        return cls(root=Path.home() / ".zsh-wizard")

    def ensure_tree(self) -> None:
        """Create all required directories and set permissions."""
        # Directories that need to be created
        dirs = [
            self.art_gifs,
            self.art_images,
            self.art_text,
            self.themes,
            self.plugins_my,
            self.plugins_community,
            self.config,
            self.scripts,
            self.exports,
            self.backups,
            self.cache,
        ]

        # Create all directories
        for dir_path in dirs:
            dir_path.mkdir(parents=True, exist_ok=True)

        # Set permissions for config and backups to 0o700
        self.config.chmod(0o700)
        self.backups.chmod(0o700)
