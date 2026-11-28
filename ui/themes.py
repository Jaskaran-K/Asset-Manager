"""UI themes: color tokens and the application-wide stylesheet built from them.

Each theme is a dict of tokens substituted into APP_QSS_TEMPLATE. apply_theme()
installs the stylesheet, a matching QPalette (for widgets the stylesheet doesn't
cover, like color pickers and message boxes) and the thumbnail card colors.

The 3D and texture viewports keep their dark canvas in every theme, as most DCC
tools do, so models and textures read the same regardless of UI theme.

A background texture (ui.backgrounds) can be tiled behind windows, dialogs and the
grid; the glass_* tokens color the frosted sidebar (ui.sidebar).
"""

from __future__ import annotations

import re
from pathlib import Path
from string import Template
from typing import Optional

from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPen
from PySide6.QtWidgets import QApplication, QToolTip



THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "label": "Dark Mode",
        "window_bg": "#17181e",
        "surface": "#21232c",
        "surface_alt": "#1e2029",
        "sidebar_bg": "#191a21",
        "grid_bg": "#121318",
        "border": "#2b2e3b",
        "text": "#e0e0e0",
        "text_strong": "#ffffff",
        "text_muted": "#9ca3af",
        "text_faint": "#6b7280",
        "button": "#343845",
        "button_border": "#4a5063",
        "button_hover": "#434859",
        "button_border_hover": "#5c647b",
        "button_pressed": "#2a2e3a",
        "button_disabled": "#262833",
        "input_bg": "#15161b",
        "input_border": "#363a48",
        "hover": "#252834",
        "accent": "#2563eb",
        "accent_border": "#3b82f6",
        "accent_hover": "#1d4ed8",
        "accent_soft": "#1e3a8a",
        "accent_text": "#60a5fa",
        "card": "#1c1e26",
        "card_border": "#292c39",
        "card_hover": "#242733",
        "card_hover_border": "#4b5563",
        "card_selected": "#1e3a8a",
        "card_selected_text": "#ffffff",
        "scroll_track": "#15161b",
        "scroll_handle": "#374151",
        "scroll_handle_hover": "#4b5563",
        "danger": "#ef4444",
        "warn_text": "#fca5a5", "warn_bg": "#3b1d22", "warn_border": "#7f1d1d",
        "note_text": "#fcd34d", "note_bg": "#33290f", "note_border": "#78590f",
        "info_text": "#93c5fd", "info_bg": "#172554", "info_border": "#1e40af",
        "thumb_card": "#1a1c24", "thumb_border": "#2e3240",
        "thumb_badge": "#12141a", "thumb_badge_text": "#ffffff",
        "glass_tint": "#b81a1b23", "glass_edge": "#24ffffff", "texture_ink": "#ffffff",
        "board_area": "#0fffffff",  # the Artbook's active area: a little lighter than the board
    },
    "light": {
        "label": "Light Mode",
        "window_bg": "#f3f4f6",
        "surface": "#ffffff",
        "surface_alt": "#f9fafb",
        "sidebar_bg": "#f9fafb",
        "grid_bg": "#eef0f3",
        "border": "#e5e7eb",
        "text": "#1f2937",
        "text_strong": "#111827",
        "text_muted": "#676d7b",  # (4.5:1 on every light background)
        "text_faint": "#858b96",  # (3:1 on the grid, for headings and hints)
        "button": "#ffffff",
        "button_border": "#d1d5db",
        "button_hover": "#f3f4f6",
        "button_border_hover": "#9ca3af",
        "button_pressed": "#e5e7eb",
        "button_disabled": "#f3f4f6",
        "input_bg": "#ffffff",
        "input_border": "#d1d5db",
        "hover": "#e5e7eb",
        "accent": "#2563eb",
        "accent_border": "#3b82f6",
        "accent_hover": "#1d4ed8",
        "accent_soft": "#dbeafe",
        "accent_text": "#2563eb",
        "card": "#ffffff",
        "card_border": "#e5e7eb",
        "card_hover": "#f9fafb",
        "card_hover_border": "#9ca3af",
        "card_selected": "#dbeafe",
        "card_selected_text": "#1e3a8a",
        "scroll_track": "#eef0f3",
        "scroll_handle": "#c4c8cf",
        "scroll_handle_hover": "#9ca3af",
        "danger": "#dc2626",
        "warn_text": "#991b1b", "warn_bg": "#fef2f2", "warn_border": "#fecaca",
        "note_text": "#92400e", "note_bg": "#fffbeb", "note_border": "#fde68a",
        "info_text": "#1e40af", "info_bg": "#eff6ff", "info_border": "#bfdbfe",
        "thumb_card": "#f3f4f6", "thumb_border": "#e5e7eb",
        "thumb_badge": "#ffffff", "thumb_badge_text": "#1f2937",
        "glass_tint": "#bcf9fafb", "glass_edge": "#1f000000", "texture_ink": "#1e293b",
        "board_area": "#bfffffff",
    },
    "sand": {  # (a warm light theme with an amber accent: dark text on its filled buttons, see on_accent)
        "label": "Sand",
        "window_bg": "#f4efe6",
        "surface": "#fbf8f2",
        "surface_alt": "#f7f2e9",
        "sidebar_bg": "#f7f2e9",
        "grid_bg": "#efe8dc",
        "border": "#e4dacb",
        "text": "#3b2f22",
        "text_strong": "#24190e",
        "text_muted": "#6e5f4c",
        "text_faint": "#8a7a66",
        "button": "#fbf8f2",
        "button_border": "#d9cdb9",
        "button_hover": "#f1e9dc",
        "button_border_hover": "#b8a78e",
        "button_pressed": "#e7dccb",
        "button_disabled": "#f1ebe1",
        "input_bg": "#fffdf9",
        "input_border": "#d9cdb9",
        "hover": "#ebe1d1",
        "accent": "#f5b13d",
        "accent_border": "#e09a20",
        "accent_hover": "#f0a325",
        "accent_soft": "#fbe6bd",
        "accent_text": "#a8630a",
        "card": "#fbf8f2",
        "card_border": "#e4dacb",
        "card_hover": "#f7f2e9",
        "card_hover_border": "#b8a78e",
        "card_selected": "#fbe6bd",
        "card_selected_text": "#6b3d05",
        "scroll_track": "#efe8dc",
        "scroll_handle": "#d2c5b0",
        "scroll_handle_hover": "#b8a78e",
        "danger": "#c2410c",
        "warn_text": "#9a2a0c", "warn_bg": "#fdf0ea", "warn_border": "#f6cdb9",
        "note_text": "#8a4b06", "note_bg": "#fdf5e3", "note_border": "#f3d99b",
        "info_text": "#1e4f8a", "info_bg": "#eef4fb", "info_border": "#c3d7ef",
        "thumb_card": "#f1ebe1", "thumb_border": "#e4dacb",
        "thumb_badge": "#fffdf9", "thumb_badge_text": "#3b2f22",
        "glass_tint": "#bcf7f2e9", "glass_edge": "#1f000000", "texture_ink": "#3b2f22",
        "board_area": "#bffffdf9",
    },
    "dark_purple": {
        "label": "Dark Purple",
        "window_bg": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #241338, stop:0.55 #160d26, stop:1 #0c0716)",
        "surface": "rgba(36, 22, 60, 0.92)",
        "surface_alt": "rgba(30, 18, 50, 0.92)",
        "sidebar_bg": "rgba(20, 11, 36, 0.55)",
        "grid_bg": "rgba(8, 4, 16, 0.30)",
        "border": "#35244f",
        "text": "#ede9fe",
        "text_strong": "#ffffff",
        "text_muted": "#b4a5d6",
        "text_faint": "#7d6f9c",
        "button": "#2e1f4a",
        "button_border": "#4c3a72",
        "button_hover": "#3b2a5e",
        "button_border_hover": "#6d55a0",
        "button_pressed": "#24173b",
        "button_disabled": "#21162f",
        "input_bg": "#150c24",
        "input_border": "#3d2b5e",
        "hover": "rgba(139, 92, 246, 0.16)",
        "accent": "#8b5cf6",
        "accent_border": "#a78bfa",
        "accent_hover": "#7c3aed",
        "accent_soft": "#4c1d95",
        "accent_text": "#c4b5fd",
        "card": "rgba(42, 27, 70, 0.75)",
        "card_border": "#3b2a5c",
        "card_hover": "rgba(58, 38, 96, 0.85)",
        "card_hover_border": "#7c5cc4",
        "card_selected": "#4c1d95",
        "card_selected_text": "#ffffff",
        "scroll_track": "transparent",
        "scroll_handle": "#4c3a72",
        "scroll_handle_hover": "#6d55a0",
        "danger": "#f87171",
        "warn_text": "#fca5a5", "warn_bg": "#3b1626", "warn_border": "#7f1d3d",
        "note_text": "#fcd34d", "note_bg": "#33240f", "note_border": "#78590f",
        "info_text": "#ddd6fe", "info_bg": "#2e1065", "info_border": "#6d28d9",
        "thumb_card": "#1e1332", "thumb_border": "#3b2a5c",
        "thumb_badge": "#140b24", "thumb_badge_text": "#ffffff",
        "glass_tint": "#8c180d2c", "glass_edge": "#33c4b5fd", "texture_ink": "#e9ddff",
        "board_area": "#0fe9ddff",
    },
    "neon_cyan": {  # (made in the Theme Studio)
        "label": "Neon Cyan",
        "window_bg": "#17181e",
        "surface": "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #151515, stop:0.5 #24433f, stop:1 #3b635b)",
        "surface_alt": "#1e2029",
        "sidebar_bg": "#aa090c13",
        "grid_bg": "qlineargradient(x1:0, y1:1, x2:0, y2:0, stop:0 #000000, stop:0.5 #252525, stop:1 #000000)",
        "border": "#5e6467",
        "text": "#73cfd2",
        "text_strong": "#bfeafa",
        "text_muted": "#8f9cb2",
        "text_faint": "#d0d3d9",
        "button": "#343845",
        "button_border": "#00564e",
        "button_hover": "#434859",
        "button_border_hover": "#96feec",
        "button_pressed": "#47635c",
        "button_disabled": "#1a1a1c",
        "input_bg": "#15161b",
        "input_border": "#363a48",
        "hover": "#5a8a94",
        "accent": "#41949c",
        "accent_border": "#a2f7ff",
        "accent_hover": "#55d2de",
        "accent_soft": "#008b99",
        "accent_text": "#bee3e6",
        "card": "#1c1e26",
        "card_border": "#00564e",
        "card_hover": "#6d6d6d",
        "card_hover_border": "#96feec",
        "card_selected": "#476760",
        "card_selected_text": "#ffffff",
        "scroll_track": "#15161b",
        "scroll_handle": "#374151",
        "scroll_handle_hover": "#4b5563",
        "danger": "#ef4444",
        "warn_text": "#fca5a5", "warn_bg": "#3b1d22", "warn_border": "#7f1d1d",
        "note_text": "#fcd34d", "note_bg": "#33290f", "note_border": "#78590f",
        "info_text": "#93c5fd", "info_bg": "#172554", "info_border": "#1e40af",
        "thumb_card": "#1a1c24", "thumb_border": "#2e3240",
        "thumb_badge": "#12141a", "thumb_badge_text": "#ffffff",
        "glass_tint": "#b826403b", "glass_edge": "#24ffffff", "texture_ink": "#ffffff",
        "board_area": "#0fffffff",
    },
}

