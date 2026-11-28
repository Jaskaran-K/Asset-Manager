"""Asset Manager - Windows desktop application using PySide6.

The main window puts the parts together and runs what the user asks for. The parts:
- ui.library_state     the files and their tags / favorites / details: scans, live updates, the snapshot
- core.asset_filter    which files the grid shows (sidebar row, tag matches, search words and filters)
- ui.library_sidebar   the sidebar's rows: categories, favorites, collections
- ui.asset_grid        the virtual grid, its card painting
- ui.asset_menu        the grid's right-click menu, and sending pictures to Artbook pages
- ui.library_tools     the Tools menu: duplicates, tag export / import, backups
- ui.tag_widgets       the search bar with tag chips, the tagging dialog
- ui.viewer            the asset viewer (3D, images, PDFs, video); ui.artbook the Artbook
- self_test            the release build's --self-test
"""

from __future__ import annotations

import sys

if __name__ == "__main__" and any(arg.startswith("chrome-extension://") for arg in sys.argv[1:]):
    # The browser extension's helper (core.browser_link), started by Chrome / Opera GX for each picture sent: it
    # answers before the window's modules (Qt, numpy...) load, in 0.1 s instead of 0.8.
    from core.browser_link import run_host

    sys.exit(run_host())

import dataclasses  # noqa: E402 (after the browser helper's early exit above)
import html  # noqa: E402
import os  # noqa: E402
import threading  # noqa: E402
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QKeyEvent,
    QPixmap,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListView,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core import apps, archives, crash_log, environment, folder_rules, profiles
from core.asset_filter import filter_assets
from core.category_rules import RowFilter
from core.library_snapshot import load_snapshot
from core.scanner import AssetItem
from core import artbook_store
from core.settings import (
    get_maya_material,
    apply_new_defaults,
    get_archive_contents,
    get_group_texture_sets,
    get_found_apps,
    get_pages_dir,
    get_background_texture,
    get_file_extensions,
    get_glass_frost,
    get_motion,
    get_scan_folders,
    get_seven_zip_path,
    get_theme,
    get_model_view,
    get_thumbnail_size,
    is_scan_folder,
    set_archive_contents,
    set_group_texture_sets,
    set_found_apps,
    set_model_view,
    set_scan_folders,
)
from core.picture_look import find_similar, hex_of
from core import ai_helper, ai_search, app_helpers, batch_rename, browser_link
from core.texture_sets import TextureSet, files_of, find_sets, group_into_sets
from core.search_query import ParsedQuery, parse_query
from core.tag_repository import NO_MARKS, Marks, SavedSearch, Tag, TagChange, get_repository, is_damage_error
from core.thumbnail_manager import ThumbnailManager, prune_disk_cache
from core.updater import cleanup_after_update
from core.video_tools import apply_media_backend
from core.version import APP_NAME, APP_VERSION
from ui.animations import install_popup_animations, set_motion_mode
from ui.archive_jobs import unpack_in_background
from ui.artbook import ArtbookPanel
from ui.asset_grid import ASSET_ROLE, AssetCardDelegate, AssetListModel, GridView, rating_text
from ui.asset_menu import RATING_SHORTCUTS, ArtbookSender, AssetMenuActions, build_asset_menu
from ui import browser_inbox
from ui.browser_inbox import BrowserLinkWorker
from ui.duotone import set_icon
from ui import file_actions
from ui.glass import set_frost
from ui.icons import app_icon
from ui.library_sidebar import LibrarySidebar
from ui.library_tools import LibraryTools
from ui.library_state import LibraryState, LiveUpdate, SavedView, ScanReport
from ui.profile_dialogs import ask_new_profile
from ui import main_thread_gc, scroll_bar_watch
from ui import shortcuts
from ui.settings_dialog import SettingsDialog
from ui.sidebar import SidebarHost
from ui.tag_widgets import TagAssetsDialog, TagSearchBar, run_in_background, run_job, wait_for_background
from ui.themes import apply_theme, theme_signals
from ui import title_bar
from ui.toolbar import CompactToolbar
from ui.undo import UndoHistory, UndoStep
from ui.view_modes import ViewModes, ViewSwitchButton
from ui.viewer import AssetViewerDialog, ViewerTarget
from ui.focus_ring import install_focus_ring
from ui.views import install_view_effects
from ui.controls import GhostButton, ghost_button, reading_order
from ui.selection_bar import SelectionActions, SelectionBar
from self_test import run_self_test

FIND_APPS_AFTER_MS = 2000  # after the window shows: reading every shortcut takes a second or two, off the UI thread


@dataclass(frozen=True)
class ArchiveReturn:
    """Where to go back to when leaving an opened archive (Back / Backspace)."""

    archive: Path
    browse_folder: Optional[Path]  # None: the library
    view: SavedView  # what the grid showed: back without waiting for a scan
    search: str


