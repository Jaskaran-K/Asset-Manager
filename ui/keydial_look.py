"""KeyDial's Look window (Settings > Look...): its theme, as cards like Asset Manager's Settings >
Appearance. "Same as Asset Manager" follows Asset Manager's choice; the built-in themes; and your own,
made in Asset Manager's Theme Studio (.amtheme files, shared with Asset Manager: ui.user_themes).
KeyDial uses a theme's colours (its background texture stays Asset Manager's). A theme shows at once.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from ui import theme_pack, user_themes
from ui.controls import ghost_button, section_heading
from ui.theme_swatches import theme_swatch
from ui.themes import THEMES, apply_theme

SAME = ""  # (the "Same as Asset Manager" card's value)
COLUMNS = 4


def asset_manager_theme() -> str:
    from core.settings import get_theme

    theme = get_theme()
    return theme if theme in THEMES else "dark"


def keydial_theme(settings: dict) -> str:
    """The theme KeyDial shows: its own choice, or Asset Manager's."""
    chosen = settings.get("theme")
    return chosen if chosen in THEMES else asset_manager_theme()


def apply_keydial_theme(settings: dict, app: Optional[QApplication] = None) -> None:
    apply_theme(keydial_theme(settings), app or QApplication.instance(), thumbnails=False)