DEFAULT_THEME = "dark"

APP_QSS_TEMPLATE = Template("""
QMainWindow, QDialog {
    background: $window_bg;
}

QWidget {
    color: $text;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QToolTip {
    background-color: $surface;
    color: $text;
    border: 1px solid $border;
    padding: 4px;
}

/* Buttons */
QPushButton {
    background-color: $button;
    border: 1px solid $button_border;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
    color: $text;
}
QPushButton:hover { background-color: $button_hover; border-color: $button_border_hover; }
QPushButton:pressed { background-color: $button_pressed; }
QPushButton:checked { background-color: $accent_soft; border-color: $accent; color: $card_selected_text; }
QPushButton:disabled { color: $text_faint; background-color: $button_disabled; border-color: $border; }

/* Keyboard focus is the accent ring around a control (ui.focus_ring), not Qt's dotted box inside it */
QPushButton, QToolButton, QCheckBox, QRadioButton, QTabBar, QSlider { outline: none; }

#primaryBtn { background-color: $accent; border: 1px solid $accent_border; color: $on_accent; font-weight: bold; }
#primaryBtn:hover { background-color: $accent_hover; }
/* Split button (main part + a menu arrow), e.g. Library */
QToolButton#splitBtn {
    background-color: $button; border: 1px solid $button_border; border-radius: 6px;
    padding: 4px 30px 5px 10px; font-weight: 500; color: $text;
}
QToolButton#splitBtn:hover { background-color: $button_hover; border-color: $button_border_hover; }
QToolButton#splitBtn:pressed { background-color: $button_pressed; }
QToolButton#splitBtn[active="true"] { background-color: $accent_soft; border-color: $accent; color: $card_selected_text; }
QToolButton#splitBtn::menu-button {
    width: 22px; border: none; border-left: 1px solid $button_border;
    border-top-right-radius: 6px; border-bottom-right-radius: 6px;
}
QToolButton#splitBtn::menu-button:hover { background-color: $hover; }
QToolButton#splitBtn[active="true"]::menu-button { border-left-color: $accent; }

#viewBtn { background-color: #059669; border: 1px solid #10b981; color: #ffffff; font-weight: bold; }
#viewBtn:hover { background-color: #047857; }
#primaryBtn:disabled, #viewBtn:disabled {
    color: $text_faint; background-color: $button_disabled; border-color: $border;
}

/* Inputs */
QLineEdit, QComboBox {
    background-color: $input_bg;
    border: 1px solid $input_border;
    border-radius: 6px;
    padding: 6px 10px;
    color: $text;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid $accent_border; }
QLineEdit:disabled, QComboBox:disabled { color: $text_faint; }
/* Renaming in a list (ui.views.RowHighlightDelegate): as tall as the row, so no padding to clip the text */
QLineEdit#inlineEditor { padding: 0px 6px; border-radius: 5px; border: 1px solid $accent_border; }
/* Dropdowns open under the button (not over it, centred on the chosen item), at most 10 rows, then they
   scroll (combobox-popup: 0 is Qt's list popup: it keeps maxVisibleItems; ui.animations slides it down) */
QComboBox { combobox-popup: 0; }
QComboBox QAbstractItemView {
    background-color: $input_bg;
    color: $text;
    border: 1px solid $border;
    padding: 4px;
    outline: 0;
    selection-background-color: $hover;
    selection-color: $text_strong;
}
QComboBox QAbstractItemView::item { min-height: 26px; padding: 0px 8px; border-radius: 6px; }
QComboBox QAbstractItemView::item:hover { background-color: $hover; }
QComboBox QAbstractItemView::item:selected { background-color: $hover; color: $text_strong; }
QPlainTextEdit {
    background-color: $input_bg;
    border: 1px solid $input_border;
    border-radius: 6px;
    padding: 6px;
    color: $text;
    font-family: Consolas, "Courier New", monospace;
}
QPlainTextEdit[invalid="true"] { border: 1px solid $danger; }
#pdfTab { padding: 5px 4px; min-width: 0px; }  /* (the Theme Studio's preview) */
#pdfBar { background: $surface; border-bottom: 1px solid $border; }
#findPill { background: $input_bg; border: 1px solid $input_border; border-radius: 16px; }
#findPill[focused="true"] { border-color: $accent_border; }
#findPill QLineEdit { background: transparent; border: none; padding: 4px 2px; }
#findPill QToolButton#ghost { border-radius: 12px; padding: 3px; }
#pdfSidebar QToolButton#seg { padding: 4px 6px; }
QCheckBox, QRadioButton { spacing: 8px; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 14px; height: 14px; border: 1px solid $input_border; background-color: $input_bg;
}
QCheckBox::indicator { border-radius: 4px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: $accent_border; }
QCheckBox::indicator:checked { background-color: $accent; border-color: $accent; }
QRadioButton::indicator:checked {
    border-color: $accent;
    background-color: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 $accent, stop:0.5 $accent, stop:0.56 $input_bg, stop:1 $input_bg);
}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color: $border; background-color: transparent; }
/* Group boxes (e.g. the PDF export's Pages / Save as): the app's rounded frame, the title above it */
QGroupBox { border: 1px solid $border; border-radius: 8px; margin-top: 22px; padding: 2px 10px 6px 10px; }
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left; left: 2px; padding: 0px 2px; color: $text_strong;
}
#guideText { background-color: $input_bg; border: 1px solid $input_border; border-radius: 8px; padding: 10px 14px; color: $text; }

/* Menus: Windows rounds their corners and draws the border and shadow (ui.animations: round_popup) */
QMenu { background-color: $raised; border: $menu_border; padding: 6px 5px; }
QMenu::item { padding: 6px 26px 6px 12px; border-radius: 6px; margin: 1px 0px; }
QMenu::item:selected { background-color: $hover; color: $text_strong; }
QMenu::icon { padding-left: 10px; }
QMenu::icon:checked { background: $accent_soft; border: 1px solid $accent; border-radius: 5px; }
QMenu::right-arrow { margin-right: 8px; }
/* Actions that can't be done right now: greyed out, and no highlight when hovered */
QMenu::item:disabled { color: $text_faint; }
QMenu::item:disabled:selected { background-color: transparent; color: $text_faint; }
QMenu::separator { height: 1px; background: $border; margin: 5px 10px; }

QSplitter::handle { background-color: $border; }

/* Main window */
#controlBar { background: $surface; border-bottom: 1px solid $border; }

/* Ghost buttons (ui.controls): no border until hovered; filled with the accent while on */
QToolButton#ghost, QToolButton#ghostText, QToolButton#ghostSplit {
    background: transparent; border: 1px solid transparent; border-radius: 8px; color: $text;
}
QToolButton#ghost { padding: 5px; }
QToolButton#ghostText { padding: 5px 10px 5px 8px; font-weight: 500; }
QToolButton#ghostSplit { padding: 5px 22px 5px 8px; font-weight: 500; }
QToolButton#ghost:hover, QToolButton#ghostText:hover, QToolButton#ghostSplit:hover { background: $hover; }
QToolButton#ghost:pressed, QToolButton#ghostText:pressed, QToolButton#ghostSplit:pressed { background: $button_pressed; }
QToolButton#ghost:checked, QToolButton#ghostText:checked { background: $accent_soft; color: $card_selected_text; }
QToolButton#ghost:disabled, QToolButton#ghostText:disabled, QToolButton#ghostSplit:disabled { color: $text_faint; }
QToolButton#ghost::menu-indicator, QToolButton#ghostText::menu-indicator { image: none; width: 0px; }
QToolButton#ghostSplit::menu-button {
    width: 16px; border: none; border-top-right-radius: 8px; border-bottom-right-radius: 8px;
}
QToolButton#ghostSplit::menu-button:hover { background: $hover; }
QToolButton#ghostSplit[active="true"] { color: $text_strong; }
#placeSep { color: $text_faint; padding: 0px 1px; }
QToolButton[place="true"] { font-weight: 600; }
QFrame#barSep { background: $border; border: none; }

/* A dropdown without a box (ui.controls.DropButton): the choice's name, a chevron painted at its right */
QToolButton#ghostDrop {
    background: transparent; border: 1px solid transparent; border-radius: 8px; color: $text;
    padding: 5px 24px 5px 8px; font-weight: 500;
}
QToolButton#ghostDrop:hover { background: $hover; }
QToolButton#ghostDrop:pressed { background: $button_pressed; }
QToolButton#ghostDrop:disabled { color: $text_faint; }
QToolButton#ghostDrop::menu-indicator { image: none; width: 0px; }

/* Side by side choices in a soft track (ui.controls.segmented) */
#segment { background: $track; border-radius: 9px; }
QToolButton#seg {
    background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 4px 10px;
    color: $text_muted; font-weight: 500;
}
QToolButton#seg:hover { color: $text; }
QToolButton#seg:checked { background: $accent_soft; border-color: $accent; color: $card_selected_text; }
QToolButton#seg:disabled { color: $text_faint; }

/* A window's panel of settings beside its picture (the material and Render windows) */
#sidePanel { background: $sidebar_bg; border: none; border-left: 1px solid $border; }
#floatingBar QLabel#toolbarLabel { padding: 0px 2px 0px 6px; }

/* The search box: a pill with its buttons inside (ui.tag_widgets.TagSearchBar) */
#tagSearchBar { background: $input_bg; border: 1px solid $input_border; border-radius: 17px; }
#tagSearchBar[focused="true"] { border-color: $accent_border; }
#tagSearchBar QLineEdit#tagSearchEdit { background: transparent; border: none; padding: 6px 2px; }
#tagSearchBar QToolButton { background: transparent; border: 1px solid transparent; border-radius: 13px; padding: 3px; }
#tagSearchBar QToolButton:hover { background: $hover; }
#tagSearchBar QToolButton:checked { background: $accent_soft; }

/* Floating bars (ui.controls.FloatingBar): the selection bar, a viewer's tools */
#floatingBar { background: $raised; border: 1px solid $border; border-radius: 14px; }
#floatingBar QLabel#floatingCount { color: $text_strong; font-weight: 600; padding: 0px 8px 0px 6px; }
#floatingCard { background: $raised; border: 1px solid $border; border-radius: 14px; }
#floatingCardScroll, #floatingCardScroll > QWidget > QWidget { background: transparent; }
#detailsDock { background: $sidebar_bg; border: none; border-left: 1px solid $border; }
#detailsDock > QWidget > QWidget { background: transparent; }
#viewerMeta { color: $text_muted; }

QTreeWidget {
    background: $sidebar_bg;
    border: none;
    border-right: 1px solid $border;
    padding: 8px 4px;
    show-decoration-selected: 0;
    outline: 0;
}
/* No item backgrounds here: Qt would paint them into the indentation left of each row too.
   ui.views.RowHighlightDelegate draws the hover / selection highlight instead. */
QTreeWidget::item { padding: 6px 8px; margin: 1px 4px; }

QListWidget {
    background-color: $input_bg;
    border: 1px solid $input_border;
    border-radius: 6px;
    padding: 4px;
    outline: 0;
}
QListWidget::item { border-radius: 4px; padding: 5px 8px; }
QListWidget::item:selected { background-color: $accent_soft; color: $card_selected_text; }

#assetGrid {
    background: $grid_bg;
    border: none;
    border-radius: 0px;
    padding: 12px;
}
#assetGrid::item {
    background: $card;
    border: 1px solid $card_border;
    border-radius: 8px;
    margin: 6px;
    padding: 8px;
    color: $text;
}
#assetGrid::item:hover { background: $card_hover; border-color: $card_hover_border; }
#assetGrid::item:selected { background: $card_selected; border: 1px solid $accent_border; color: $card_selected_text; }

/* Slide-out sidebar (ui.sidebar): the panel paints its own frosted background */
#sidebarTree { background: transparent; border: none; padding: 2px 4px 8px 4px; }
#sidebarTitle { color: $text_faint; font-size: 11px; font-weight: bold; letter-spacing: 1px; }
#sidebarPin { background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 2px 6px; }
#sidebarPin:hover { background: $hover; }
#sidebarPin:checked { background: $accent_soft; border-color: $accent; }
#sidebarAction { background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 2px 6px; }
#sidebarAction:hover { background: $hover; }
#sidebarAction:pressed { background: $accent_soft; }
/* The Pages list draws a rename pencil at the right of the hovered / selected row: keep text clear of it */
#sidebarTree[pencil="true"]::item { padding: 6px 30px 6px 8px; }

#emptyState { color: $text_faint; font-size: 14px; padding: 40px; }
#artbookBoard { background: $grid_bg; }
#panelTitle { color: $text_strong; font-size: 14px; font-weight: bold; }
#boardHint { color: $text_faint; font-size: 14px; background: transparent; }
/* The board's bars (note, drawing, group): soft floating bars, like the viewers' (a shadow from ui.controls) */
#noteBar, #groupBar, #drawBar, #imageBar { background-color: $raised; border: 1px solid $border; border-radius: 12px; }
#noteBar QToolButton, #groupBar QToolButton, #drawBar QToolButton, #imageBar QToolButton { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 3px; color: $text; }
#noteBar QToolButton:hover, #groupBar QToolButton:hover, #drawBar QToolButton:hover, #imageBar QToolButton:hover { background: $hover; }
#noteBar QToolButton:checked, #groupBar QToolButton:checked, #drawBar QToolButton:checked, #imageBar QToolButton:checked { background: $accent_soft; border-color: transparent; color: $card_selected_text; }
#drawBar QToolButton#ghostText, #imageBar QToolButton#ghostText { padding: 3px 9px 3px 7px; font-weight: 500; }
#imageBar QToolButton#ghostDrop, #noteBar QToolButton#ghostDrop { padding: 3px 22px 3px 7px; font-weight: 500; }
#imageBar QToolButton::menu-indicator, #noteBar QToolButton#ghostDrop::menu-indicator { image: none; width: 0px; }
#noteBar QComboBox, #drawBar QComboBox { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 3px 6px; }
#noteBar QComboBox:hover, #drawBar QComboBox:hover { background: $hover; }
#noteBarDivider { background: $border; }
#imageList { background-color: $raised; border: 1px solid $border; border-radius: 14px; }
#imageListTitle { color: $text_muted; font-size: 11px; font-weight: bold; letter-spacing: 1px; }
#imageList QToolButton { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 2px; }
#imageList QToolButton:hover { background: $hover; }
#imageList QToolButton:checked { background: $accent_soft; color: $card_selected_text; }
#imageListView { background: transparent; border: none; }
#colorPopupTitle { color: $text_strong; font-size: 13px; }
#colorPopup QToolButton { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 2px; color: $text; }
#colorPopup QToolButton:hover { background: $hover; }
#colorPopup QComboBox, #colorPopup QLineEdit { padding: 3px 6px; }
#boardToast { color: $text_strong; background-color: $surface; border: 1px solid $border; border-radius: 8px; padding: 6px 12px; }
#welcomePanel { background: $grid_bg; }
#welcomeTitle { color: $text_strong; font-size: 22px; font-weight: bold; }
#welcomeText { color: $text_muted; font-size: 14px; }
#mutedLabel { color: $text_muted; }

QStatusBar { background: $surface; border-top: 1px solid $border; color: $text_muted; font-size: 12px; }
QStatusBar::item { border: none; }
QStatusBar QLabel { padding: 0px 8px; }

QScrollArea { background: transparent; border: none; }
#scrollContent { background: transparent; }

/* Scrollbars */
QScrollBar:vertical { background: $scroll_track; width: 10px; margin: 0; }
QScrollBar:horizontal { background: $scroll_track; height: 10px; margin: 0; }
QScrollBar::handle:vertical { background: $scroll_handle; min-height: 24px; border-radius: 5px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll_handle; min-width: 24px; border-radius: 5px; margin: 2px; }
QScrollBar::handle:hover { background: $scroll_handle_hover; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

/* Settings dialog */
#settingsNav { background: $sidebar_bg; border: none; border-right: 1px solid $border; padding: 8px 4px; }
#settingsNav::item { padding: 3px 8px; margin: 1px 4px; }
#categoryTree { background: $input_bg; border: 1px solid $input_border; border-radius: 6px; padding: 4px; }
#pageTitle { font-size: 18px; font-weight: bold; color: $text_strong; }
#sectionTitle { font-size: 14px; font-weight: bold; color: $text_strong; }
#pageHint { color: $text_muted; }
#warningLabel { color: $warn_text; background-color: $warn_bg; border: 1px solid $warn_border; border-radius: 6px; padding: 8px 10px; }
#warningLabel QLabel { color: $warn_text; background: transparent; border: none; padding: 0px; }
#noteLabel { color: $note_text; background-color: $note_bg; border: 1px solid $note_border; border-radius: 6px; padding: 8px 10px; }
#comingSoon { color: $info_text; background-color: $info_bg; border: 1px solid $info_border; border-radius: 6px; padding: 8px 10px; }
#settingsFooter { background: $surface; border-top: 1px solid $border; }
#footerWarning { color: $warn_text; }
#themeCard { padding: 10px 14px; text-align: left; }
#textureCard { padding: 6px 10px; text-align: left; }
/* Settings pages as cards, under small caps headings; the dialog standard (ui.controls) */
#settingCard { background: $raised; border: 1px solid $border; border-radius: 10px; }
#settingCard QLabel { background: transparent; }
#cardTitle { color: $text_strong; font-weight: 600; }
#sectionHeading { color: $text_faint; font-size: 11px; font-weight: bold; letter-spacing: 1px; padding-top: 10px; }
#settingsScroll, #settingsScroll > QWidget > QWidget { background: transparent; }
#dialogHeader, #dialogBody { background: transparent; }
#dialogTitle { color: $text_strong; font-size: 16px; font-weight: 600; }
#dialogFooter { background: $surface; border-top: 1px solid $border; }

/* Asset viewer */
#headerBar { background: $surface; border-bottom: 1px solid $border; }
#infoPanel { background: $sidebar_bg; border-left: 1px solid $border; }
#infoPanelScroll, #infoPanelContents { background: transparent; }
#bottomBar { background: $surface; border-top: 1px solid $border; }
#viewerToolbar { background: $surface_alt; border-bottom: 1px solid $border; }
#viewerTitle { color: $text_strong; }
#formatBadge { background-color: $accent_soft; color: $text_strong; border-radius: 6px; padding: 1px 7px; font-weight: 600; font-size: 11px; }
#toolbarLabel { color: $text_muted; font-size: 12px; }
#hintLabel { color: $text_faint; font-size: 11px; }
#inspectorHeader { color: $accent_text; letter-spacing: 1px; }
#inspectorKey { color: $text_faint; }
#inspectorValue { color: $text; font-size: 12px; }
#inspectorLine { color: $border; }
/* Video area stays dark in every theme, like the 3D viewport */
#videoSurface, #videoMessage { background-color: #0b0c10; }
#videoMessageTitle { color: #f3f4f6; font-size: 15px; font-weight: bold; }
#videoMessageDetail { color: #9ca3af; font-size: 12px; }
#seekPreview { background-color: #0b0c10; border: 1px solid $accent; border-radius: 6px; }
#seekPreviewFrame { background-color: #000000; }
#seekPreviewTime { color: #f3f4f6; font-size: 11px; font-weight: bold; }
/* Video controls: hover fill is painted by ui.animations, so :hover stays flat here */
#mediaBtn, #mediaBtn:hover, #mediaBtn:pressed {
    background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 0px 6px;
}
#mediaBtn:checked { background-color: $accent_soft; border-color: $accent; color: $card_selected_text; }
#mediaBtn:disabled { background: transparent; border-color: transparent; color: $text_faint; }
#playBtn, #playBtn:hover, #playBtn:pressed {
    background-color: $accent; border: 1px solid $accent_border; border-radius: 19px; padding: 0px;
}
#playBtn:disabled { background-color: $button_disabled; border-color: $border; }
#videoControls { background: $surface; border-top: 1px solid $border; }
#speedPopup { background-color: $input_bg; border: 1px solid $border; border-radius: 10px; }  /* solid: it floats over video */
#speedValue { color: $accent_text; font-weight: bold; }
#speedPreset, #speedPreset:hover, #speedPreset:pressed {
    background: transparent; border: none; border-radius: 6px; padding: 5px 10px; text-align: left;
}
#speedPreset:checked { background-color: $accent; color: $on_accent; font-weight: bold; }
""")