# ----------------------------------------------------------------------
# Main Application Window
# ----------------------------------------------------------------------
class MainWindow(QMainWindow):
    """Main window for the Asset Manager."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1220, 780)
        self.setMinimumSize(900, 560)

        # None = library mode (all scan folders); otherwise a single folder opened via "Open Folder",
        # or an archive opened like a folder (archive_return says where it was opened from)
        self.browse_folder: Optional[Path] = None
        self.archive_return: Optional[ArchiveReturn] = None
        self._opening_archive = False  # its files are being read (the grid says so meanwhile)

        # Sidebar filter: ("all", None), ("category", RowFilter: file types and tags), ("uncategorized", None)
        self.filter_mode: str = "all"
        self.filter_value: Optional[RowFilter] = None
        # The files and what's known about them (tags, favorites, details), kept up to date in the
        # background: scans, live updates, the snapshot (ui.library_state)
        self.repo = get_repository()
        self.library = LibraryState(self.repo, self)
        self.library.scan_finished.connect(self._on_scan_finished)
        self.library.scan_failed.connect(self._on_scan_failed)
        self.library.snapshot_details.connect(self._on_snapshot_details)
        self.library.live_update.connect(self._on_live_update)
        self.library.live_update_failed.connect(self._on_live_update_failed)
        self.library.details_loaded.connect(self._on_details_loaded)
        self.library.looks_loaded.connect(self._on_looks_loaded)
        self.library.vectors_loaded.connect(self._on_vectors_loaded)
        self.library.ai_failed.connect(self._on_ai_failed)
        self.library.thumbnail_size = lambda: self.thumbnail_size
        self.library.files_edited.connect(self._on_files_edited)
        # The search: name words and detail filters, and the tag search result (None: no tag filter)
        self._query = ParsedQuery()
        self._similar_cache: Optional[tuple[int, int, dict[int, float]]] = None  # (picture id, looks seen, matches)
        self._sets_cache: Optional[tuple[int, int, list[TextureSet]]] = None  # (id and length of the assets, sets)
        self.group_sets = get_group_texture_sets()
        self._looks_seen = 0  # (counts looks_loaded: Find Similar's matches are worked out again after one)
        # AI Search (core.ai_search): the words searched for, their vectors (asked of the helper), the last result
        self._ai_words = ""
        self._text_vectors: dict[str, object] = {}
        self._ai_asking: Optional[str] = None
        self._ai_cache: Optional[tuple] = None  # (what was searched, vectors seen, files allowed, matches)
        self._vectors_seen = 0
        self._ai_offering = False
        self._ai_timer = QTimer(self)
        self._ai_timer.setSingleShot(True)
        self._ai_timer.setInterval(250)  # (the words are sent once typing pauses)
        self._ai_timer.timeout.connect(self._ask_text_vector)
        self._tag_match_ids: Optional[set[int]] = None
        self._tag_search_generation = 0
        self.thumbnail_size: int = get_thumbnail_size()

        # The apps files open in: as found last time, and looked for again soon after starting (showEvent)
        apps.load_settings()
        self._find_apps_timer = QTimer(self)
        self._find_apps_timer.setSingleShot(True)
        self._find_apps_timer.setInterval(FIND_APPS_AFTER_MS)
        self._find_apps_timer.timeout.connect(self._find_apps)

        # Asynchronous thumbnail loader & in-memory cache
        self.thumbnail_manager = ThumbnailManager(self)
        self.thumbnail_manager.render_models = get_model_view()["thumbnails"]
        self.thumbnail_manager.alpha_relief = get_model_view()["alpha_relief"]
        self.thumbnail_manager.alpha_of = self._known_alpha
        self.thumbnail_manager.thumbnail_loaded.connect(self._on_async_thumbnail_loaded)
        self.thumbnail_manager.thumbnail_skipped.connect(self._on_thumbnail_skipped)
        theme_signals().changed.connect(self._on_theme_changed)  # (also while previewing in Settings)

        self.undo_history = UndoHistory(on_change=lambda: self._update_undo_actions())
        # Tools menu: duplicates, tag export / import, backups (ui.library_tools)
        self.library_tools = LibraryTools(self.repo, lambda: self.library.assets, self, looks=self._library_looks)
        self._daily_backup_started = False  # (the automatic backup, once per session: after the first good scan)
        self.library_tools.status.connect(self._show_status)
        self.library_tools.tags_imported.connect(self._on_tags_imported)
        self.library_tools.restored.connect(self._on_backup_restored)
        self.library_tools.duplicates_removed.connect(self._on_duplicates_removed)

        self._init_ui()
        self._load_library()
        # The first OpenGL widget in a window makes Qt remake the window for OpenGL, and the 3D
        # viewer's made it remake this one too: it vanished and came back the first time a model
        # was opened. A hidden one from the start makes it that way once, before it's shown.
        self._opengl_ready = QOpenGLWidget(self)
        self._opengl_ready.hide()

    def _init_ui(self) -> None:
        """Construct the UI layout and widgets."""
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. The asset panel: its toolbar, then the grid with the slide-out sidebar beside (or over) it
        self.asset_panel = QWidget()
        asset_layout = QVBoxLayout(self.asset_panel)
        asset_layout.setContentsMargins(0, 0, 0, 0)
        asset_layout.setSpacing(0)
        asset_layout.addWidget(self._build_control_bar())
        # The sidebar's rows: categories, favorites, collections (ui.library_sidebar)
        self.sidebar_tree = sidebar_tree = LibrarySidebar(self.repo)
        sidebar_tree.row_chosen.connect(self._on_sidebar_row)
        sidebar_tree.collection_chosen.connect(self._on_collection_chosen)
        self.grid_container = self._build_grid_view()
        self.sidebar = SidebarHost(sidebar_tree, self.grid_container)
        self.sidebar.watch(self.list_grid.viewport())
        self.sidebar.open_changed.connect(self.btn_sidebar.setChecked)
        self.btn_sidebar.setChecked(self.sidebar.is_open())
        asset_layout.addWidget(self.sidebar, 1)
        # Ctrl+B while working in the asset side (the Artbook has its own, for its Pages sidebar)
        toggle_sidebar = QAction(self.asset_panel)
        toggle_sidebar.setShortcut(shortcuts.sequence("main.sidebar"))
        toggle_sidebar.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        toggle_sidebar.triggered.connect(self.sidebar.toggle)
        self.asset_panel.addAction(toggle_sidebar)

        # 2. The Artbook panel, and the views that show either or both (ui.view_modes)
        pages_dir, pages_note = get_pages_dir(), ""
        if pages_dir and Path(pages_dir).is_dir():
            artbook_store.set_pages_dir(Path(pages_dir))
        elif pages_dir:  # (a drive that isn't plugged in: the setting stays, for next time)
            pages_note = f"Your pages folder ({pages_dir}) isn't available, so the default one is used for now."
        self.artbook_panel = ArtbookPanel()
        self.artbook_panel.show_in_library.connect(self._show_in_library)
        # Sends images from the grid, and PDF pages from the viewer, to Artbook pages
        self.artbook_sender = ArtbookSender(self.artbook_panel, self._show_status)
        # Pictures sent from the browser extension (core.browser_link): the helper saves them, the app hears of it
        self.browser_worker = BrowserLinkWorker(self)
        self.browser_worker.arrived.connect(self._on_browser_arrived)
        self.browser_worker.start()
        if pages_note:
            self.artbook_panel.board.show_message(pages_note)
        self.view_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.view_splitter.setChildrenCollapsible(False)
        self.view_splitter.setHandleWidth(3)
        self.view_splitter.addWidget(self.asset_panel)
        self.view_splitter.addWidget(self.artbook_panel)
        main_layout.addWidget(self.view_splitter, 1)
        self.view_modes = ViewModes(
            self, self.view_splitter, self.asset_panel, self.artbook_panel,
            self.asset_toolbar_slot, self.artbook_panel.toolbar_slot, self._build_window_controls,
        )
        self._view_restored = False
        self.course_window = None  # (ui.course_window: made the first time Course View is opened)
        self.view_modes.open_courses = self.open_courses
        # Narrow asset side (Split View): icon-only buttons and a narrower search box
        self.asset_toolbar = CompactToolbar(
            self.asset_panel, self.control_bar,
            [(self.btn_profile, ""), (self.btn_library, "Library"), (self.btn_back, "Back")],
            on_change=self._on_toolbar_compact,
        )
        self._profile_id = profiles.current_profile().id
        self._show_profile()
        self.asset_panel.installEventFilter(self)  # its resizes: see eventFilter
        # The shared View / Settings buttons moving in or out changes what the toolbar needs
        self.view_modes.mode_changed.connect(self._on_view_mode_changed)

        # 3. Status Bar
        self._build_status_bar()

    def open_courses(self) -> None:
        """Course View (Ctrl+5): your courses, in their own window."""
        if self.course_window is None:
            from ui.course_window import CourseWindow

            self.course_window = CourseWindow(self.artbook_panel, self.artbook_sender, self._show_artbook_for_course)
        window = self.course_window
        window.show()
        window.raise_()
        window.activateWindow()

    def _show_artbook_for_course(self) -> None:
        """The course's Artbook page was opened: bring the Artbook into view (beside the assets if they're showing)."""
        if self.view_modes.mode == "asset":
            self.view_modes.set_mode("artbook")
        target = self.view_modes.separate_window if self.view_modes.mode == "separate" else self
        if target is not None:
            target.show()
            target.raise_()
            target.activateWindow()

    def _on_view_mode_changed(self, mode: str) -> None:
        self.asset_toolbar.update()
        self.artbook_panel.toolbar.update()
        # Keys like Ctrl+B act on the side with the keyboard focus: keep it on a side you can see
        focus = QApplication.focusWidget()
        if mode == "artbook" and not (focus and self.artbook_panel.isAncestorOf(focus)):
            self.artbook_panel.board.setFocus()
        elif mode in ("asset", "separate") and not (focus and self.asset_panel.isAncestorOf(focus)):
            # The grid, or (an empty library shows the welcome screen instead) the first thing that takes focus
            candidates = [self.list_grid, *self.asset_panel.findChildren(QWidget)]
            target = next(
                (w for w in candidates if w.isVisible() and w.isEnabled() and w.focusPolicy() & Qt.FocusPolicy.TabFocus),
                None,
            )
            if target is not None:
                target.setFocus()

    def _build_window_controls(self, modes: ViewModes) -> QWidget:
        """The View and Settings buttons, at the top right of whichever toolbar is rightmost."""
        controls = QWidget()
        layout = QHBoxLayout(controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.btn_view = ViewSwitchButton(modes)
        layout.addWidget(self.btn_view)
        self.btn_settings = ghost_button("settings", "Settings (Ctrl+,)")
        self.btn_settings.setShortcut(shortcuts.sequence("main.settings"))
        self.btn_settings.clicked.connect(self._open_settings)
        layout.addWidget(self.btn_settings)
        return controls

    def focusNextPrevChild(self, next_child: bool) -> bool:
        """Tab in the asset side goes as you read it: the top bar left to right, then the sidebar, then the grid
        (and the selection bar under it). The focus chain itself follows the order things were made in."""
        current = QApplication.focusWidget()
        if current is None or not self.asset_panel.isVisible() or not self.asset_panel.isAncestorOf(current):
            return super().focusNextPrevChild(next_child)
        order = reading_order(self.control_bar, self.sidebar.panel if self.sidebar.is_open() else None, self.sidebar.content)
        if current not in order:
            return super().focusNextPrevChild(next_child)
        step = order.index(current) + (1 if next_child else -1)
        if not 0 <= step < len(order) and self.artbook_panel.isVisible():
            return super().focusNextPrevChild(next_child)  # (on to the Artbook beside it)
        order[step % len(order)].setFocus(
            Qt.FocusReason.TabFocusReason if next_child else Qt.FocusReason.BacktabFocusReason
        )
        return True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._view_restored:
            # Once the window has its size, so a split gets its proportions right
            self._view_restored = True
            QTimer.singleShot(0, self.view_modes.restore)
            self._find_apps_timer.start()
            QTimer.singleShot(0, self._after_start_browser)
            from core.settings import get_course_window

            if get_course_window()["open"]:  # (it was open when the app quit)
                QTimer.singleShot(0, self.open_courses)

    def _after_start_browser(self) -> None:
        """Pictures sent to the Artbook while the app was closed go on the page now, and the extension's setup
        follows this copy of the app (another folder, a newer version)."""
        self._take_browser_pictures()
        try:
            browser_inbox.refresh_if_needed()
        except OSError as exc:
            crash_log.log_error(f"Browser extension: couldn't refresh its setup: {exc}")

    def _on_browser_arrived(self, message: dict) -> None:
        """The browser extension saved a picture (core.browser_link; on the UI thread: BrowserLinkWorker)."""
        if message.get("op") == "artbook":
            self._take_browser_pictures()
        elif message.get("op") == "unsorted":
            self.artbook_panel.unsorted_arrived()
            self._show_status("Sent from the browser to the Artbook's Unsorted tray (U shows it).")
        elif message.get("op") == "library" and isinstance(message.get("path"), str):
            self._show_status(f"Saved from the browser: {Path(message['path']).name}")

    def _take_browser_pictures(self) -> None:
        pictures = browser_link.take_inbox()
        if pictures:
            self.artbook_sender.send_pictures(pictures)
        links = browser_link.take_inbox_links()
        if links:
            self.artbook_sender.send_links(links)

    def _find_apps(self) -> None:
        run_job(apps.detect, self._on_apps_found)
        run_job(self._refresh_helpers, self._ignore_result)

    @staticmethod
    def _refresh_helpers() -> None:
        """Bring installed Blender / Maya helpers up to date (they run the new one once restarted)."""
        for app_id in ("blender", "maya"):
            app_helpers.refresh(app_id, apps.program(app_id))

    def _on_apps_found(self, found: dict[str, list[str]]) -> None:
        """Installed, moved or removed since last time: the menus and the cards' icons follow."""
        if found != get_found_apps():
            set_found_apps(found)
            apps.load_settings()
            self.thumbnail_manager.forget_app_cards()
            self.list_grid.viewport().update()

    def _build_control_bar(self) -> QWidget:
        """The top bar (quiet: borderless buttons): sidebar, where you are (profile / library or folder), the
        search, More (Open Folder, Refresh, the tools), and the window's View and Settings. Preview and Tag are
        on the selection bar, which shows while files are selected (ui.selection_bar)."""
        bar = QWidget()
        bar.setObjectName("controlBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(4)
        self.control_bar = bar

        # Shows / hides the sidebar
        self.btn_sidebar = ghost_button("menu", "Show / hide the sidebar (Ctrl+B)", checkable=True)
        self.btn_sidebar.clicked.connect(lambda: self.sidebar.toggle())
        layout.addWidget(self.btn_sidebar)
        layout.addSpacing(4)

        # Where you are: the profile (which library: folders, file types, categories, collections; core.profiles)...
        self.btn_profile = ghost_button("profile", "", "")
        self.btn_profile.setProperty("place", True)
        self.btn_profile.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.profile_menu = QMenu(self.btn_profile)
        self.profile_menu.setToolTipsVisible(True)
        self.profile_menu.aboutToShow.connect(self._fill_profile_menu)
        self.btn_profile.setMenu(self.profile_menu)
        layout.addWidget(self.btn_profile)
        self.action_profiles = QAction("Switch Profile", self)
        self.action_profiles.setShortcut(shortcuts.sequence("main.profiles"))
        self.action_profiles.triggered.connect(self.btn_profile.showMenu)
        self.addAction(self.action_profiles)
        place_sep = QLabel("/")
        place_sep.setObjectName("placeSep")
        layout.addWidget(place_sep)

        # ... and what of it is shown: the library (all its folders), a folder opened on its own, or an archive.
        # The main part goes back to the library; the arrow has Open Folder and the library's options.
        self.btn_library = GhostButton()
        self.btn_library.setObjectName("ghostSplit")
        self.btn_library.setProperty("place", True)
        self.btn_library.setText("Library")
        self.btn_library.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_library.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.btn_library.setCursor(Qt.CursorShape.PointingHandCursor)
        set_icon(self.btn_library, "home", size=16)
        self.btn_library.clicked.connect(self._load_library)
        library_menu = QMenu(self.btn_library)
        library_menu.setToolTipsVisible(True)
        self.action_library = library_menu.addAction("Library")
        self.action_library.setToolTip("Show assets from all library folders (Settings > Folders)")
        set_icon(self.action_library, "home")
        self.action_library.triggered.connect(self._load_library)
        self.action_open_folder = QAction("Open Folder...", self)
        set_icon(self.action_open_folder, "folder")
        self.action_open_folder.setToolTip("Browse a single folder without adding it to the library")
        self.action_open_folder.triggered.connect(self._on_choose_folder)
        library_menu.addAction(self.action_open_folder)
        self.action_library_toggle = library_menu.addAction("Add to Library")
        set_icon(self.action_library_toggle, "star")
        self.action_library_toggle.triggered.connect(self._on_toggle_library_folder)
        library_menu.addSeparator()
        self.action_archive_contents = library_menu.addAction("Include Files Inside Archives")
        self.action_archive_contents.setCheckable(True)
        self.action_archive_contents.setChecked(get_archive_contents())
        self.action_archive_contents.setToolTip(
            "Show the files inside archives (ZIP, RAR, 7z) among your other files, marked with a small box.\n"
            "Off: they're only shown when you open an archive (double-click it)."
        )
        set_icon(self.action_archive_contents, "archive")
        self.action_archive_contents.toggled.connect(self._on_archive_contents_toggled)
        self.action_group_sets = library_menu.addAction("Group Texture Sets")
        self.action_group_sets.setCheckable(True)
        self.action_group_sets.setChecked(self.group_sets)
        self.action_group_sets.setToolTip(
            "Show a material's maps (Rock_BaseColor, Rock_Normal, Rock_Roughness ...) as one card.\n"
            "Double-click it for the material on a sphere; drag it to drag all its maps."
        )
        set_icon(self.action_group_sets, "material")
        self.action_group_sets.toggled.connect(self._on_group_sets_toggled)
        self.btn_library.setMenu(library_menu)
        layout.addWidget(self.btn_library)

        # "Back": leaves an opened archive (shown only then)
        self.btn_back = ghost_button("back", "Leave this archive: back to where you were (Backspace)", "Back", 16)
        self.btn_back.clicked.connect(self._leave_archive)
        self.btn_back.hide()
        layout.addWidget(self.btn_back)
        layout.addStretch(1)

        # Search: file names plus tag filter chips (tag:name), AI Search and colours inside it
        self.search_bar = TagSearchBar()
        self.search_bar.setMinimumWidth(280)
        self.search_bar.setMaximumWidth(600)
        self.search_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search_bar.changed.connect(self._on_search_changed)
        self.search_bar.save_requested.connect(self._on_save_search)
        self.search_bar.similar_label = self._similar_label
        self.search_bar.like_label = self._like_label
        self.search_bar.ai_wanted.connect(self._on_ai_wanted)
        self.search_bar.unknown_tag.connect(
            lambda name: self.status_label.setText(f'No tag named "{name}". Create it in Settings > Tags.')
        )
        layout.addWidget(self.search_bar, 3)
        layout.addStretch(1)

        # More: Open Folder, Refresh, and the tools (undo / redo, duplicates, tags, backups)
        self.action_refresh = QAction("Refresh", self)
        set_icon(self.action_refresh, "refresh")
        self.action_refresh.setToolTip("Scan the folders again (changes are also picked up automatically while the app is open)")
        self.action_refresh.triggered.connect(self._rescan_current_folder)
        self.btn_more = ghost_button("more", "More: Open Folder, Refresh, find duplicates, back up or restore your tags")
        self.btn_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_more.setMenu(self._build_more_menu())
        layout.addWidget(self.btn_more)

        # Tag the selected files (Ctrl+T; also on the selection bar and in the right-click menu)
        self.action_tag = QAction("Tag", self)
        self.action_tag.setShortcut(shortcuts.sequence("main.tag"))
        self.action_tag.triggered.connect(lambda: self._open_tag_dialog() if self._selected_assets() else None)
        self.addAction(self.action_tag)

        # The window's View / Settings buttons sit here unless the Artbook is on the right
        self.asset_toolbar_slot = QHBoxLayout()
        self.asset_toolbar_slot.setSpacing(4)
        layout.addLayout(self.asset_toolbar_slot)

        return bar

    def _build_more_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.addAction(self.action_open_folder)
        menu.addAction(self.action_refresh)
        menu.addSeparator()
        self._fill_tools_menu(menu)
        return menu

    def _fill_tools_menu(self, menu: QMenu) -> None:
        # Undo / redo for tags, favorites and ratings; added to the window too, so the keys work anywhere
        self.action_undo = QAction("Undo", self)
        self.action_undo.setShortcut(shortcuts.sequence("main.undo"))
        self.action_undo.triggered.connect(self._on_undo)
        self.action_redo = QAction("Redo", self)
        self.action_redo.setShortcut(shortcuts.sequence("main.redo"))
        self.action_redo.triggered.connect(self._on_redo)
        for action in (self.action_undo, self.action_redo):
            menu.addAction(action)
            self.addAction(action)
        menu.addSeparator()
        self._update_undo_actions()
        self.library_tools.add_to(menu)

    def _update_undo_actions(self) -> None:
        undo, redo = self.undo_history.next_undo(), self.undo_history.next_redo()
        self.action_undo.setEnabled(undo is not None)
        self.action_undo.setText(f"Undo {undo.text}" if undo else "Undo")
        self.action_redo.setEnabled(redo is not None)
        self.action_redo.setText(f"Redo {redo.text}" if redo else "Redo")

    def _on_undo(self) -> None:
        self._run_history(self.undo_history.undo, "undo", "Undid")

    def _on_redo(self) -> None:
        self._run_history(self.undo_history.redo, "redo", "Redid")

    def _run_history(self, action, verb: str, past: str) -> None:
        try:
            step = action()
        except Exception as exc:  # pylint: disable=broad-except
            self.undo_history.clear()  # the library changed underneath (e.g. a restored backup)
            self.status_label.setText(f"Couldn't {verb}: {exc}")
            return
        self.status_label.setText(f"{past} the {step.text}." if step else f"Nothing to {verb}.")

    def _push_tag_undo(self, change: TagChange) -> None:
        files = len(change.asset_ids)
        text = f"tag change on {files} file{'s' if files != 1 else ''}"

        def undo() -> None:
            self.repo.undo_tag_change(change)
            self._after_tags_changed(change.asset_ids)

        def redo() -> None:
            self.repo.redo_tag_change(change)
            self._after_tags_changed(change.asset_ids)

        self.undo_history.push(UndoStep(text, undo, redo))

    def _show_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _on_tags_imported(self) -> None:
        self._after_tags_changed()  # (tags, and the collections)
        self._reload_marks()  # (the export's favorites and ratings)

    def _on_backup_restored(self) -> None:
        self.sidebar_tree.reload_collections()
        self.undo_history.clear()  # undo steps refer to the replaced data
        self._rescan_current_folder()  # file ids may differ in the backup: resync everything

    def _on_duplicates_removed(self) -> None:
        # The library watcher drops them from the grid; rescan if folders aren't all watched
        if not self.library.watcher.is_complete():
            self._rescan_current_folder()

    def _on_save_search(self) -> None:
        query = self.search_bar.query_text()
        if not query:
            return
        name = self.sidebar_tree.save_collection(query)
        if name:
            self.status_label.setText(f'Saved the collection "{name}".')

    def _rebuild_sidebar(self, collapse: bool = False) -> None:
        """Recreate the sidebar rows (the categories changed) and show All Assets. collapse: close
        the categories the user had opened too (another profile's sidebar)."""
        self.sidebar_tree.rebuild(collapse)
        self.filter_mode, self.filter_value = "all", None
        self._update_sidebar_counts()

    def _update_sidebar_counts(self) -> None:
        tag_names = self.library.tag_names() if self.sidebar_tree.uses_tags else {}
        self.sidebar_tree.update_counts(
            self.library.assets, lambda asset: self._marks_of(asset).favorite, self.library.ids, tag_names,
        )

    def _sidebar_row_uses_tags(self) -> bool:
        """The grid shows a sidebar row that picks files by tag (so tagging changes what it shows)."""
        if self.filter_mode == "category":
            return self.filter_value is not None and self.filter_value.uses_tags
        return self.filter_mode == "uncategorized" and self.sidebar_tree.uses_tags

    def _build_grid_view(self) -> QWidget:
        """Build thumbnail grid widget and empty placeholder state."""
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Virtualized: the model only does work (thumbnails, tooltips) for cards on screen
        self.grid_model = AssetListModel(
            lambda asset: self.thumbnail_manager.get_thumbnail(asset, size=self.thumbnail_size),
            self._asset_tooltip,
            self,
            file_for=self._drag_file,
        )
        self.list_grid = GridView()  # (cards glide into place when the window is resized)
        self.list_grid.setObjectName("assetGrid")
        self.list_grid.setViewMode(QListView.ViewMode.IconMode)
        self.list_grid.setModel(self.grid_model)
        self._apply_grid_size()
        self.list_grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_grid.setMovement(QListView.Movement.Static)
        self.list_grid.setUniformItemSizes(True)
        self.list_grid.setLayoutMode(QListView.LayoutMode.Batched)  # big libraries lay out without freezing
        self.list_grid.setBatchSize(500)
        self.list_grid.setWordWrap(True)
        self.list_grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # Drag files out to Explorer, Blender, Photoshop, Unreal... (copies; the library keeps its files)
        self.list_grid.setDragEnabled(True)
        self.list_grid.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.list_grid.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.list_grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_grid.customContextMenuRequested.connect(self._show_context_menu)
        self.list_grid.doubleClicked.connect(self._on_item_double_clicked)
        self.list_grid.selectionModel().selectionChanged.connect(self._on_item_selection_changed)
        self.list_grid.setItemDelegate(AssetCardDelegate(self._marks_for_index, self.list_grid))
        # Favorite / rating keys: caught before the grid's type-to-find uses the letters and digits
        self.list_grid.installEventFilter(self)

        # Empty state label shown when no assets are present
        self.lbl_empty_state = QLabel(
            "No assets to display.\nClick 'Open Folder' to scan 3D models, textures, or documents."
        )
        self.lbl_empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_state.setObjectName("emptyState")

        self.welcome_panel = self._build_welcome_panel()

        layout.addWidget(self.welcome_panel)
        layout.addWidget(self.lbl_empty_state)
        layout.addWidget(self.list_grid)
        self.list_grid.hide()

        # The selected files' main actions, floating at the bottom while any are selected
        self.selection_bar = SelectionBar(container, SelectionActions(
            preview=self._open_viewer_for_selected,
            tag=self._open_tag_dialog_for_selection,
            favorite=self._toggle_favorite,
            fill_send_menu=self._fill_selection_send_menu,
            find_similar=self._find_similar_selected,
            more_menu=self._selection_menu,
            clear=self.list_grid.clearSelection,
        ))
        self.welcome_panel.hide()

        return container

    def _build_welcome_panel(self) -> QWidget:
        """First run (no library folders yet): what the app does and how to start."""
        panel = QWidget()
        panel.setObjectName("welcomePanel")
        outer = QVBoxLayout(panel)
        outer.addStretch(1)
        box = QVBoxLayout()
        box.setSpacing(12)
        title = QLabel(f"Welcome to {APP_NAME}")
        title.setObjectName("welcomeTitle")
        text = QLabel(
            "Point it at the folders where you keep 3D models, textures, videos and documents. "
            "They're scanned with all their subfolders into one searchable library. "
            "Nothing is moved or changed."
        )
        text.setObjectName("welcomeText")
        text.setWordWrap(True)
        for label in (title, text):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        btn_add = QPushButton("+ Add Library Folder...")
        btn_add.setObjectName("primaryBtn")
        btn_add.setToolTip("Pick a folder; it's scanned now and every time the app starts")
        btn_add.clicked.connect(self._on_welcome_add_folder)
        btn_browse = QPushButton("Just Browse a Folder...")
        btn_browse.setToolTip("Look at one folder without adding it to the library")
        btn_browse.clicked.connect(self._on_choose_folder)
        buttons.addWidget(btn_add)
        buttons.addWidget(btn_browse)
        buttons.addStretch(1)
        box.addLayout(buttons)

        tips = QLabel(
            "Space preview  •  Ctrl+T tag  •  F favorite  •  1-5 rate  •  drag files into other apps  •  "
            "hover over the search box for search tricks  •  all shortcuts: Settings > Shortcuts"
        )
        tips.setObjectName("hintLabel")
        tips.setWordWrap(True)
        tips.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addSpacing(8)
        box.addWidget(tips)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addLayout(box, 3)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)
        return panel

    def _on_welcome_add_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Add a Library Folder", str(Path.home()))
        if chosen:
            set_scan_folders(get_scan_folders() + [Path(chosen)])
            self._load_library()

    def _apply_grid_size(self) -> None:
        """Size grid cells around the thumbnail size (room for the card padding and file name)."""
        size = self.thumbnail_size
        self.list_grid.setIconSize(QSize(size, size))
        self.list_grid.setGridSize(QSize(size + 35, size + 50))

    def _build_status_bar(self) -> None:
        """Build the bottom status bar."""
        status_bar = QStatusBar(self)
        self.setStatusBar(status_bar)

        self.status_label = QLabel("Ready")
        self.status_info = QLabel("0 assets")
        self.status_info.setObjectName("mutedLabel")

        status_bar.addWidget(self.status_label, 1)
        status_bar.addPermanentWidget(self.status_info)

    # ------------------------------------------------------------------
    # Library Folders & Settings
    # ------------------------------------------------------------------
    def _load_library(self) -> None:
        """Switch to library mode and scan every configured library folder."""
        self.browse_folder = None
        self.archive_return = None
        self._update_library_controls()
        folders = [f for f in get_scan_folders() if f.is_dir()]
        if folders:
            if not self.library.assets:
                # First load: show last session's library right away while the real scan runs
                snapshot = load_snapshot(folders, get_file_extensions(), get_archive_contents())
                if snapshot is not None:
                    self._show_snapshot(*snapshot)
            self._start_scan(folders, save_snapshot=True)
        else:
            self.library.clear()
            self._update_sidebar_counts()
            self._refresh_grid_display()
            self.status_label.setText("No library folders set. Add folders in Settings > Folders.")

    # ------------------------------------------------------------------
    # Profiles (core.profiles): each has its own folders, file types, categories and collections
    # ------------------------------------------------------------------
    def _show_profile(self) -> None:
        """The profile button and the window title name the profile in use."""
        name = profiles.current_profile().name
        self.btn_profile.setToolTip(
            f"Profile: {name}. Switch profile: each has its own folders, file types, categories and "
            "collections (Ctrl+Shift+P)"
        )
        several = len(profiles.list_profiles()) > 1
        self.setWindowTitle(f"{APP_NAME} - {name}" if several else APP_NAME)
        self.asset_toolbar.set_text(self.btn_profile, name)

    def _fill_profile_menu(self) -> None:
        menu = self.profile_menu
        menu.clear()
        current = profiles.current_profile().id
        for profile in profiles.list_profiles():
            action = menu.addAction(profile.name)
            action.setCheckable(True)
            action.setChecked(profile.id == current)
            action.setToolTip("The profile in use" if profile.id == current else f"Show the {profile.name} profile's library")
            action.triggered.connect(lambda _checked=False, chosen=profile.id: self.switch_profile(chosen))
        menu.addSeparator()
        action_new = menu.addAction("New Profile...")
        set_icon(action_new, "profile")
        action_new.setToolTip("Make a profile: its own folders, file types, categories and collections")
        action_new.triggered.connect(self._new_profile)
        action_manage = menu.addAction("Manage Profiles...")
        set_icon(action_manage, "settings")
        action_manage.setToolTip("Rename, duplicate or delete profiles, or put one on the desktop (Settings > Profiles)")
        action_manage.triggered.connect(self._manage_profiles)

    def _new_profile(self) -> None:
        profile = ask_new_profile(self)
        if profile is not None:
            self.switch_profile(profile.id)
            if not get_scan_folders():
                self.status_label.setText(f'Made the profile "{profile.name}". Add its folders in Settings > Folders.')

    def _manage_profiles(self) -> None:
        self._open_settings(page="Profiles")

    def switch_profile(self, profile_id: str) -> None:
        """Show another profile's library: its folders, categories and collections."""
        if profile_id == profiles.current_profile().id and profile_id == self._profile_id:
            return
        try:
            profile = profiles.switch_profile(profile_id)
        except profiles.ProfileError as exc:
            QMessageBox.warning(self, "Can't Switch Profile", str(exc))
            return
        self._follow_profile()
        self.status_label.setText(f'Switched to the profile "{profile.name}".')

    def _follow_profile(self) -> None:
        """Show the profile in use now (switched here, or in another copy of the app)."""
        self._profile_id = profiles.current_profile().id
        self._show_profile()
        self.library.reset()
        self.search_bar.set_query_text("")
        self._tag_match_ids = None
        self._query = parse_query("")
        self._rebuild_sidebar(collapse=True)
        self._refresh_grid_display()
        self._load_library()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            # Another copy of the app switched profile meanwhile: they share the settings file
            if profiles.current_profile().id != self._profile_id:
                self._follow_profile()

    def _update_library_controls(self) -> None:
        """Update the path field and library buttons for the current mode."""
        in_library_mode = self.browse_folder is None
        toggle = self.action_library_toggle
        if self.btn_back.isVisibleTo(self) != (self.archive_return is not None):
            self.btn_back.setVisible(self.archive_return is not None)
            self.asset_toolbar.update()  # (the toolbar's contents changed)
        if self.archive_return is not None:
            archive = self.archive_return.archive
            self._show_place(archive.name, "archive")
            toggle.setText("Add to Library")
            toggle.setToolTip("An archive can't be a library folder; its files are part of the library's folder")
            toggle.setEnabled(False)
            set_icon(toggle, "star")
            self.btn_library.setToolTip(
                f"Inside {archive}\nBack or Backspace returns to where you were; click here for your library."
            )
        elif in_library_mode:
            folders = get_scan_folders()
            self._show_place("Library", "home")
            listed = "\n".join(f"    {f}" for f in folders) or "    (none yet: Settings > Folders)"
            self.btn_library.setToolTip(
                "Showing your library: every folder in Settings > Folders. Click to scan it again.\n"
                f"{listed}\nThe arrow: Open Folder to look at another folder, and the library's options."
            )
            toggle.setText("Add to Library")
            toggle.setToolTip("Open a folder first (Open Folder), then add it here")
            toggle.setEnabled(False)
            set_icon(toggle, "star")
        else:
            self._show_place(self.browse_folder.name or str(self.browse_folder), "folder")
            toggle.setEnabled(True)
            if is_scan_folder(self.browse_folder):
                toggle.setText("Remove from Library")
                toggle.setToolTip("This folder is in the library; stop scanning it on startup")
                set_icon(toggle, "close")
                state = "This folder is in the library."
            else:
                toggle.setText("Add to Library")
                toggle.setToolTip("Add this folder to the library so it's scanned on startup")
                set_icon(toggle, "star")
                state = "This folder isn't in the library."
            self.btn_library.setToolTip(
                f"{self.browse_folder}\n{state} The arrow adds or removes it.\n"
                "Click for your library (every folder in Settings > Folders)."
            )
        # Highlighted while the library is what's shown
        self.btn_library.setProperty("active", in_library_mode)
        self.btn_library.style().unpolish(self.btn_library)
        self.btn_library.style().polish(self.btn_library)

    def _show_place(self, label: str, icon: str) -> None:
        """The place button: what's shown (Library, a folder's name, an archive's name)."""
        set_icon(self.btn_library, icon, size=16)
        self.asset_toolbar.set_text(self.btn_library, label)

    def _on_toggle_library_folder(self) -> None:
        """Add or remove the browsed folder from the library folders."""
        if self.browse_folder is None:
            return
        folders = get_scan_folders()
        if is_scan_folder(self.browse_folder):
            target = self.browse_folder.resolve()
            set_scan_folders([f for f in folders if f.resolve() != target])
            self.status_label.setText(f"Removed '{self.browse_folder}' from the library.")
        else:
            set_scan_folders(folders + [self.browse_folder])
            self.status_label.setText(f"Added '{self.browse_folder}' to the library.")
        self._update_library_controls()

    def _open_settings(self, page: str = "") -> None:
        """Open the settings dialog (at a page, if given) and apply any saved changes."""
        dialog = SettingsDialog(self, artbook=self.artbook_panel)
        if page:
            dialog.show_page(page)
        accepted = dialog.exec() == SettingsDialog.DialogCode.Accepted
        # Free it (a child of the window): each one kept would be restyled on every theme change
        dialog.deleteLater()  # (it can't close while moving pages or updating, so nothing is left running)
        if dialog.page_tags.changed or dialog.rules_tagged:
            self._after_tags_changed()
        if not accepted:
            return
        if dialog.profiles_changed:
            self._show_profile()
            self.sidebar_tree.reload_collections()  # (a deleted profile's are gone)

        if dialog.thumbnail_size_changed:
            self.thumbnail_size = get_thumbnail_size()
            self._apply_grid_size()

        if dialog.model_thumbnails_changed:
            self.thumbnail_manager.render_models = get_model_view()["thumbnails"]
        if dialog.alpha_relief_changed:
            self.thumbnail_manager.alpha_relief = get_model_view()["alpha_relief"]

        if dialog.thumbnail_size_changed or dialog.model_thumbnails_changed or dialog.alpha_relief_changed:
            # Thumbnails bake in the size, so regenerate them (a new theme already did: _on_theme_changed)
            self.thumbnail_manager.clear_cache()
            self._refresh_grid_display()

        if dialog.categories_changed:
            self._rebuild_sidebar()
            self._refresh_grid_display()

        if dialog.archives_changed:
            self.action_archive_contents.blockSignals(True)  # (saved already: only the tick follows)
            self.action_archive_contents.setChecked(get_archive_contents())
            self.action_archive_contents.blockSignals(False)
            self.thumbnail_manager.clear_cache()  # (cards that said "Install 7-Zip")

        if dialog.apps_changed:
            self.thumbnail_manager.forget_app_cards()
            self.list_grid.viewport().update()

        if dialog.folders_changed or dialog.extensions_changed or dialog.archives_changed:
            if self.browse_folder is None:
                self._load_library()
            else:
                self._update_library_controls()
                if dialog.extensions_changed or dialog.archives_changed:
                    self._start_scan([self.browse_folder])

    # ------------------------------------------------------------------
    # Folder Scanning & Data Loading
    # ------------------------------------------------------------------
    def _on_choose_folder(self) -> None:
        """Prompt user with directory picker dialog and scan that single folder."""
        start = (self.browse_folder.parent if self.archive_return else self.browse_folder) or next(iter(get_scan_folders()), Path.home())
        chosen_dir = QFileDialog.getExistingDirectory(
            self, "Select Folder Containing 3D Assets & Textures", str(start)
        )
        if chosen_dir:
            self.browse_folder = Path(chosen_dir)
            self.archive_return = None
            self._update_library_controls()
            self._start_scan([self.browse_folder])

    def _rescan_current_folder(self) -> None:
        """Rescan the browsed folder, or all library folders."""
        if self.browse_folder is not None:
            self._start_scan([self.browse_folder])
        else:
            self._load_library()

    def _show_snapshot(self, assets: list[AssetItem], ids: dict[str, int]) -> None:
        self.library.show_snapshot(assets, ids)
        self._update_sidebar_counts()
        self._refresh_grid_display()

    def _on_snapshot_details(self) -> None:
        self._update_sidebar_counts()
        self._reload_tag_suggestions()
        if self._sidebar_row_uses_tags():
            self._refresh_grid_display(keep_view=True)  # (the tags it picks files by just arrived)
        else:
            self.list_grid.viewport().update()

    def _start_scan(self, folders: list[Path], save_snapshot: bool = False) -> None:
        """Scan directories in a background thread to keep UI snappy."""
        if self.archive_return is not None and folders == [self.browse_folder]:
            self.status_label.setText(f"Opening {folders[0].name}...")
        elif len(folders) == 1:
            self.status_label.setText(f"Scanning '{folders[0]}'...")
        else:
            self.status_label.setText(f"Scanning {len(folders)} library folders...")
        self.action_open_folder.setEnabled(False)
        self.action_refresh.setEnabled(False)
        self.library.start_scan(folders, get_file_extensions(), save_snapshot=save_snapshot)

    def _on_scan_finished(self, report: ScanReport) -> None:
        """Show a finished scan: sidebar counts, the status line, and the grid."""
        self._opening_archive = False
        self.action_open_folder.setEnabled(True)
        self.action_refresh.setEnabled(True)
        self._update_sidebar_counts()
        self._reload_tag_suggestions()

        assets = report.assets
        models = sum(1 for a in assets if a.is_3d_model)
        textures = sum(1 for a in assets if a.is_texture)
        docs = sum(1 for a in assets if a.is_document)
        videos = sum(1 for a in assets if a.is_video)
        zips = sum(1 for a in assets if a.is_archive)
        app_files = sum(1 for a in assets if a.is_app_file)
        other = len(assets) - models - textures - docs - videos - zips - app_files
        summary = f"{models} 3D models, {textures} textures, {docs} documents, {videos} videos"
        if zips:
            summary += f", {zips} archives"
        if app_files:
            summary += f", {app_files} app files"
        inside = sum(1 for a in assets if a.in_archive)
        if inside and self.archive_return is None:
            summary += f" ({inside} of them inside archives)"
        if other:
            summary += f", {other} other"
        self.status_label.setText(f"Loaded {len(assets)} assets ({summary})")
        if report.relinked:
            moved = report.relinked
            self.status_label.setText(
                f"Loaded {len(assets)} assets. Kept the tags of {moved} moved or renamed file{'s' if moved != 1 else ''}."
            )
        if report.error:
            self.status_label.setText(f"Loaded {len(assets)} assets; tags unavailable: {report.error}")
            if is_damage_error(report.error):
                # (once the window is up: a dialog from inside this signal would block the scan's hand-over)
                QTimer.singleShot(0, lambda error=report.error: self.library_tools.offer_restore(error))
        elif not self._daily_backup_started:
            self._daily_backup_started = True
            self.library_tools.back_up_daily()  # (after the first scan: it doesn't compete with startup)
        self.status_info.setText(f"{len(assets)} assets")

        if self.search_bar.has_tag_filters():
            self._run_tag_search()  # asset ids may have changed
        elif report.unchanged and report.had_files:
            # Nothing changed since the snapshot (or the last scan): keep the grid as it is
            self.list_grid.viewport().update()
        else:
            self._refresh_grid_display(keep_view=report.same_files or report.overlap)

    def _on_scan_failed(self, error_msg: str) -> None:
        """Handle scanning failure."""
        self._opening_archive = False
        self.action_open_folder.setEnabled(True)
        self.action_refresh.setEnabled(True)
        self.status_label.setText(f"Scan failed: {error_msg}")

    def _on_files_edited(self, paths: list[str]) -> None:
        for path_str in paths:
            self.thumbnail_manager.invalidate(path_str)  # edited since it was last drawn

    def _on_live_update(self, update: LiveUpdate) -> None:
        """Files were added, removed or edited while the app is open."""
        self._update_sidebar_counts()
        self._reload_tag_suggestions()
        if self.search_bar.has_tag_filters():
            self._run_tag_search()
        else:
            self._refresh_grid_display(keep_view=True)
        parts = [f"{update.added} added" if update.added else "", f"{update.removed} removed" if update.removed else ""]
        summary = ", ".join(p for p in parts if p) or "files changed"
        self.status_label.setText(f"Library updated: {summary}.")
        self.status_info.setText(f"{len(self.library.assets)} assets")

    def _on_live_update_failed(self, error: str) -> None:
        self.status_label.setText(f"Couldn't update the library: {error}. Click Refresh to rescan.")

    # ------------------------------------------------------------------
    # Filtering & Grid Rendering
    # ------------------------------------------------------------------
    def _on_sidebar_row(self, mode: str, shows: Optional[RowFilter]) -> None:
        """A sidebar category or group was clicked: show its files."""
        self.filter_mode, self.filter_value = mode, shows
        self._refresh_grid_display()
        self.sidebar.close_if_floating()

    def _on_collection_chosen(self, saved: SavedSearch) -> None:
        """A saved search: show it across the whole library."""
        self.filter_mode, self.filter_value = "all", None
        self.search_bar.set_query_text(saved.query)
        self.sidebar.close_if_floating()

    def _on_search_changed(self) -> None:
        """Filter the grid as the search text or tag chips change."""
        self._query = parse_query(self.search_bar.text())
        self._ai_words = self._query.text.strip() if self.search_bar.ai_on() else ""
        if self.search_bar.ai_on():  # (the words describe the pictures: they don't filter file names)
            self._query = dataclasses.replace(self._query, text="", words=[])
            self._ai_timer.start()
            from ui.library_state import ai_ready

            if not ai_ready() and not self._ai_offering:  # (a saved search with it on, after it was removed)
                self._ai_offering = True
                QTimer.singleShot(0, self._offer_ai)
        if self._query.errors:
            self.status_label.setText(
                f"Didn't understand {', '.join(self._query.errors)}. Hover over the search box for examples."
            )
        elif self._query.uses_meta and self.library.meta_todo:
            self.status_label.setText(f"Still reading file details ({self.library.meta_todo} left); results will fill in.")
        elif self._ai_key() is not None:
            self._show_ai_status()
        elif self._query_uses_looks() and self.library.looks_todo:
            self.status_label.setText(
                f"Still looking at pictures ({self.library.looks_todo:,} left: colours and look-alikes); results will fill in."
            )
        self._check_similar_picture()
        if self.search_bar.has_tag_filters():
            self._run_tag_search()
        else:
            self._tag_match_ids = None
            self._refresh_grid_display()

    def _run_tag_search(self) -> None:
        """Query the tag database off the UI thread; only the newest query's result is used."""
        self._tag_search_generation += 1
        generation = self._tag_search_generation
        query = self.search_bar.tag_query()  # (file names are matched with the other filters)
        run_in_background(
            self.repo,
            lambda repo: repo.find_assets(query.all_of, query.any_of, query.none_of),
            partial(self._on_tag_search_done, generation),
            lambda error: self.status_label.setText(f"Tag search failed: {error}"),
        )

    def _on_tag_search_done(self, generation: int, asset_ids: set[int]) -> None:
        if generation != self._tag_search_generation or not self.search_bar.has_tag_filters():
            return  # a newer search is running, or the filters were cleared meanwhile
        self._tag_match_ids = asset_ids
        self._refresh_grid_display()

    def _get_filtered_assets(self) -> list[AssetItem]:
        """The files to show: the sidebar row, tag matches (found in SQL by _run_tag_search), name words
        and detail filters (core.asset_filter); with AI Search or More Like This, those of them that match,
        best first."""
        similar = self._similar_matches()
        assets = filter_assets(
            self.library.assets, mode=self.filter_mode, row=self.filter_value, categorized=self.sidebar_tree.categorized,
            tag_names=self.library.tag_names() if self._sidebar_row_uses_tags() else {},
            tag_matches=self._tag_match_ids, query=self._query,
            ids=self.library.ids, marks=self.library.marks, meta=self.library.meta,
            looks=self.library.looks, similar=similar,
        )
        key = self._ai_key() if similar is None else None
        return assets if key is None else self._ai_order(assets, key)

    # ------------------------------------------------------------------
    # AI Search and More Like This (core.ai_search; the vectors are read by the library in the background)
    # ------------------------------------------------------------------
    def _ai_key(self) -> Optional[tuple]:
        """What the AI orders the grid by: ("like", id), ("text", words), or None."""
        like = self.search_bar.like_id()
        if like is not None:
            return ("like", like)
        return ("text", self._ai_words) if self._ai_words else None

    def _ai_order(self, assets: list[AssetItem], key: tuple) -> list[AssetItem]:
        """The files (already filtered) that match, best first. While a search's words are being read, the
        last result stays."""
        ids = self.library.ids
        allowed = frozenset(i for i in (ids.get(str(a.path)) for a in assets) if i is not None)
        cache = self._ai_cache
        if cache is not None and cache[:3] == (key, self._vectors_seen, allowed):
            matches = cache[3]
        elif key[0] == "like":
            matches = ai_search.more_like(self.library.vectors, key[1], allowed) or {key[1]: 0.0}
        elif (vector := self._text_vectors.get(key[1])) is not None:
            matches = ai_search.search(self.library.vectors, vector, allowed)
        else:
            matches = cache[3] if cache is not None and cache[0][0] == "text" else {}
            return sorted((a for a in assets if ids.get(str(a.path)) in matches), key=lambda a: matches[ids[str(a.path)]])
        self._ai_cache = (key, self._vectors_seen, allowed, matches)
        return sorted((a for a in assets if ids.get(str(a.path)) in matches), key=lambda a: matches[ids[str(a.path)]])

    def _show_ai_status(self) -> None:
        from ui.library_state import ai_ready

        if not ai_ready():
            self.status_label.setText("AI Search isn't downloaded: click the AI button to download it.")
            return
        key = self._ai_key()
        left = self.library.vectors_todo
        more = f" Still reading files for it ({left:,} left); results fill in." if left else ""
        if key is not None and key[0] == "text" and key[1] not in self._text_vectors:
            self.status_label.setText("AI Search: reading what you typed..." + more)
        elif key is not None and key[0] == "like" and key[1] not in self.library.vectors:
            self.status_label.setText("More Like This: reading the file..." + more)
        elif key is not None:
            what = "AI Search" if key[0] == "text" else "More Like This"
            self.status_label.setText(f"{what}: the closest matches, best first." + more)

    def _ensure_ai_search(self) -> bool:
        """AI Search is there (downloaded now if the user agrees; the library starts reading files then)."""
        from ui.ai_download import ensure_tool
        from ui.library_state import ai_ready

        if ai_ready():
            return True
        if not ensure_tool("search", self):
            return False
        self.library.start_ai_indexing()
        return True

    def _on_ai_wanted(self) -> None:
        """The AI button was turned on."""
        if not self._ensure_ai_search():
            self.search_bar.set_ai(False)
            return
        self._ask_text_vector()
        self._show_ai_status()

    def _offer_ai(self) -> None:
        self._on_ai_wanted()
        self._ai_offering = False

    def _ask_text_vector(self) -> None:
        """Ask the helper for the vector of the words searched for (one at a time; the newest wins)."""
        from ui.library_state import ai_ready

        words = self._ai_words
        if not words or words in self._text_vectors or self._ai_asking is not None or not ai_ready():
            return
        self._ai_asking = words
        run_job(lambda: ai_helper.text_vector(words), lambda vector: self._on_text_vector(words, vector),
                lambda message: self._on_text_vector(words, None, message))

    def _on_text_vector(self, words: str, vector, error: str = "") -> None:
        self._ai_asking = None
        if vector is not None:
            if len(self._text_vectors) > 200:
                self._text_vectors.clear()
            self._text_vectors[words] = vector
        if self._ai_words != words:  # (typed on meanwhile)
            self._ask_text_vector()
            return
        if vector is None:
            self.status_label.setText(error)
            return
        self._refresh_grid_display()
        self._show_ai_status()

    def _on_vectors_loaded(self) -> None:
        self._vectors_seen += 1
        if self._ai_key() is not None and (self.library.vectors_todo == 0 or self._vectors_seen % 5 == 0):
            self._refresh_grid_display(keep_view=True)  # (every few batches: the grid doesn't jump about)
            self._show_ai_status()

    def _on_ai_failed(self, message: str) -> None:
        self.status_label.setText(f"AI Search stopped reading files: {message}")

    def _like_label(self, asset_id: int) -> str:
        name = next((Path(path).name for path, i in self.library.ids.items() if i == asset_id), None)
        return f"More like {name}" if name else "More like a file"

    def _more_like(self, asset: AssetItem) -> None:
        """Right-click > More Like This: the file and the files with the same kind of content."""
        if asset.texture_set is not None:
            asset = asset.texture_set.cover
        if not self._ensure_ai_search():
            return
        asset_id = self.library.id_of(asset)
        if asset_id is None:
            self.status_label.setText("More Like This works on files in the library (this one isn't in its database).")
            return
        self.filter_mode, self.filter_value = "all", None
        self.search_bar.set_query_text(f"like:{asset_id}")
        if asset_id not in self.library.vectors:
            self.status_label.setText(f"Reading {asset.name}...")
            self.library.vector_now(asset, self._on_like_read)

    def _on_like_read(self, vector) -> None:
        self._vectors_seen += 1
        if vector is None:
            self.status_label.setText("This file couldn't be read for AI Search (a model needs its thumbnail made first).")
        self._refresh_grid_display()
        if vector is not None:
            self._show_ai_status()

    def _tag_suggestions(self, asset_ids: list[int]) -> list[str]:
        """Tags of the files most like these (AI Search), for the tag window."""
        if not len(self.library.vectors):
            return []
        tags_of = {i: [t.name for t in tags if not t.is_default] for i, tags in self.library.tags.items()}
        return ai_search.suggest_tags(self.library.vectors, asset_ids[:50], tags_of)

    def _remove_background_selected(self) -> None:
        """Right-click > Remove Background...: a cut-out beside each selected picture."""
        from ui.batch_dialogs import CutoutDialog

        pictures = [a for a in self._selected_files() if a.is_texture]
        if not pictures:
            return
        dialog = CutoutDialog(pictures, self)
        dialog.exec()
        made = list(dialog.created)
        dialog.deleteLater()
        if made:
            self.status_label.setText(f"Made {len(made)} cut-out{'s' if len(made) != 1 else ''} (the originals are as they were).")
            self.library.rescan_folders(sorted({path.parent for path in made}))

    def _on_details_loaded(self) -> None:
        if self._query.uses_meta:
            self._refresh_grid_display(keep_view=True)

    # ------------------------------------------------------------------
    # Colours and look-alikes (core.picture_look, read by the library in the background)
    # ------------------------------------------------------------------
    def _query_uses_looks(self) -> bool:
        return self._query.uses_looks or self.search_bar.similar_id() is not None

    def _on_looks_loaded(self) -> None:
        self._looks_seen += 1
        if self._query_uses_looks():
            self._refresh_grid_display(keep_view=True)

    def _library_looks(self):
        """(ids by path, looks by id) for Tools > Find Look-alikes."""
        return self.library.ids, self.library.looks

    def _similar_matches(self) -> Optional[dict[int, float]]:
        """Find Similar: {id: closeness} of the picture (0) and its look-alikes, or None when it's off."""
        target = self.search_bar.similar_id()
        if target is None:
            return None
        cache = self._similar_cache
        if cache is not None and cache[:2] == (target, self._looks_seen):
            return cache[2]
        look = self.library.looks.get(target)
        matches = {target: 0.0}
        if look is not None:
            matches.update({i: 1.0 + score for i, score in find_similar(look, self.library.looks, exclude=target).items()})
        self._similar_cache = (target, self._looks_seen, matches)
        return matches

    def _similar_label(self, asset_id: int) -> str:
        name = next((Path(path).name for path, i in self.library.ids.items() if i == asset_id), None)
        return f"Similar to {name}" if name else "Similar picture"

    def _find_similar(self, asset: AssetItem) -> None:
        """Right-click > Find Similar: the picture and its look-alikes, from the whole library."""
        asset_id = self.library.id_of(asset)
        if asset_id is None:
            self.status_label.setText("Find Similar works on files in the library (this one isn't in its database).")
            return
        self.filter_mode, self.filter_value = "all", None
        self.search_bar.set_query_text(f"similar:{asset_id}")
        if self.library.looks.get(asset_id) is None:
            self.status_label.setText(f"Looking at {asset.name}...")
            self.library.look_now(asset, self._on_similar_picture_read)

    def _on_similar_picture_read(self, _look) -> None:
        self._looks_seen += 1
        self._check_similar_picture()
        self._refresh_grid_display(keep_view=True)

    def _check_similar_picture(self) -> None:
        """Say what Find Similar found, or why it can't compare the picture."""
        target = self.search_bar.similar_id()
        if target is None:
            return
        look = self.library.looks.get(target)
        if look is None:
            return  # (being looked at)
        if not look.comparable:
            self.status_label.setText(
                "This picture is one flat colour, or couldn't be read: there's nothing to compare it by."
            )
            return
        found = len(self._similar_matches() or {}) - 1
        more = f" More may appear: {self.library.looks_todo:,} pictures are still to be looked at." if self.library.looks_todo else ""
        self.status_label.setText(
            (f"Found {found} look-alike{'s' if found != 1 else ''}, closest first." if found else "No look-alikes found.") + more
        )

    def _search_color(self, word: str) -> None:
        """Right-click > Search by Its Colours: pictures with that colour, from the whole library."""
        self.filter_mode, self.filter_value = "all", None
        self.search_bar.set_query_text(f"color:{word}")

    def _add_folder_rule(self, asset: AssetItem) -> None:
        """Right-click > Folder Rule...: make (or change) the rule for the file's folder."""
        from ui.folder_rules_dialog import edit_rule

        real = asset.archive.archive if asset.in_archive else asset.path
        result = edit_rule(self.repo, folder_rules.load(), self, folder=str(Path(real).parent))
        if result is None:
            return
        rules, rule, tag_existing = result
        folder_rules.save(rules)
        tagged = self.repo.apply_folder_rule(rule) if tag_existing else 0
        self._after_tags_changed()
        done = f" Tagged {tagged:,} file{'s' if tagged != 1 else ''} already there." if tagged else ""
        self.status_label.setText(f"Files added to {rule.folder} will be tagged {', '.join(rule.tags)}.{done}")

    def _refresh_grid_display(self, keep_view: bool = False) -> None:
        """Show the currently filtered assets in the grid.

        keep_view: keep the selection and scroll position (for live library updates).
        """
        selected = {str(a.path) for a in self._selected_assets()} if keep_view else set()
        current = self.list_grid.currentIndex().data(ASSET_ROLE) if keep_view else None
        scroll = self.list_grid.verticalScrollBar().value() if keep_view else 0
        self._fill_grid()
        if keep_view:
            self._select_paths(selected, current)
            self.list_grid.verticalScrollBar().setValue(scroll)

    def _select_paths(self, paths: set[str], current: Optional[AssetItem] = None) -> None:
        selection = QItemSelection()
        for path in paths:
            row = self.grid_model.row_of(path)
            if row is not None:
                index = self.grid_model.index(row)
                selection.select(index, index)
        model = self.list_grid.selectionModel()
        model.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        row = self.grid_model.row_of(str(current.path)) if current is not None else None
        if row is not None:
            model.setCurrentIndex(self.grid_model.index(row), QItemSelectionModel.SelectionFlag.NoUpdate)

    def _fill_grid(self) -> None:
        filtered = self._get_filtered_assets()
        if self.group_sets and self.search_bar.similar_id() is None and self._ai_key() is None:  # (they list single files)
            filtered = group_into_sets(filtered, self._texture_sets())
        self.grid_model.set_assets(filtered)

        first_run = not self.library.assets and self.browse_folder is None and not get_scan_folders()
        self.welcome_panel.setVisible(first_run)
        if not filtered:
            self.list_grid.hide()
            self.lbl_empty_state.setVisible(not first_run)
            if self.archive_return is not None and not self.library.assets:
                name = self.archive_return.archive.name
                known = archives.known_listing(self.archive_return.archive)
                if self._opening_archive:
                    text = f"Opening {name}..."
                elif not self.archive_return.archive.is_file():
                    text = f"{name} isn't there any more.\nBack (Backspace) returns."
                elif known is not None and known.error:
                    text = f"Couldn't look inside {name}.\n{known.error}\nBack (Backspace) returns."
                else:
                    text = f"Nothing to show inside {name}: none of its files are of the types you scan.\nBack (Backspace) returns."
                self.lbl_empty_state.setText(text)
            elif not self.library.assets:
                self.lbl_empty_state.setText(
                    "No assets found.\nAdd library folders in Settings > Folders, or click 'Open Folder'."
                )
            else:
                self.lbl_empty_state.setText(
                    "No assets match the active filter."
                )
            self.status_info.setText("0 assets shown")
            return

        self.lbl_empty_state.hide()
        self.list_grid.show()
        self.status_info.setText(f"{len(filtered)} of {len(self.library.assets)} assets shown")

    def _texture_sets(self) -> list[TextureSet]:
        """The texture sets among the library's files (found again when the files change)."""
        assets = self.library.assets
        key = (id(assets), len(assets))
        if self._sets_cache is None or self._sets_cache[:2] != key:
            self._sets_cache = (*key, find_sets(assets))
        return self._sets_cache[2]

    def _on_group_sets_toggled(self, group: bool) -> None:
        self.group_sets = group
        set_group_texture_sets(group)
        self._refresh_grid_display()

    def _marks_of(self, asset: AssetItem) -> Marks:
        if asset.texture_set is not None:  # a set: a favorite if any of its maps is, rated as its best
            marks = [self.library.marks_of(a) for a in asset.texture_set.assets]
            return Marks(any(m.favorite for m in marks), max(m.rating for m in marks))
        return self.library.marks_of(asset)

    def _known_alpha(self, asset: AssetItem) -> Optional[bool]:
        """Whether an image is an alpha, if its details have been read (for its thumbnail)."""
        meta = self.library.meta_of(asset)
        return meta.alpha if meta is not None else None

    def _marks_for_index(self, index) -> Marks:
        asset = index.data(ASSET_ROLE)
        return self._marks_of(asset) if asset is not None else NO_MARKS

    def _asset_tooltip(self, asset: AssetItem) -> str:
        if asset.texture_set is not None:
            texture_set = asset.texture_set
            maps = "<br>".join(html.escape(line) for line in texture_set.describe().splitlines())
            where = texture_set.assets[0]
            place = f"Inside: {html.escape(where.archive.archive.name)}" if where.in_archive else f"Folder: {html.escape(str(where.path.parent))}"
            return (
                f"<b>{html.escape(texture_set.name)}</b> (texture set, {len(texture_set.maps)} files)<br>{maps}<br>{place}"
                "<br>Double-click for the material on a sphere"
            )
        tags = self.library.tags.get(self.library.ids.get(str(asset.path)), [])
        tag_line = f"<br>Tags: {', '.join(t.name for t in tags)}" if tags else ""
        marks = self._marks_of(asset)
        if marks.favorite or marks.rating:
            parts = (["★ Favorite"] if marks.favorite else []) + ([f"Rating: {rating_text(marks.rating)}"] if marks.rating else [])  # glyph-ok: tooltip text
            tag_line += "<br>" + " • ".join(parts)
        member = asset.archive
        if member is not None:
            where = (
                f"Inside: {html.escape(member.archive.name)}"
                + (f" &gt; {html.escape(member.folder)}" if member.folder else "")
                + f"<br>Archive: {html.escape(str(member.archive))}"
            )
        else:
            where = f"Path: {html.escape(str(asset.path))}"
        contents = ""
        if asset.is_archive and member is None:
            # (only what's known already: hovering never reads the archive)
            known = archives.known_listing(asset.path)
            if known is not None and known.error:
                contents = f"<br>{html.escape(known.error)}"
            elif known is not None:
                summary = archives.summarize(known)
                kinds = ", ".join(f"{count} {kind}" for kind, count in summary.by_type[:6])
                more = " ..." if len(summary.by_type) > 6 else ""
                contents = f"<br>{summary.files} files: {kinds}{more}<br>Double-click to look inside"
        look = self.library.look_of(asset)
        colours = ""
        if look is not None and look.colors:
            swatches = "".join(
                f'<span style="background-color:{hex_of(rgb)}">&nbsp;&nbsp;&nbsp;&nbsp;</span>&nbsp;' for rgb, _share in look.colors
            )
            colours = f"<br>Colours: {swatches}"
        return (
            f"<b>{html.escape(asset.name)}</b><br>"
            f"Type: {asset.asset_group} ({asset.category_name})<br>"
            f"Size: {asset.formatted_size}<br>"
            f"Modified: {asset.formatted_modified_time}<br>"
            f"{where}"
            f"{contents}"
            f"{tag_line}"
            f"{colours}"
        )

    def _on_async_thumbnail_loaded(self, path_str: str, pixmap: QPixmap) -> None:
        """Smoothly update thumbnail icon when background decoding completes."""
        self.grid_model.thumbnail_changed(path_str)

    def _on_thumbnail_skipped(self, path_str: str) -> None:
        """A thumbnail wasn't made because its card had scrolled away: if it's on screen after
        all, repainting it asks again."""
        self.grid_model.thumbnail_changed(path_str)

    def _on_theme_changed(self) -> None:
        """Thumbnails bake in the theme's card colours: make them again (quick: the pictures
        are cached on disk without their card), keeping the grid's selection and scroll position."""
        self.thumbnail_manager.clear_cache()
        self.list_grid.viewport().update()

    # ------------------------------------------------------------------
    # User Interactions & Viewer Trigger
    # ------------------------------------------------------------------
    def _on_item_selection_changed(self, *_args) -> None:
        """Update status bar and preview button state based on selection."""
        selected = self._selected_assets()
        first = selected[0] if selected else None
        self.selection_bar.show_selection(
            len(selected),
            can_similar=len(selected) == 1 and first.is_texture and first.texture_set is None,
            can_send=any(f.path.suffix.lower() in artbook_store.IMAGE_EXTENSIONS for f in files_of(selected)),
        )

        if not selected:
            self.status_label.setText(f"Showing {self.grid_model.rowCount()} assets")
            return

        if len(selected) == 1:
            asset = selected[0]
            self.status_label.setText(
                f"Selected: {asset.name} ({asset.category_name}, {asset.formatted_size})"
            )
        else:
            self.status_label.setText(f"{len(selected)} assets selected")

    def _on_item_double_clicked(self, index) -> None:
        """Open built-in lightweight viewer on double click."""
        asset: AssetItem = index.data(ASSET_ROLE)
        if asset:
            self._open_viewer(asset)

    def _open_viewer_for_selected(self) -> None:
        """Open built-in lightweight viewer for selected item."""
        selected = self._selected_assets()
        if selected:
            self._open_viewer(selected[0])

    def _viewer_target(self, asset: AssetItem, position: str = "") -> ViewerTarget:
        asset_id = self.library.ids.get(str(asset.path))
        tags = self.library.tags.get(asset_id, []) if asset_id is not None else None
        edit_tags = (lambda: self._open_tag_dialog([asset])) if asset_id is not None else None
        return ViewerTarget(asset, tags, edit_tags, position)

    def _open_viewer(self, asset: AssetItem) -> None:
        """Open the interactive AssetViewerDialog modal for the given asset (an archive: look inside it)."""
        if asset.texture_set is not None:
            self._open_material(asset.texture_set)
            return
        if asset.is_archive:
            if asset.in_archive:
                self.status_label.setText(
                    f"{asset.name} is an archive inside an archive. Extract it (right-click > Extract...) to look inside."
                )
            else:
                self._open_archive(asset)
            return
        if asset.extension.lower() == ".pur":
            self._open_board(asset)
            return
        # Previous / next walk through the grid as it's shown now (filters included)
        assets = self.grid_model.assets()
        row = self.grid_model.row_of(str(asset.path))
        state = {"row": row}

        def navigate(step: int) -> Optional[ViewerTarget]:
            new_row = state["row"] + step
            if not 0 <= new_row < len(assets):
                return None
            state["row"] = new_row
            # Keep the grid selection on the file being viewed, so closing the viewer lands there
            self._select_paths({str(assets[new_row].path)}, assets[new_row])
            self.list_grid.scrollTo(self.grid_model.index(new_row))
            return self._viewer_target(assets[new_row], f"{new_row + 1} of {len(assets)}")

        target = self._viewer_target(asset, f"{row + 1} of {len(assets)}" if row is not None else "")
        dialog = AssetViewerDialog(
            asset, self, tags=target.tags, edit_tags=target.edit_tags,
            navigate=navigate if row is not None and len(assets) > 1 else None, position=target.position,
            artbook=self.artbook_sender, model_viewed=self.thumbnail_manager.model_viewed,
            hdri_assets=lambda: self.library.assets,
        )
        dialog.exec()
        # Files inside archives unpacked to be shown: their thumbnails can be made now (videos, big files)
        for path_str in dialog.unpacked:
            self.thumbnail_manager.invalidate(path_str)
            self.grid_model.thumbnail_changed(path_str)
        board = dialog.asset if dialog.board_wanted else None
        # Free the viewer (GL context, decoded image, video player) instead of keeping it parented
        dialog.deleteLater()
        if board is not None:
            self._open_board(board)

    # ------------------------------------------------------------------
    # Files only their apps can open, and PureRef boards
    # ------------------------------------------------------------------
    def _open_in(self, asset: AssetItem, app: apps.App) -> None:
        """Right-click > Open In (a file inside an archive: unpacked first, with progress)."""
        if asset.in_archive:
            self._unpack_with_progress(
                f"Unpacking {asset.name}",
                lambda progress, stop: archives.materialize(asset.archive, progress, stop),
                lambda path: self._launch(asset, app, path),
            )
        elif asset.path.exists():
            self._launch(asset, app, asset.path)
        else:
            self.status_label.setText(f"'{asset.name}' isn't there any more.")

    def _launch(self, asset: AssetItem, app: apps.App, path: Path) -> None:
        try:
            sent = apps.launch(app, path)
        except apps.AppError as exc:
            self.status_label.setText(str(exc))
            return
        if sent:
            self.status_label.setText(f"Sent {asset.name} to the {app.name} that's open: it imports it as soon as it's free.")
            return
        copy = " It's an unpacked copy: save it somewhere else to keep any changes." if asset.in_archive else ""
        self.status_label.setText(f"Opened {asset.name} in {app.name}.{copy}")

    def _open_board(self, asset: AssetItem, again: bool = False) -> None:
        """A PureRef board as an Artbook page (ArtbookPanel.open_board), shown. again: a new page."""
        board = os.path.normcase(str(asset.path))

        def show(path: Path) -> None:
            self.artbook_panel.open_board(path, board, asset.modified_timestamp, again)
            if self.view_modes.mode == "asset":
                self.view_modes.set_mode("artbook")

        if not asset.in_archive:
            show(asset.path)
            return
        self._unpack_with_progress(
            f"Unpacking {asset.name}", lambda progress, stop: archives.materialize(asset.archive, progress, stop), show,
        )

    # ------------------------------------------------------------------
    # Archives: looked inside like folders; their files unpacked when needed (core.archives)
    # ------------------------------------------------------------------
    def _open_archive(self, asset: AssetItem) -> None:
        """Show the files inside an archive (Back or Backspace returns to what was shown). Archives
        inside archives aren't opened, so there's only ever one level to go back from."""
        self.archive_return = ArchiveReturn(asset.path, self.browse_folder, self.library.save_view(), self.search_bar.text())
        self.browse_folder = asset.path
        self.filter_mode, self.filter_value = "all", None  # (a sidebar row such as Archives would hide its files)
        self.sidebar_tree.setCurrentItem(self.sidebar_tree.item_all)
        self.library.clear()  # (not the library's files while the archive's are read)
        self._opening_archive = True
        self.search_bar.set_query_text("")
        self._update_library_controls()
        self._refresh_grid_display()
        self._start_scan([asset.path])
        self.list_grid.setFocus()

    def _leave_archive(self) -> None:
        """Back to what was shown before the archive was opened, with the archive selected."""
        back = self.archive_return
        if back is None:
            return
        self.archive_return = None
        self._opening_archive = False
        self.browse_folder = back.browse_folder
        self.library.restore_view(back.view)
        self._update_library_controls()
        self.action_open_folder.setEnabled(True)
        self.action_refresh.setEnabled(True)
        self.search_bar.set_query_text(back.search)
        self._update_sidebar_counts()
        self._refresh_grid_display()
        row = self.grid_model.row_of(str(back.archive))
        if row is not None:
            index = self.grid_model.index(row)
            self.list_grid.setCurrentIndex(index)
            self.list_grid.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.list_grid.setFocus()
        # Brought up to date in the background (and watched for changes again)
        if self.browse_folder is None:
            folders = [f for f in get_scan_folders() if f.is_dir()]
            if folders:
                self._start_scan(folders, save_snapshot=True)
        else:
            self._start_scan([self.browse_folder])

    def _on_archive_contents_toggled(self, show: bool) -> None:
        set_archive_contents(show)
        self._rescan_current_folder()

    def _unpack_now(self, assets: list[AssetItem], what: str) -> list[Path]:
        """Real files for assets, for another app: a file inside an archive is unpacked first, if it's
        small enough to wait for (archives.MAX_DRAG_BYTES); bigger ones are left out, with a word why."""
        files, too_big = [], []
        for asset in assets:
            if not asset.in_archive:
                files.append(asset.path)
                continue
            member = asset.archive
            copy = archives.cached_copy(member)
            if copy is None and member.size > archives.MAX_DRAG_BYTES:
                too_big.append(asset.name)
                continue
            if copy is None:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    copy = archives.materialize(member)
                except archives.ArchiveError as exc:
                    self.status_label.setText(str(exc))
                    continue
                finally:
                    QApplication.restoreOverrideCursor()
            files.append(copy)
        if too_big:
            names = ", ".join(too_big[:3]) + (" ..." if len(too_big) > 3 else "")
            self.status_label.setText(
                f"Too big to {what} straight from the archive: {names}. Right-click > Extract... saves a copy first."
            )
        return files

    def _drag_file(self, asset: AssetItem) -> Optional[Path]:
        if not asset.in_archive:
            return asset.path
        files = self._unpack_now([asset], "drag")
        return files[0] if files else None

    def _send_files(self, paths: list[Path]) -> list[Path]:
        """Send to Artbook: the real files for the paths chosen (files inside archives unpacked)."""
        known = {str(a.path): a for a in files_of(self.grid_model.assets())}  # (a set card's maps too)
        return self._unpack_now([known[str(p)] for p in paths if str(p) in known], "send")

    def _open_external(self, asset: AssetItem) -> None:
        """Open with the app Windows uses for the file (inside an archive: unpacked first, with progress)."""
        if not asset.in_archive:
            if not file_actions.open_file(asset.path):
                self.status_label.setText(f"'{asset.name}' isn't there any more.")
            return

        def opened(path: Path) -> None:
            file_actions.open_file(path)
            self.status_label.setText(f"Opened {asset.name} (unpacked from {asset.archive.archive.name}).")

        self._unpack_with_progress(
            f"Unpacking {asset.name}", lambda progress, stop: archives.materialize(asset.archive, progress, stop), opened,
        )

    def _extract(self, asset: AssetItem) -> None:
        """Extract To... (an archive: every file, into a folder named after it) or Extract... (one file)."""
        if asset.in_archive:
            target, _filter = QFileDialog.getSaveFileName(
                self, f"Extract {asset.name}", str(asset.archive.archive.parent / asset.name),
            )
            if not target:
                return  # (the dialog itself asks before replacing a file)
            self._unpack_with_progress(
                f"Extracting {asset.name}",
                lambda progress, stop: archives.extract_one(asset.archive, Path(target), progress, stop),
                lambda path: self.status_label.setText(f"Extracted {asset.name} to {path.parent}."),
            )
            return
        chosen = QFileDialog.getExistingDirectory(self, f"Extract {asset.name} To", str(asset.path.parent))
        if not chosen:
            return
        result = archives.listing(asset.path, asset.size_bytes, asset.modified_timestamp)
        if result.error:
            self.status_label.setText(f"Couldn't extract {asset.name}: {result.error}")
            return
        folder = Path(chosen) / asset.path.stem
        plan = archives.plan_extract(result.members, folder)
        replace = False
        if plan.existing:
            count = len(plan.existing)
            box = QMessageBox(QMessageBox.Icon.Question, "Files Already There",
                              f"{count} file{'s' if count != 1 else ''} from {asset.name} already exist{'s' if count == 1 else ''} in {folder}.",
                              parent=self)
            replace_button = box.addButton("Replace Them", QMessageBox.ButtonRole.AcceptRole)
            skip_button = box.addButton("Skip Them", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(skip_button)
            box.exec()
            clicked = box.clickedButton()
            box.deleteLater()
            if clicked not in (replace_button, skip_button):
                return
            replace = clicked is replace_button

        def finished(outcome: archives.ExtractResult) -> None:
            parts = [f"Extracted {outcome.written} file{'s' if outcome.written != 1 else ''} to {folder}"]
            if outcome.skipped:
                parts.append(f"skipped {outcome.skipped}")
            if outcome.failed:
                parts.append(f"{len(outcome.failed)} failed ({outcome.failed[0]})")
            self.status_label.setText(", ".join(parts) + ".")

        self._unpack_with_progress(
            f"Extracting {asset.name}", lambda progress, stop: archives.extract(plan, replace, progress, stop), finished,
        )

    def _unpack_with_progress(self, what: str, work, on_done) -> None:
        """Run work(progress, should_stop) in the background, with its progress in the status line."""
        self.status_label.setText(f"{what}...")

        def progress(done: int, total: int) -> None:
            self.status_label.setText(f"{what}... {int(100 * done / total) if total else 100}%")

        unpack_in_background(
            work, on_done, lambda message: self.status_label.setText(f"{what} failed: {message}"), progress,
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle keyboard shortcuts (e.g. Spacebar to quick-preview)."""
        if shortcuts.matches("main.preview", event):
            selected = self._selected_assets()
            if selected:
                self._open_viewer(selected[0])
                return
        super().keyPressEvent(event)

    SEARCH_WIDTH = (280, 150)  # normal, compact toolbar

    def _on_toolbar_compact(self, compact: bool) -> None:
        self.search_bar.setMinimumWidth(self.SEARCH_WIDTH[compact])

    def eventFilter(self, obj, event) -> bool:
        if obj is self.asset_panel and event.type() == event.Type.Resize:
            self.asset_toolbar.update()
        if obj is self.list_grid and event.type() == event.Type.KeyPress:
            if self.archive_return is not None and shortcuts.matches("main.leave_archive", event):
                self._leave_archive()
                return True
            if shortcuts.matches("main.favorite", event):
                self._toggle_favorite()
                return True
            if shortcuts.matches("main.rename", event):
                self._rename_selected()
                return True
            for shortcut_id, rating in RATING_SHORTCUTS:
                if shortcuts.matches(shortcut_id, event):
                    self._set_rating(rating)
                    return True
        return super().eventFilter(obj, event)

    def _selected_assets(self) -> list[AssetItem]:
        """Selected assets in grid order."""
        rows = sorted(index.row() for index in self.list_grid.selectionModel().selectedIndexes())
        return [a for a in (self.grid_model.asset_at(r) for r in rows) if a is not None]

    # ------------------------------------------------------------------
    # Texture sets (core.texture_sets): the material window, and making it a material in Blender / Maya
    # ------------------------------------------------------------------
    def _open_material(self, texture_set: TextureSet) -> None:
        from ui.material_view import MaterialViewerDialog

        first = texture_set.assets[0]
        dialog = MaterialViewerDialog(
            texture_set, self, hdri_assets=lambda: self.library.assets,
            send=lambda app_id, choices, flip: self._send_material(texture_set, app_id, choices, flip),
            reveal=lambda: self._reveal_in_explorer(first.archive.archive if first.in_archive else first.path),
        )
        dialog.exec()
        dialog.deleteLater()

    def _send_material(self, texture_set: TextureSet, app_id: str, choices: Optional[dict] = None,
                       flip: Optional[bool] = None) -> None:
        """Make the set a material in the Blender / Maya that's open (through its helper: Settings > Apps)."""
        name = "Blender" if app_id == "blender" else "Maya"
        program = apps.program(app_id)
        if not app_helpers.is_installed(app_id, program):
            self.status_label.setText(f"Install the {name} helper first (Settings > Apps), then start {name}.")
            return
        app_helpers.refresh(app_id, program)
        version = app_helpers.open_window_version(app_id)
        if version is None:
            self.status_label.setText(f"Start {name} first: the material is made in the {name} that's open.")
            return
        if version < app_helpers.MATERIAL_VERSION:
            self.status_label.setText(f"The {name} helper was updated: restart {name} once, then send the material again.")
            return
        if choices is None:
            choices = {role: chosen[0] for role in texture_set.roles if (chosen := texture_set.choice(role))}
        shader = get_maya_material() if app_id == "maya" else "principled"
        used = [m.asset for m in choices.values()]
        if texture_set.tiles:  # (a UDIM set: every tile of the maps used must be there as files)
            used = [m.asset for role, m in choices.items() for m in texture_set.choice(role)] or used

        def send(paths: list[Path]) -> None:
            files = {str(asset.path): path for asset, path in zip(used, paths)}
            request = app_helpers.material_request(texture_set, files, shader, choices, flip)
            try:
                app_helpers.send_material(app_id, request)
            except OSError as exc:
                self.status_label.setText(f"Couldn't ask {name}: {exc}")
                return
            what = "an aiStandardSurface" if shader == "arnold" else "a standardSurface" if shader == "standard" else "a Principled BSDF"
            self.status_label.setText(f"Sent {texture_set.name} to {name}: it's made as {what}, on the selected objects there.")

        if any(a.in_archive for a in used):
            self._unpack_then(used, "material", send)
        else:
            send([a.path for a in used])

    def _unpack_then(self, assets: list[AssetItem], what: str, then) -> None:
        """then(real files, in order) once the ones inside archives are unpacked."""
        paths = self._unpack_now(assets, what)
        if len(paths) == len(assets):
            then(paths)

    # ------------------------------------------------------------------
    # Batch rename and convert (core.batch_rename, core.batch_convert)
    # ------------------------------------------------------------------
    def _sets_by_file(self) -> dict[str, TextureSet]:
        return {str(a.path): s for s in self._texture_sets() for a in s.assets}

    def _rename_selected(self) -> None:
        from ui.batch_dialogs import RenameDialog

        files = [a for a in self._selected_files() if not a.in_archive]
        if not files:
            self.status_label.setText("Files inside archives can't be renamed.")
            return
        dialog = RenameDialog(files, self._sets_by_file(), self)
        accepted = dialog.exec() == RenameDialog.DialogCode.Accepted
        rows = dialog.plan().renames
        dialog.deleteLater()
        if not accepted or not rows:
            return
        try:
            done = batch_rename.apply(rows)
        except OSError as exc:
            QMessageBox.warning(self, "Rename", f"The files couldn't be renamed (nothing was changed):\n{exc}")
            return
        self._after_rename(done)
        missed = len(rows) - len(done)
        self.status_label.setText(
            f"Renamed {len(done)} file{'s' if len(done) != 1 else ''}." + (f" {missed} couldn't be (in use?)." if missed else "")
            + " Ctrl+Z undoes it."
        )

        def undo() -> None:
            back = batch_rename.undo(done)
            self._after_rename(back)

        def redo() -> None:
            again = batch_rename.apply([batch_rename.RenameRow(batch_rename._FakeAsset(old), new.name) for old, new in done])
            self._after_rename(again)

        self.undo_history.push(UndoStep(f"renaming {len(done)} file{'s' if len(done) != 1 else ''}", undo, redo))

    def _after_rename(self, moves: list[tuple[Path, Path]]) -> None:
        """Files were renamed: their database rows follow (tags, ratings), and their folders are scanned."""
        if not moves:
            return
        self.repo.move_asset_paths(moves)
        for old, _new in moves:
            self.thumbnail_manager.invalidate(str(old))
        self.library.rescan_folders(sorted({new.parent for _old, new in moves}))

    def _convert_selected(self) -> None:
        from ui.batch_dialogs import ConvertDialog

        pictures = [a for a in self._selected_files() if a.is_texture]
        if not pictures:
            return
        dialog = ConvertDialog(pictures, self._sets_by_file(), self)
        dialog.exec()
        made = len(dialog.created)
        dialog.deleteLater()
        if made:
            self.status_label.setText(f"Made {made} new file{'s' if made != 1 else ''} (the originals are as they were).")

    def _selected_files(self) -> list[AssetItem]:
        """The selected files: a texture set's card counts as its maps."""
        return files_of(self._selected_assets())

    def _selected_asset_ids(self) -> list[int]:
        return [self.library.ids[str(a.path)] for a in self._selected_files() if str(a.path) in self.library.ids]

    def _toggle_favorite(self) -> None:
        ids = self._selected_asset_ids()
        if not ids:
            return
        # Like most apps: if any selected file isn't a favorite yet, star them all; else unstar
        favorite = not all(self.library.marks.get(i, NO_MARKS).favorite for i in ids)
        files = f"{len(ids)} file{'s' if len(ids) != 1 else ''}"
        self._change_marks(
            {i: Marks(favorite, self.library.marks.get(i, NO_MARKS).rating) for i in ids},
            f"{'Added' if favorite else 'Removed'} {files} {'to' if favorite else 'from'} Favorites.",
            "favorite" if favorite else "unfavorite",
        )

    def _set_rating(self, rating: int) -> None:
        ids = self._selected_asset_ids()
        if not ids:
            return
        files = f"{len(ids)} file{'s' if len(ids) != 1 else ''}"
        self._change_marks(
            {i: Marks(self.library.marks.get(i, NO_MARKS).favorite, rating) for i in ids},
            f"Rated {files} {rating_text(rating)}." if rating else f"Cleared the rating of {files}.",
            "rating",
        )

    def _change_marks(self, new: dict[int, Marks], message: str, what: str) -> None:
        old = {i: self.library.marks.get(i, NO_MARKS) for i in new}
        self._apply_marks(new, message)
        files = f"{len(new)} file{'s' if len(new) != 1 else ''}"
        self.undo_history.push(UndoStep(
            f"{what} on {files}",
            lambda: self._apply_marks(old, f"Undid the {what} change."),
            lambda: self._apply_marks(new, message),
        ))

    def _apply_marks(self, marks: dict[int, Marks], message: str) -> None:
        self.library.set_marks(marks)
        self._after_marks_changed(message)

    def _reload_marks(self) -> None:
        """Read every file's favorite and rating from the database again (after an import)."""
        self.library.reload_marks()
        self._update_sidebar_counts()
        if self.filter_mode == "favorites" or self._query.uses_marks:
            self._refresh_grid_display(keep_view=True)
        else:
            self.list_grid.viewport().update()

    def _after_marks_changed(self, message: str) -> None:
        run_in_background(self.repo, lambda repo: repo.fill_missing_hashes(), self._ignore_result)  # relink if moved
        self._update_sidebar_counts()
        if self.filter_mode == "favorites" or self._query.uses_marks:
            self._refresh_grid_display(keep_view=True)
        else:
            self.list_grid.viewport().update()
        self.status_label.setText(message)

    def _use_as_viewer_lighting(self, asset: AssetItem) -> None:
        """Right-click an HDR image: models open under it from now on (renders and bakes can't light a scene)."""
        key = str(asset.path)

        def usable(_result) -> None:
            set_model_view(hdri=key)
            self.status_label.setText(f"3D models now open under {asset.name}. The Lighting list in the viewer changes it.")

        def failed(message: str) -> None:
            self.status_label.setText(message)

        run_job(lambda: environment.check(key), usable, failed)

    def _show_context_menu(self, pos) -> None:
        """Display right-click context menu for selected asset."""
        index = self.list_grid.indexAt(pos)
        asset: Optional[AssetItem] = index.data(ASSET_ROLE) if index.isValid() else None
        if not asset:
            return
        menu = self._asset_menu(asset)
        menu.exec(self.list_grid.mapToGlobal(pos))
        menu.deleteLater()  # (its actions belong to it: nothing is left behind on the window)

    def _selection_menu(self) -> QMenu:
        """The selection bar's More: the right-click menu of the current (or first selected) file."""
        current = self.list_grid.currentIndex()
        asset = current.data(ASSET_ROLE) if current.isValid() and self.list_grid.selectionModel().isSelected(current) else None
        if asset is None:
            selected = self._selected_assets()
            asset = selected[0] if selected else None
        if asset is None:
            return QMenu(self)
        return self._asset_menu(asset)

    def _open_tag_dialog_for_selection(self) -> None:
        self._open_tag_dialog()

    def _find_similar_selected(self) -> None:
        selected = self._selected_assets()
        if len(selected) == 1:
            self._find_similar(selected[0])

    def _fill_selection_send_menu(self, menu: QMenu) -> None:
        """Send to Artbook on the selection bar: a new page, or any page (the selected pictures)."""
        paths = [f.path for f in self._selected_files() if f.path.suffix.lower() in artbook_store.IMAGE_EXTENSIONS]
        self.artbook_sender.fill_artbook_menu(menu, lambda page_id: self.artbook_sender.send_files(self._send_files(paths), page_id))

    def _asset_menu(self, asset: AssetItem) -> QMenu:
        """The right-click menu for a card (the caller shows it, then frees it)."""
        actions = AssetMenuActions(
            open_viewer=lambda: self._open_viewer(asset),
            reveal=lambda: self._reveal_in_explorer(asset.archive.archive if asset.in_archive else asset.path),
            tag=lambda: self._open_tag_dialog(),
            toggle_favorite=self._toggle_favorite,
            set_rating=self._set_rating,
            open_external=lambda: self._open_external(asset),
            extract=lambda: self._extract(asset),
            send_files=self._send_files,
            open_in=lambda app: self._open_in(asset, app),
            import_board=lambda: self._open_board(asset, again=True),
            use_as_lighting=lambda: self._use_as_viewer_lighting(asset),
            find_similar=(lambda: self._find_similar(asset)) if asset.texture_set is None else None,
            rename=self._rename_selected,
            convert=self._convert_selected,
            more_like=(lambda: self._more_like(asset)) if ai_search_offered() else None,
            remove_background=self._remove_background_selected if ai_search_offered() else None,
            send_material=(lambda app_id: self._send_material(asset.texture_set, app_id)) if asset.texture_set is not None else None,
            colors=look.colors if (look := self.library.look_of(asset)) is not None else (),
            search_color=self._search_color,
            add_folder_rule=lambda: self._add_folder_rule(asset),
            source_page=self.repo.web_page_of(asset.path) if not asset.in_archive and asset.texture_set is None else None,
        )
        marks = [self.library.marks.get(i, NO_MARKS) for i in self._selected_asset_ids()]
        return build_asset_menu(self, asset, self._selected_files(), marks, actions, self.artbook_sender)

    # ------------------------------------------------------------------
    # Tagging
    # ------------------------------------------------------------------
    def _open_tag_dialog(self, assets: Optional[list[AssetItem]] = None) -> Optional[list[Tag]]:
        """Tag the given assets (default: the grid selection).

        Returns the first asset's updated tags if anything changed (used by the viewer), else None.
        """
        if assets is None:
            assets = self._selected_assets()
        ids = [self.library.ids[str(a.path)] for a in files_of(assets) if str(a.path) in self.library.ids]
        if not ids:
            QMessageBox.information(self, "Tags Unavailable", "These files aren't in the tag database yet. Try Refresh.")
            return None
        dialog = TagAssetsDialog(self.repo, ids, self, suggested=self._tag_suggestions(ids))
        dialog.exec()
        dialog.deleteLater()
        if not dialog.changed:
            return None
        if dialog.last_change:
            self._push_tag_undo(dialog.last_change)
        self._after_tags_changed(ids)
        return self.library.tags.get(ids[0], [])

    def _after_tags_changed(self, asset_ids: Optional[list[int]] = None) -> None:
        """Refresh cached tags, tooltips, suggestions and tag search after tags were edited.

        asset_ids: the files that changed, or None after tags were renamed / recolored / deleted
        (which can affect every file; reloaded in the background).
        """
        self._reload_tag_suggestions()
        if asset_ids is None:
            self.sidebar_tree.reload_collections()  # (renaming a tag renames it in saved searches too)
        # Fingerprint newly tagged files right away, so their tags survive a move before the next scan
        run_in_background(self.repo, lambda repo: repo.fill_missing_hashes(), self._ignore_result)
        if asset_ids is not None:
            self._apply_tag_cache(self.repo.tags_by_asset(asset_ids))
        else:
            asset_ids = list(self.library.ids.values())  # (copied here: the job runs on another thread)
            run_in_background(self.repo, lambda repo: repo.tags_by_asset(asset_ids), self._apply_tag_cache)

    @staticmethod
    def _ignore_result(_result) -> None:
        pass

    def _apply_tag_cache(self, tags_by_asset: dict[int, list[Tag]]) -> None:
        self.library.update_tags(tags_by_asset)  # tooltips are built on hover, so they pick this up
        if self.sidebar_tree.uses_tags:
            self._update_sidebar_counts()  # (categories that show files by tag)
        if self.search_bar.has_tag_filters():
            self._run_tag_search()
        elif self._sidebar_row_uses_tags():
            self._refresh_grid_display(keep_view=True)

    def _reload_tag_suggestions(self) -> None:
        try:
            self.search_bar.set_available_tags(self.repo.list_tags())
        except Exception as exc:  # pylint: disable=broad-except
            self.status_label.setText(f"Tags unavailable: {exc}")

    def _reveal_in_explorer(self, path: Path) -> None:
        """Show the file selected in its folder in File Explorer."""
        try:
            if not file_actions.reveal(path):
                self.status_label.setText(f"'{path.name}' isn't there any more.")
        except OSError as exc:
            self.status_label.setText(f"Couldn't open File Explorer: {exc}")

    def _show_in_library(self, path: str) -> None:
        """An Artbook file card's Show in the Library: the asset browser (All Assets, no search) with that file
        selected and in view."""
        try:
            keys = {os.path.normcase(str(Path(path))), os.path.normcase(str(Path(path).resolve()))}
        except OSError:
            keys = {os.path.normcase(str(Path(path)))}
        asset = next((a for a in self.library.assets if os.path.normcase(str(a.path)) in keys), None)
        if asset is None:
            self.artbook_panel.board.show_message(f"{Path(path).name} isn't in the library (it's not in one of its folders).")
            return
        if self.view_modes.mode == "artbook":
            self.view_modes.set_mode("asset")
        self.filter_mode, self.filter_value = "all", None
        self.search_bar.set_query_text("")
        self._refresh_grid_display()
        self._select_paths({str(asset.path)}, asset)
        row = self.grid_model.row_of(str(asset.path))
        if row is not None:
            self.list_grid.scrollTo(self.grid_model.index(row), QAbstractItemView.ScrollHint.PositionAtCenter)

    def show_crash_notice(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Asset Manager Closed Unexpectedly")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("Asset Manager crashed or stopped responding the last time it ran.")
        box.setInformativeText(
            "Details were saved to the crash log. If it keeps happening, please include the log "
            "when reporting the problem."
        )
        btn_open = box.addButton("Open Crash Log", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        box.deleteLater()
        if box.clickedButton() is btn_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(crash_log.crash_log_path())))

    def closeEvent(self, event) -> None:
        """Ensure background scan and thumbnail threads terminate cleanly on exit."""
        # Stop background work before Qt is torn down: a job still running then crashes the process
        self.library.shutdown()  # the scan, live updates and file-details reading
        self.view_modes.shutdown()  # the separate Artbook window closes with the app
        if self.course_window is not None:
            self.course_window.shutdown()  # (where you were in the lesson is kept)
        self.thumbnail_manager.shutdown()
        wait_for_background()
        ai_helper.close()
        self.browser_worker.stop()
        self.artbook_panel.save_now()  # after background jobs, so an older autosave can't land on top
        super().closeEvent(event)


def ai_search_offered() -> bool:
    """The AI tools can run here (they're downloaded when first used)."""
    from core import ai_tools

    return ai_tools.supported() or os.environ.get(ai_helper.ENGINE_ENV, "").endswith("fake")


# ----------------------------------------------------------------------
# Application Entry Point (the release build's --self-test is in self_test.py)
# ----------------------------------------------------------------------
def main() -> None:
    """Initialize and run the PySide6 application."""
    if "--self-test" in sys.argv:
        index = sys.argv.index("--self-test")
        log_path = sys.argv[index + 1] if index + 1 < len(sys.argv) else None
        sys.exit(run_self_test(log_path))
    if "--render" in sys.argv:
        # A render, in a process of its own (the viewer's Render window starts it: core.render_worker)
        from core.render_worker import run as run_render

        code = run_render(Path(sys.argv[sys.argv.index("--render") + 1]))
        os._exit(code)  # (everything's written: LuxCore can crash as it's unloaded in a normal exit)
    if "--model-reader" in sys.argv:
        # Reading 3D models for the app, in a process of its own (core.model_reader)
        from core.model_reader import serve

        sys.exit(serve(sys.argv[sys.argv.index("--model-reader") + 1]))
    if "--ai-helper" in sys.argv:
        # The AI tools at work for the app, in a process of its own (core.ai_helper)
        from core.ai_helper import serve as serve_ai

        sys.exit(serve_ai(sys.argv[sys.argv.index("--ai-helper") + 1]))
    if "--theme-studio" in sys.argv:
        # The Theme Studio on its own (ui.theme_studio): the app's window isn't made at all
        from ui.theme_studio import run as run_theme_studio

        sys.exit(run_theme_studio(sys.argv))

    from PySide6.QtCore import QtMsgType, QTimer, qInstallMessageHandler

    # Suppress cosmetic Qt libtiff warnings and allocation limit messages
    def _qt_message_handler(mode, context, message):
        if "ImageDescription" in message or "allocation limit" in message:
            return  # Filter known harmless libtiff tag / memory limit logs
        if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            crash_log.log_error(f"Qt: {message}")
        if sys.stderr is not None:  # None in the windowed (--noconsole) executable
            sys.stderr.write(f"{message}\n")

    from PySide6.QtGui import QImageReader, QSurfaceFormat

    # Configure hardware OpenGL format with 24-bit depth and 4x MSAA antialiasing
    gl_format = QSurfaceFormat()
    gl_format.setDepthBufferSize(24)
    gl_format.setSamples(4)
    gl_format.setVersion(3, 3)
    gl_format.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    QSurfaceFormat.setDefaultFormat(gl_format)

    cleanup_after_update()
    apply_new_defaults()  # new file types (zip, rar, 7z) reach the user's own lists once
    profile_note = ""
    if "--profile" in sys.argv:  # (a profile's desktop shortcut: Settings > Profiles)
        index = sys.argv.index("--profile")
        wanted = sys.argv[index + 1] if index + 1 < len(sys.argv) else ""
        found = profiles.find_profile(wanted) if wanted else None
        if found is not None:
            profiles.switch_profile(found.id)
        else:
            profile_note = (
                f'There is no profile "{wanted}" any more, so the app opened in "{profiles.current_profile().name}". '
                "Make a new shortcut in Settings > Profiles."
            )
    archives.configure_seven_zip(get_seven_zip_path())
    previous_session_crashed = crash_log.start_session(APP_NAME, APP_VERSION)
    qInstallMessageHandler(_qt_message_handler)
    QImageReader.setAllocationLimit(2048)

    # Qt multimedia picks its backend when QApplication starts
    apply_media_backend()

    if sys.platform == "win32":
        # Own taskbar identity, so Windows shows our icon instead of python.exe's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AssetManager.App")

    # Qt's web view (a course's YouTube lessons: ui.course_web) needs this set before the app starts
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setWindowIcon(app_icon())
    set_motion_mode(get_motion())
    from ui import user_themes

    user_themes.load_all()  # (themes added from Theme Studio files: the one picked may be one of them)
    apply_theme(get_theme(), app, get_background_texture())
    set_frost(get_glass_frost())
    install_popup_animations(app)
    install_view_effects(app)
    install_focus_ring(app)
    title_bar.install(app)  # title bars in the theme's colours, not Windows' light / dark
    main_thread_gc.install(app)  # a collection on a worker thread can free UI objects there, and crash
    scroll_bar_watch.install(app)  # logs which view had its scroll bar freed under it (a crash that follows)

    # Hang watchdog: if the UI thread stops ticking, crash_log dumps every thread's stack
    heartbeat = QTimer(app)
    heartbeat.timeout.connect(crash_log.heartbeat)
    heartbeat.start(2000)
    crash_log.heartbeat()

    # Keep the thumbnail disk cache under its size limit (off the UI thread; it's only file deletes)
    threading.Thread(target=prune_disk_cache, name="prune-thumbnails", daemon=True).start()
    threading.Thread(target=archives.prune_extracted, name="prune-unpacked", daemon=True).start()

    window = MainWindow()
    window.show()
    if previous_session_crashed:
        QTimer.singleShot(400, window.show_crash_notice)
    if profile_note:
        QTimer.singleShot(400, lambda: QMessageBox.information(window, "Profile Not Found", profile_note))

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
