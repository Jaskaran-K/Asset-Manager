"""Themes added from Theme Studio files (.amtheme), for Asset Manager and KeyDial alike.

They're kept in one folder both apps read (%LOCALAPPDATA%\\AssetManager\\themes), so a theme added in
either shows in both. Each becomes a theme like the built-in ones (ui.themes.THEMES), with the id
"user:<its name>"; Asset Manager also uses its background (KeyDial, its colours only: reading a
background needs numpy, which KeyDial's build leaves out).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional

from ui import theme_pack
from ui.themes import THEME_BACKGROUNDS, THEMES

PREFIX = "user:"
THEMES_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "AssetManager" / "themes"
_files: dict[str, Path] = {}  # (theme id -> its file)


def is_user(theme_id: Optional[str]) -> bool:
    return bool(theme_id) and theme_id.startswith(PREFIX)


def tiles_dir() -> Path:
    return THEMES_DIR / "tiles"


def _register(pack: theme_pack.ThemePack, path: Path) -> str:
    theme_id = PREFIX + path.stem
    THEMES[theme_id] = pack.full_tokens()
    if pack.background.get("kind", "none") != "none":
        THEME_BACKGROUNDS[theme_id] = (dict(pack.background), tiles_dir())
    else:
        THEME_BACKGROUNDS.pop(theme_id, None)
    _files[theme_id] = path
    return theme_id


def forget_all() -> None:
    """Take every user theme out of the list (tests; and before reading the folder again)."""
    for theme_id in [t for t in THEMES if is_user(t)]:
        THEMES.pop(theme_id, None)
        THEME_BACKGROUNDS.pop(theme_id, None)
    _files.clear()


def load_all(colours_only: bool = False) -> list[str]:
    """Read every theme file in the folder into the theme list. Returns their ids (damaged files are skipped)."""
    forget_all()
    ids = []
    if not THEMES_DIR.is_dir():
        return ids
    for path in sorted(THEMES_DIR.glob(f"*{theme_pack.SUFFIX}")):
        try:
            pack, _notes = theme_pack.load(path, colours_only=colours_only)
        except theme_pack.ThemePackError:
            continue
        ids.append(_register(pack, path))
    return ids


def add_file(source: Path, colours_only: bool = False) -> tuple[str, list[str]]:
    """Copy a Theme Studio file into the folder and add its theme. Returns (its id, notes on anything left out).
    Raises theme_pack.ThemePackError if it isn't a theme file."""
    source = Path(source)
    pack, notes = theme_pack.load(source, colours_only=colours_only)
    THEMES_DIR.mkdir(parents=True, exist_ok=True)
    stem = theme_pack.theme_id_for(pack.name)
    target = THEMES_DIR / f"{stem}{theme_pack.SUFFIX}"
    n = 2
    while target.exists() and target.resolve() != source.resolve():
        try:
            if target.read_bytes() == source.read_bytes():
                break  # (the same file, added again)
        except OSError:
            pass
        target = THEMES_DIR / f"{stem}_{n}{theme_pack.SUFFIX}"
        n += 1
    if target.resolve() != source.resolve():
        shutil.copy2(source, target)
    return _register(pack, target), notes


def remove(theme_id: str) -> None:
    """Delete a user theme's file (from the folder: the file it was added from stays) and take it out."""
    path = _files.pop(theme_id, None)
    THEMES.pop(theme_id, None)
    THEME_BACKGROUNDS.pop(theme_id, None)
    if path is not None:
        try:
            path.unlink()
        except OSError:
            pass


def user_ids() -> list[str]:
    return [t for t in THEMES if is_user(t)]