# Background texture tile (ui.backgrounds), tiled behind dialogs and the main window's grid area.
# The grid's stays put while it scrolls, like a desk under the cards. Only one layer anywhere:
# the main window itself gets none, or it would show through see-through grids (Dark Purple)
# as a second, offset copy; dialogs' own grids (the Appearance preview) get none for the same reason.
TEXTURE_QSS_TEMPLATE = Template("""
QDialog, QMainWindow #assetGrid, #welcomePanel, #emptyState, #artbookBoard {
    background-image: url("$tile"); background-repeat: repeat-xy;
}
QMainWindow #assetGrid { background-attachment: fixed; }
""")

# Pictures the stylesheet needs (see style_images): a dropdown's arrow (Qt draws none once the
# arrow's box is styled, and unstyled it's a square bevelled box poking out of the rounded field)
# and the tick in a ticked checkbox.
STYLE_IMAGES_QSS_TEMPLATE = Template("""
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: center right; width: 22px; border: none; background: transparent;
}
QComboBox::down-arrow { image: url("$arrow"); width: 10px; height: 6px; }
QComboBox::down-arrow:disabled { image: url("$arrow_disabled"); }
QCheckBox::indicator:checked { image: url("$tick"); }
QCheckBox::indicator:checked:disabled { background-color: $text_faint; border-color: $text_faint; }
""")
STYLE_IMAGES_VERSION = 1