def theme_studio_command() -> Optional[list[str]]:
    """How to open Asset Manager's Theme Studio from here: the installed Asset Manager beside KeyDial
    ({app}\\KeyDial\\KeyDial.exe -> {app}\\AssetManager.exe), or the source's main.py. None if neither is found."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve().parent.parent / "AssetManager.exe"
        return [str(exe), "--theme-studio"] if exe.is_file() else None
    main = Path(__file__).resolve().parents[1] / "main.py"
    return [sys.executable, str(main), "--theme-studio"] if main.is_file() else None


class LookDialog(QDialog):
    def __init__(self, service, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("KeyDial's Look")
        self.setMinimumWidth(780)
        column = QVBoxLayout(self)
        column.setContentsMargins(24, 20, 24, 18)
        column.setSpacing(8)
        title = QLabel("KeyDial's Look", self)
        title.setObjectName("dialogTitle")
        column.addWidget(title)
        hint = QLabel("Themes show at once, so you can try them.", self)
        hint.setObjectName("pageHint")
        column.addWidget(hint)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.cards: dict[str, QPushButton] = {}
        column.addWidget(section_heading("Theme", self))
        self.builtin_grid = QGridLayout()
        self.builtin_grid.setSpacing(10)
        column.addLayout(self.builtin_grid)
        column.addWidget(section_heading("Your themes (made in the Theme Studio)", self))
        self.user_grid = QGridLayout()
        self.user_grid.setSpacing(10)
        column.addLayout(self.user_grid)
        column.addWidget(_note("Your themes are shared with Asset Manager (Settings > Appearance). KeyDial uses their "
                               "colours; a background texture shows in Asset Manager.", self))
        footer = QHBoxLayout()
        self.studio_button = ghost_button("palette", "Open Asset Manager's Theme Studio to make a theme: save it, then "
                                          "Add a Theme File here", "Make a Theme in the Theme Studio...", parent=self)
        self.studio_button.clicked.connect(self.open_theme_studio)
        self.studio_button.setEnabled(theme_studio_command() is not None)
        footer.addWidget(self.studio_button)
        self.remove_button = ghost_button("close", "Remove the picked theme added from a file (its file stays where it "
                                          "was)", "Remove", parent=self)
        self.remove_button.clicked.connect(self.remove_picked)
        footer.addWidget(self.remove_button)
        footer.addStretch(1)
        done = ghost_button("check", "Close (the theme picked is kept)", "Done", parent=self)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        column.addLayout(footer)
        self._build_cards()

    # -- the cards -------------------------------------------------------------------------------
    def _card(self, value: str, label: str, look: str, tip: str) -> QPushButton:
        card = QPushButton(label, self)
        card.setObjectName("themeCard")
        card.setCheckable(True)
        card.setToolTip(tip)
        card.setIcon(QIcon(theme_swatch(look, 96, 56)))
        card.setIconSize(QSize(96, 56))
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setProperty("theme", value)
        card.clicked.connect(self._on_card)
        self.group.addButton(card)
        self.cards[value] = card
        return card

    def _build_cards(self) -> None:
        for card in list(self.cards.values()):
            self.group.removeButton(card)
        self.cards.clear()
        for grid in (self.builtin_grid, self.user_grid):
            while grid.count():
                widget = grid.takeAt(0).widget()
                if widget is not None:
                    widget.hide()  # (gone at once: deleteLater only frees it later)
                    widget.deleteLater()
        same_look = asset_manager_theme()
        builtin = [(SAME, f"Same as Asset Manager ({THEMES[same_look]['label']})", same_look,
                    "Follow Asset Manager's theme (Settings > Appearance there)")]
        builtin += [(tid, tokens["label"], tid, f"Use {tokens['label']}") for tid, tokens in THEMES.items()
                    if not user_themes.is_user(tid)]
        for n, (value, label, look, tip) in enumerate(builtin):
            self.builtin_grid.addWidget(self._card(value, label, look, tip), n // COLUMNS, n % COLUMNS)
        users = [(tid, THEMES[tid]["label"]) for tid in user_themes.user_ids()]
        for n, (tid, label) in enumerate(users):
            self.user_grid.addWidget(self._card(tid, label, tid, f"Use {label} (from a Theme Studio file)"),
                                     n // COLUMNS, n % COLUMNS)
        add = QPushButton("Add a Theme File...", self)
        add.setObjectName("themeCard")
        add.setToolTip("Add a theme made in the Theme Studio (a .amtheme file)")
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.setMinimumHeight(80)
        add.clicked.connect(self._add_file)
        n = len(users)
        self.user_grid.addWidget(add, n // COLUMNS, n % COLUMNS)
        for grid in (self.builtin_grid, self.user_grid):
            for c in range(COLUMNS):
                grid.setColumnStretch(c, 1)
        current = self.service.settings.get("theme") or SAME
        (self.cards.get(current) or self.cards[SAME]).setChecked(True)
        self.remove_button.setEnabled(user_themes.is_user(current))

    # -- picking -----------------------------------------------------------------------------------
    def _on_card(self) -> None:
        self.pick(self.sender().property("theme"))

    def pick(self, value: str) -> None:
        """Use a theme now ("" : the same as Asset Manager)."""
        self.service.set_setting("theme", value or None)
        if value in self.cards:
            self.cards[value].setChecked(True)
        apply_keydial_theme(self.service.settings)
        self.remove_button.setEnabled(user_themes.is_user(value))
        parent = self.parent()
        if parent is not None and hasattr(parent, "theme_changed"):
            parent.theme_changed()

    def _add_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Add a Theme File", "", "Theme files (*.amtheme)")
        if path:
            self.add_file(Path(path))

    def add_file(self, path: Path) -> Optional[str]:
        try:
            tid, notes = user_themes.add_file(path, colours_only=True)
        except theme_pack.ThemePackError as exc:
            QMessageBox.warning(self, "Add a Theme File", f"That theme couldn't be added: {exc}")
            return None
        self._build_cards()
        self.pick(tid)
        if notes:
            QMessageBox.information(self, "Add a Theme File", "\n".join(notes))
        return tid

    @Slot()
    def remove_picked(self) -> None:
        tid = self.service.settings.get("theme")
        if not user_themes.is_user(tid):
            return
        answer = QMessageBox.question(self, "Remove Theme", f"Remove the theme {THEMES[tid]['label']}? It goes from "
                                      "Asset Manager too (the file it was added from stays where it is).")
        if answer != QMessageBox.StandardButton.Yes:
            return
        user_themes.remove(tid)
        self.pick(SAME)
        self._build_cards()

    @Slot()
    def open_theme_studio(self) -> None:
        command = theme_studio_command()
        if command is None:
            return
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            subprocess.Popen(command, cwd=os.path.dirname(command[-2] if len(command) > 2 else command[0]),
                             close_fds=True, creationflags=flags)
        except OSError as exc:
            QMessageBox.warning(self, "Theme Studio", f"The Theme Studio couldn't be opened: {exc}")


def _note(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName("pageHint")
    label.setWordWrap(True)
    return label
