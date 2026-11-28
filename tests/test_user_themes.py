"""Themes added from Theme Studio files (.amtheme): in Asset Manager's Settings > Appearance and in
KeyDial's Look window, from one shared folder (the test's own: conftest)."""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QEvent

from ui import theme_pack, themes, user_themes


def make_theme_file(folder, name="Ocean Night", accent="#ff3366", background=None):
    pack = theme_pack.from_theme("dark", name)
    pack.tokens["accent"] = accent
    if background is not None:
        pack.background = background
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{theme_pack.theme_id_for(name)}{theme_pack.SUFFIX}"
    theme_pack.save(pack, path)
    return path


def test_adding_loading_and_removing_a_theme_file(tmp_path):
    source = make_theme_file(tmp_path / "made", background={"kind": "builtin", "texture": "grid"})
    tid, notes = user_themes.add_file(source)
    assert tid == "user:ocean_night" and notes == []
    assert themes.THEMES[tid]["label"] == "Ocean Night" and themes.THEMES[tid]["accent"] == "#ff3366"
    assert (user_themes.THEMES_DIR / "ocean_night.amtheme").exists()  # (copied into the shared folder)
    assert themes.THEME_BACKGROUNDS[tid][0]["texture"] == "grid"  # (Asset Manager: its background too)
    assert user_themes.add_file(source)[0] == tid  # (the same file again: not a second copy)
    other = make_theme_file(tmp_path / "other", accent="#00ff00")  # (another theme of the same name)
    assert user_themes.add_file(other)[0] == "user:ocean_night_2"
    user_themes.forget_all()
    assert sorted(user_themes.load_all()) == ["user:ocean_night", "user:ocean_night_2"]
    user_themes.forget_all()
    user_themes.load_all(colours_only=True)  # (KeyDial: colours only)
    assert "user:ocean_night" not in themes.THEME_BACKGROUNDS
    user_themes.remove("user:ocean_night_2")
    assert "user:ocean_night_2" not in themes.THEMES and source.exists()  # (the file it came from stays)
    (user_themes.THEMES_DIR / "broken.amtheme").write_text("{ nope", encoding="utf-8")
    user_themes.forget_all()
    assert user_themes.load_all() == ["user:ocean_night"]  # (a damaged file is skipped)
    with pytest.raises(theme_pack.ThemePackError):
        user_themes.add_file(user_themes.THEMES_DIR / "broken.amtheme")


def test_a_user_theme_is_kept_and_applied(qapp, tmp_path):
    from core import settings

    tid, _ = user_themes.add_file(make_theme_file(tmp_path, background={"kind": "builtin", "texture": "dots"}))
    settings.set_theme(tid)
    assert settings.get_theme() == tid
    themes.apply_theme(tid, qapp, "none")
    try:
        assert themes.current_theme_id() == tid and themes.theme_color("accent").name() == "#ff3366"
        assert "tile-" in qapp.styleSheet()  # (its own background, though the texture setting is none)
    finally:
        themes.apply_theme("dark", qapp, "none")
    settings.set_theme("user:")
    assert settings.get_theme() == "dark"


def test_reading_colours_never_needs_numpy(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    path = make_theme_file(tmp_path, background={"kind": "pattern"})
    code = ("import sys; sys.modules['numpy'] = None\n"
            "from ui import theme_pack\n"
            f"pack, notes = theme_pack.load(r'{path}', colours_only=True)\n"
            "assert pack.background == {'kind': 'none'} and pack.tokens['accent'] == '#ff3366'\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr


@pytest.fixture
def dialog(qapp):
    from ui.settings_dialog import SettingsDialog

    themes.apply_theme("dark", qapp, "none")
    widget = SettingsDialog()
    widget.show_page("Appearance")
    yield widget
    widget.close()
    widget.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    themes.apply_theme("dark", qapp, "none")


def test_asset_managers_appearance_adds_and_removes_theme_files(qapp, dialog, tmp_path, monkeypatch):
    from ui import settings_dialog

    page = dialog.page_appearance
    assert not page.btn_remove_theme.isEnabled()
    tid = page.add_theme_file(make_theme_file(tmp_path))
    assert tid in page.theme_buttons and page.theme_buttons[tid].isChecked() and page.theme_id() == tid
    assert page.btn_remove_theme.isEnabled()
    monkeypatch.setattr(settings_dialog.QMessageBox, "question", lambda *a, **k: settings_dialog.QMessageBox.StandardButton.Yes)
    page._remove_theme()
    assert tid not in page.theme_buttons and tid not in themes.THEMES and page.theme_id() == "dark"
    (tmp_path / "bad.amtheme").write_text(json.dumps({"format": "nope"}), encoding="utf-8")
    monkeypatch.setattr(settings_dialog.QMessageBox, "warning", lambda *a, **k: None)
    assert page.add_theme_file(tmp_path / "bad.amtheme") is None


def test_keydials_look_window(qapp, tmp_path, monkeypatch):
    from ui import keydial_look
    from ui.keydial_app import KeyDialService
    from ui.keydial_look import SAME, LookDialog, keydial_theme, theme_studio_command

    class Reader:
        def __init__(self, *a, **k): pass
        def start(self): pass
        def stop(self): pass

    class Out:
        def __getattr__(self, name):
            return lambda *a, **k: None

    service = KeyDialService(reader_factory=Reader, output=Out(), start_device=False)
    try:
        look = LookDialog(service)
        assert SAME in look.cards and "sand" in look.cards and look.cards[SAME].isChecked()
        look.pick("sand")
        assert service.settings["theme"] == "sand" and themes.current_theme_id() == "sand"
        assert keydial_theme(service.settings) == "sand"
        tid = look.add_file(make_theme_file(tmp_path, "Warm Studio"))
        assert tid in look.cards and themes.current_theme_id() == tid
        assert tid not in themes.THEME_BACKGROUNDS  # (KeyDial: its colours only)
        monkeypatch.setattr(keydial_look.QMessageBox, "question", lambda *a, **k: keydial_look.QMessageBox.StandardButton.Yes)
        look.remove_picked()
        assert tid not in themes.THEMES and service.settings["theme"] is None  # (back to Asset Manager's)
        assert theme_studio_command()[-1] == "--theme-studio" and look.studio_button.isEnabled()
        look.grab()
        look.accept()
        look.deleteLater()
    finally:
        service.shutdown()
        themes.apply_theme("dark", qapp, "none")