_current_theme_id = DEFAULT_THEME
_current_texture_id = "none"


def theme_tokens(theme_id: str) -> dict[str, str]:
    return THEMES.get(theme_id, THEMES[DEFAULT_THEME])


def current_theme_id() -> str:
    return _current_theme_id


def current_texture_id() -> str:
    return _current_texture_id


# A theme added from a Theme Studio file can have a background of its own (ui.user_themes): theme id ->
# (its background, the folder its tile is drawn into). It takes the place of the texture setting.
THEME_BACKGROUNDS: dict[str, tuple[dict, Path]] = {}


def build_stylesheet(theme_id: str, texture_id: str = "none") -> str:
    tokens = theme_tokens(theme_id)
    own = THEME_BACKGROUNDS.get(theme_id)
    if own is not None and own[0].get("kind", "none") != "none":
        from ui.theme_pack import tile_file

        return stylesheet_from(tokens, tile_file(own[0], QColor(tokens["texture_ink"]), own[1]))
    if not texture_id or texture_id == "none":  # (no texture: ui.backgrounds, and numpy, aren't needed: KeyDial)
        return stylesheet_from(tokens, None)
    from ui.backgrounds import tile_path

    return stylesheet_from(tokens, tile_path(texture_id, QColor(tokens["texture_ink"])))


def contrast(a: QColor, b: QColor) -> float:
    """WCAG contrast ratio of two colours (1 to 21)."""
    def luminance(color: QColor) -> float:
        def channel(c: float) -> float:
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * channel(color.redF()) + 0.7152 * channel(color.greenF()) + 0.0722 * channel(color.blueF())

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def on_accent(tokens: dict[str, str]) -> str:
    """Text and icon details on the accent (filled buttons, ticks): white, unless the accent is too pale
    for it (under 3:1, e.g. Sand's amber); then the theme's darkest text."""
    accent = parse_color(tokens["accent"])
    if not accent.isValid() or contrast(QColor("#ffffff"), accent) >= 3.0:
        return "#ffffff"
    strong = parse_color(tokens["text_strong"])
    return strong.name() if strong.isValid() and strong.lightness() < 100 else "#111111"


def track(tokens: dict[str, str]) -> str:
    """The soft track behind side by side choices (ui.controls.segmented): a little darker than what it's on (a
    recess, on a dark theme), or a faint wash of the theme's text (a light one). Either way the choices' muted
    text keeps its contrast; the hover colour was used, and Neon Cyan's bright one hid them."""
    window = parse_color(tokens["window_bg"])
    if not window.isValid() or window.lightness() < 128:
        return "rgba(0, 0, 0, 0.22)"
    strong = parse_color(tokens["text_strong"])
    if not strong.isValid():
        return tokens["hover"]
    return f"rgba({strong.red()}, {strong.green()}, {strong.blue()}, 0.06)"


def with_derived(tokens: dict[str, str]) -> dict[str, str]:
    """tokens plus the ones worked out from them when a theme doesn't set them (a Theme Studio theme, one
    made before they existed): raised, the solid colour of floating bars, menus and cards over the window
    (a dark theme's button colour; a light one's surface without its see-through); on_accent and track."""
    extra = {}
    if not tokens.get("on_accent"):
        extra["on_accent"] = on_accent(tokens)
    if not tokens.get("track"):
        extra["track"] = track(tokens)
    if tokens.get("raised") and tokens.get("menu_border"):
        return {**tokens, **extra} if extra else tokens
    from ui.animations import windows_rounds_popups

    menu_border = "none" if windows_rounds_popups() else f"1px solid {tokens['border']}"
    if tokens.get("raised"):
        return {**tokens, **extra, "menu_border": menu_border}
    window = parse_color(tokens["window_bg"])
    if not window.isValid() or window.lightness() < 128:
        raised = tokens["button"]
    else:
        surface = parse_color(tokens["surface"])
        if surface.isValid() and surface.alpha() < 255:
            a = surface.alphaF()
            surface = QColor(
                round(surface.red() * a + window.red() * (1 - a)), round(surface.green() * a + window.green() * (1 - a)),
                round(surface.blue() * a + window.blue() * (1 - a)),
            )
        raised = surface.name() if surface.isValid() else tokens["button"]
    return {**tokens, **extra, "raised": raised, "menu_border": menu_border}


def stylesheet_from(tokens: dict[str, str], tile=None) -> str:
    """The stylesheet for a full set of tokens, with a background tile (a PNG path) or none.
    (Also what the Theme Studio previews with: ui.theme_studio.)"""
    tokens = with_derived(tokens)
    sheet = APP_QSS_TEMPLATE.substitute(tokens)
    images = style_images(tokens)
    if images is not None:
        sheet += STYLE_IMAGES_QSS_TEMPLATE.substitute(tokens, **{k: p.as_posix() for k, p in images.items()})
    if tile is not None:
        sheet += TEXTURE_QSS_TEMPLATE.substitute(tile=tile.as_posix())
    return sheet


def style_images(tokens: dict[str, str]) -> Optional[dict[str, Path]]:
    """The stylesheet's pictures in a theme's colours: drawn in code once, then reused (PNGs with
    @2x copies for scaled screens, in the cache folder). None if they can't be saved: the
    stylesheet then leaves those parts to Qt."""
    from core import video_tools  # CACHE_ROOT can be redirected (tests)

    folder = video_tools.CACHE_ROOT / "style"
    pictures = {
        "arrow": ("arrow", _solid(tokens["text_muted"], "#9ca3af")),
        "arrow_disabled": ("arrow", _solid(tokens["text_faint"], "#6b7280")),
        "tick": ("tick", QColor(tokens.get("on_accent") or on_accent(tokens))),  # (on the accent, like a filled button's text)
    }
    paths = {}
    try:
        for key, (shape, color) in pictures.items():
            name = f"{shape}-{color.name(QColor.NameFormat.HexArgb)[1:]}-v{STYLE_IMAGES_VERSION}"
            path = folder / f"{name}.png"
            for scale, target in ((1, path), (2, folder / f"{name}@2x.png")):
                if not target.is_file():
                    folder.mkdir(parents=True, exist_ok=True)
                    if not _draw_style_image(shape, color, scale).save(str(target)):
                        return None
            paths[key] = path
    except OSError:
        return None
    return paths


def _draw_style_image(shape: str, color: QColor, scale: int) -> QImage:
    """A dropdown arrow (10 x 6: a chevron) or a checkbox tick (14 x 14), round-capped strokes."""
    width, height = (10, 6) if shape == "arrow" else (14, 14)
    image = QImage(width * scale, height * scale, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    pen = QPen(color, 1.6 if shape == "arrow" else 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    if shape == "arrow":
        painter.drawPolyline([QPointF(1.2, 1.2), QPointF(5, 4.8), QPointF(8.8, 1.2)])
    else:
        painter.drawPolyline([QPointF(3.4, 7.4), QPointF(6, 10), QPointF(10.8, 4.4)])
    painter.end()
    return image


def palette_from(tokens: dict[str, str]) -> QPalette:
    """The palette matching a set of tokens (for widgets the stylesheet doesn't cover)."""
    t = tokens
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, _solid(t["window_bg"], t["thumb_card"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Base, _solid(t["input_bg"], "#15161b"))
    palette.setColor(QPalette.ColorRole.AlternateBase, _solid(t["surface"], t["thumb_card"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Button, _solid(t["button"], t["thumb_card"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, _solid(t["surface"], t["thumb_card"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(t["text_faint"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(t["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Link, QColor(t["accent_text"]))
    return palette


_RGBA = re.compile(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)")


_GRADIENT_STOP = re.compile(r"stop:\s*[-\d.]+\s+(#[0-9a-fA-F]+|rgba\([^)]*\)|transparent)")


def parse_color(value: str) -> QColor:
    """QColor for a token: "#rgb" / "#aarrggbb" / names, or rgba() with 0-1 alpha.

    A gradient gives its middle stop's colour (for what's painted in code, which takes one colour).
    """
    if value.strip().startswith("qlineargradient"):
        stops = _GRADIENT_STOP.findall(value)
        return parse_color(stops[len(stops) // 2]) if stops else QColor()
    match = _RGBA.fullmatch(value.strip())
    if match:
        r, g, b, a = match.groups()
        return QColor(int(r), int(g), int(b), round(float(a) * 255))
    return QColor(value)


def theme_color(name: str) -> QColor:
    """A color token of the current theme (for widgets that paint themselves)."""
    return parse_color(with_derived(theme_tokens(_current_theme_id))[name])


def _solid(color: str, fallback: str) -> QColor:
    """QColor for a token (a gradient's middle colour), using fallback for what isn't a colour."""
    c = parse_color(color)
    return c if c.isValid() else QColor(fallback)


_pending: dict = {}  # apply_theme_soon: the latest request, applied once the event loop is free


def apply_theme_soon(theme_id: str, texture_id: str | None = None, then=None) -> None:
    """apply_theme once the current event is over (then() after). For clicks: restyling the whole
    app replaces the style a clicked button is still using, which can crash Qt. Requests made in
    quick succession are applied once, the last one winning."""
    if not _pending:
        QTimer.singleShot(0, _apply_pending)
    _pending.update(theme_id=theme_id, then=then)
    if texture_id is not None:
        _pending["texture_id"] = texture_id


def _apply_pending() -> None:
    request = dict(_pending)
    _pending.clear()
    if request:
        QToolTip.hideText()  # (a tooltip is a short-lived window of its own: not one to restyle as it goes)
        apply_theme(request["theme_id"], texture_id=request.get("texture_id"))
        if request.get("then") is not None:
            try:
                request["then"]()
            except RuntimeError:
                pass  # (its widget was closed meanwhile)


def apply_theme(theme_id: str, app: QApplication | None = None, texture_id: str | None = None,
                thumbnails: bool = True) -> None:
    """Install the theme's stylesheet, palette and thumbnail colors application-wide.

    texture_id: background texture (ui.backgrounds.TEXTURES); None keeps the current one.
    thumbnails: False leaves the thumbnail colours alone (KeyDial: it has no thumbnails, and
    importing them would bring PIL, the PDF reader and the model readers into its build).
    """
    global _current_theme_id, _current_texture_id
    app = app or QApplication.instance()
    if theme_id not in THEMES:
        theme_id = DEFAULT_THEME
    previous = _current_theme_id
    _current_theme_id = theme_id
    if texture_id is not None:
        _current_texture_id = texture_id
    t = THEMES[theme_id]

    app.setPalette(palette_from(t))
    app.setStyleSheet(build_stylesheet(theme_id, _current_texture_id))

    if thumbnails:
        from core.thumbnail_manager import set_thumbnail_card_style

        set_thumbnail_card_style(
            QColor(t["thumb_card"]), QColor(t["thumb_border"]),
            QColor(t["thumb_badge"]), QColor(t["thumb_badge_text"]),
        )
    from ui import title_bar

    title_bar.restyle_all()
    if theme_id != previous:
        theme_signals().changed.emit()


class ThemeSignals(QObject):
    changed = Signal()  # the theme changed (e.g. thumbnails bake in its card colours)


_signals: Optional[ThemeSignals] = None


def theme_signals() -> ThemeSignals:
    """Connect a window's method to theme_signals().changed (a method: disconnected when it's freed)."""
    global _signals
    if _signals is None:
        _signals = ThemeSignals(QApplication.instance())
    return _signals
