"""Interface tests with pytest-qt."""

import locale
import os
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from edison.ui import messages, theme
from edison.ui.main_window import MainWindow

ASSETS = Path(__file__).parent / "assets"


@pytest.fixture
def window(qtbot, qapp, tmp_path):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    qapp.setStyleSheet(theme.stylesheet())
    locale.setlocale(locale.LC_NUMERIC, "C")  # as in create_application
    main_window = MainWindow()
    yield main_window
    main_window.controller.close_project()  # otherwise closing asks to save the changes
    main_window.close()


def test_create_import_and_undo(qtbot, window):
    controller = window.controller
    controller.create_project("Essai")
    window._show_page(window.editor)
    assert Path(controller.path).exists()

    controller.import_files([str(ASSETS / "sample.mp4"), str(ASSETS / "tone.wav")])
    qtbot.waitUntil(lambda: len(controller.project.media) == 2 and controller.pending_imports == 0, timeout=10000)

    video = next(m for m in controller.project.media if m.kind == "video")
    controller.add_media_clip(video.id, 0.0)
    assert controller.project.duration == pytest.approx(video.duration)
    assert controller.is_dirty

    controller.undo_stack.undo()
    assert controller.project.duration == 0
    controller.undo_stack.redo()
    assert controller.project.duration == pytest.approx(video.duration)


def test_refused_format_is_reported(qtbot, window, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(messages, "warning", lambda *args: shown.append(args[2]))
    window.controller.create_project("Formats")
    fake = tmp_path / "document.pdf"
    fake.write_text("x")
    window.controller.import_files([str(fake)])
    assert "document.pdf" in shown[0]
    assert "mp4" in shown[0]  # the message lists the accepted formats


def test_play_works_right_after_opening_a_project(qtbot, window):
    """Regression: Play had to be preceded by a move of the cursor after opening a project."""
    from PySide6.QtWidgets import QToolButton

    controller = window.controller
    controller.create_project("Lecture")
    controller.import_files([str(ASSETS / "sample.mp4")])
    qtbot.waitUntil(lambda: bool(controller.project.media) and controller.pending_imports == 0, timeout=10000)
    controller.add_media_clip(controller.project.media[0].id, 0.0)
    controller.save()
    path = controller.path
    controller.close_project()

    window.open_project(str(path))
    play = next(b for b in window.editor.preview.findChildren(QToolButton) if b.objectName() == "PlayButton")
    assert play.isEnabled()
    play.click()
    assert window.player.playing
    window.player.pause()


def test_picture_is_moved_and_resized_with_the_mouse(qtbot, window):
    from PySide6.QtCore import QPoint, Qt

    controller = window.controller
    controller.create_project("Calques")
    window._show_page(window.editor)
    window.resize(1400, 900)
    controller.import_files([str(ASSETS / "sample.mp4")])
    qtbot.waitUntil(lambda: bool(controller.project.media) and controller.pending_imports == 0, timeout=10000)
    video = controller.project.media[0]
    controller.add_media_clip(video.id, 0.0)
    clip = controller.project.tracks_of("video")[0].clips[0]
    controller.select_clips([clip.id])
    window.player.seek(1.0)
    view = window.editor.preview.view
    qtbot.waitUntil(lambda: not view._image.isNull(), timeout=5000)

    start = view._frame_of(clip, video).center().toPoint()
    qtbot.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(view, start + QPoint(40, 0))
    qtbot.mouseMove(view, start + QPoint(80, 30))
    qtbot.mouseRelease(view, Qt.MouseButton.LeftButton, pos=start + QPoint(80, 30))
    clip = controller.project.find_clip(clip.id)[1]
    assert clip.position_x > 0.5 and clip.position_y > 0.5

    corner = view._frame_of(clip, video).bottomRight().toPoint()
    centre = view._frame_of(clip, video).center().toPoint()
    qtbot.mousePress(view, Qt.MouseButton.LeftButton, pos=corner)
    qtbot.mouseMove(view, (corner + centre) / 2)
    qtbot.mouseRelease(view, Qt.MouseButton.LeftButton, pos=(corner + centre) / 2)
    assert controller.project.find_clip(clip.id)[1].scale == pytest.approx(0.5, abs=0.05)

    qtbot.mouseDClick(view, Qt.MouseButton.LeftButton, pos=view._frame_of(clip, video).center().toPoint())
    clip = controller.project.find_clip(clip.id)[1]
    assert (clip.position_x, clip.position_y, clip.scale) == (0.5, 0.5, 1.0)


def test_film_strip_and_key_frames_are_drawn_on_the_clip(qtbot, window):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor

    controller = window.controller
    controller.create_project("Miniatures")
    window._show_page(window.editor)
    window.resize(1400, 900)
    controller.import_files([str(ASSETS / "sample.mp4")])
    qtbot.waitUntil(lambda: bool(controller.storyboards), timeout=10000)
    media = controller.project.media[0]
    controller.add_media_clip(media.id, 1.0)
    controller.clear_selection()
    timeline = window.editor.timeline_panel.timeline
    rect = timeline._clip_rect(0, 1.0, media.duration)

    def pixels():
        image = timeline.grab().toImage()
        y = round(rect.center().y()) + 3
        film = {image.pixelColor(QPoint(x, y)).rgb() for x in range(round(rect.left()) + 40, round(rect.right()) - 5)}
        mark = image.pixelColor(QPoint(round(rect.left()) + 2, round(rect.bottom()) - 7))
        return len(film), mark

    colors, mark = pixels()
    assert colors > 5  # pictures, not a plain block
    assert mark == QColor(theme.ACCENT)  # the first picture of a video is a key frame
    controller.storyboards.clear()
    controller.storyboards_changed.emit()
    assert pixels()[1] != QColor(theme.ACCENT)

    controller.close_project()
    assert not controller.storyboards


def test_text_is_added_then_modified_in_the_side_panel(qtbot, window):
    from PySide6.QtGui import QColor

    controller, panel, side = window.controller, window.editor.timeline_panel, window.editor.side_panel
    controller.create_project("Texte")
    window._show_page(window.editor)

    panel.text_action.trigger()
    side.tool.edit.setPlainText("Annulé")
    side.tool.update_preview()
    assert controller.project.duration == 0 and window.player.duration == 5  # only a copy is modified
    side.tool.reject()
    assert side.tool is None
    assert controller.project.duration == 0 and window.player.duration == 0

    panel.text_action.trigger()
    side.tool.edit.setPlainText("")
    assert not side.tool.confirm_button.isEnabled()
    side.tool.accept()  # refused: no text
    assert side.tool is not None
    side.tool.edit.setPlainText("Bonjour")
    side.tool.confirm_button.click()
    (clip,) = controller.project.tracks_of("text")[0].clips
    assert clip.text.content == "Bonjour" and controller.selected_clips == {clip.id}

    panel._on_clip_double_clicked(clip.id)
    side.tool.editors["color"].set_color(QColor("#00ff00"))
    side.tool.confirm_button.click()
    text = controller.project.find_clip(clip.id)[1].text
    assert (text.content, text.color) == ("Bonjour", "#00ff00")
    controller.undo_stack.undo()
    assert controller.project.find_clip(clip.id)[1].text.color == "#ffffff"
    controller.undo_stack.undo()
    assert not controller.project.tracks_of("text")
    assert window.player.duration == 0


def test_picture_is_rotated_with_the_mouse(qtbot, window):
    from PySide6.QtCore import QPointF, Qt

    controller = window.controller
    controller.create_project("Rotation")
    window._show_page(window.editor)
    window.resize(1400, 900)
    controller.import_files([str(ASSETS / "image.png")])
    qtbot.waitUntil(lambda: bool(controller.project.media) and controller.pending_imports == 0, timeout=10000)
    media = controller.project.media[0]
    controller.add_media_clip(media.id, 0.0)
    clip_id = controller.project.tracks_of("video")[0].clips[0].id
    window.player.seek(1.0)
    view = window.editor.preview.view
    qtbot.waitUntil(lambda: not view._image.isNull(), timeout=5000)

    def clip():
        return controller.project.find_clip(clip_id)[1]

    def turn(angle):
        """Drag the rotation handle by this angle around the centre."""
        frame = view._frame_of(clip(), media)
        start = view._turned(view._rotation_handle(frame, clip().rotation), frame, clip().rotation)
        end = view._turned(start, frame, angle)
        qtbot.mousePress(view, Qt.MouseButton.LeftButton, pos=start.toPoint())
        qtbot.mouseMove(view, end.toPoint())
        qtbot.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end.toPoint())

    turn(92)  # full size picture: the handle is inside; close to 90 degrees: snaps
    assert clip().rotation == 90
    controller.undo_stack.undo()
    assert clip().rotation == 0
    controller.set_transform(clip_id, 0.5, 0.5, 0.4)
    turn(30)
    assert clip().rotation == pytest.approx(30, abs=2)
    frame = view._frame_of(clip(), media)
    corner = view._turned(frame.topRight(), frame, clip().rotation)
    assert view._handle_at(clip(), frame, corner) == "scale"
    assert view._handle_at(clip(), frame, frame.topRight() - QPointF(2, -2)) != "scale"  # its place before the rotation
    qtbot.mouseDClick(view, Qt.MouseButton.LeftButton, pos=frame.center().toPoint())
    assert (clip().rotation, clip().scale) == (0, 1)


# --------------------------------------------------------------------- undo
def _import(qtbot, controller, name):
    count = len(controller.project.media)
    controller.import_files([str(ASSETS / name)])
    qtbot.waitUntil(lambda: len(controller.project.media) == count + 1 and controller.pending_imports == 0,
                    timeout=10000)
    return controller.project.media[-1]


def test_undo_after_removing_a_media_gives_it_back(qtbot, window):
    """Regression: the clip came back without its media, so it was black and silent."""
    controller = window.controller
    controller.create_project("Médias")
    video = _import(qtbot, controller, "sample.mp4")
    _import(qtbot, controller, "tone.wav")
    controller.add_media_clip(video.id, 0.0)
    controller.delete_selection()
    controller.save()
    controller.remove_media(video.id)
    assert controller.project.get_media(video.id) is None and controller.is_dirty

    controller.undo_stack.undo()  # the media is back, at its place in the library
    assert [media.name for media in controller.project.media] == ["sample.mp4", "tone.wav"]
    assert not controller.is_dirty
    controller.undo_stack.undo()  # the clip is back
    assert len(list(controller.project.iter_clips())) == 2
    assert all(controller.project.get_media(clip.media_id) for _, clip in controller.project.iter_clips())
    assert video.id in controller.previews and controller.audio_store.get(video.id) is not None

    controller.undo_stack.redo()
    controller.undo_stack.redo()
    assert controller.project.get_media(video.id) is None


def test_undo_keeps_the_size_given_by_the_first_video(qtbot, window):
    """Regression: undoing an edit made before the import of the first video gave back the default size."""
    controller = window.controller
    controller.create_project("Format")
    image = _import(qtbot, controller, "image.png")
    controller.add_media_clip(image.id, 0.0)
    _import(qtbot, controller, "sample.mp4")
    project = controller.project
    assert (project.width, project.height, project.fps) == (320, 180, 25)
    controller.undo_stack.undo()
    assert (project.width, project.height, project.fps) == (320, 180, 25)
    controller.undo_stack.redo()
    assert (project.width, project.height, project.fps) == (320, 180, 25)


def _choose(tool, name):
    """Click on an effect of the list."""
    item = next(tool._list.item(i) for i in range(tool._list.count()) if tool._list.item(i).text().startswith(name))
    tool._list.itemClicked.emit(item)


def test_effect_is_animated_in_the_side_panel(qtbot, window):
    controller, player, panel = window.controller, window.player, window.editor.timeline_panel
    controller.create_project("Animation")
    window._show_page(window.editor)
    image = _import(qtbot, controller, "image.png")
    controller.add_media_clip(image.id, 2.0)
    clip_id = next(iter(controller.selected_clips))
    controller.trim_clip(clip_id, "start", 1.0)  # the clip goes from 3 s to 7 s
    side = window.editor.side_panel

    def script(dialog):
        _choose(dialog, "Flou")
        slider = dialog._editors["strength"]._slider
        dialog._go_to(0.0)
        slider.setValue(10)
        assert dialog._keyframes == {}  # no diamond yet: a fixed value
        dialog._diamonds["strength"].click()
        dialog._go_to(2.0)
        assert slider.value() == 10
        slider.setValue(90)  # animated: records a keyframe at the cursor
        assert dialog._keyframes["strength"] == [(0.0, 10), (pytest.approx(2.0), 90)]
        dialog._go_to(1.0)
        assert slider.value() == 50  # follows the animation
        assert len(dialog._keyframes["strength"]) == 2
        dialog._go_to_next(1)
        assert player.position == pytest.approx(5.0)
        dialog._go_to(3.0)
        dialog._diamonds["strength"].click()
        dialog._diamonds["strength"].click()  # added then removed
        assert len(dialog._keyframes["strength"]) == 2
        dialog.confirm_button.click()

    panel.open_effects()
    script(side.tool)
    effect = controller.project.find_clip(clip_id)[1].effects[0]
    assert effect.keyframes == {"strength": [(1.0, 10.0), (pytest.approx(3.0), 90.0)]}  # times of the source

    def script(dialog):
        assert dialog._keyframes["strength"] == [(0.0, 10), (pytest.approx(2.0), 90)]
        for time in (0.0, 2.0):
            dialog._go_to(time)
            dialog._diamonds["strength"].click()
        assert dialog._keyframes == {}
        dialog.confirm_button.click()

    clip = controller.project.find_clip(clip_id)[1]
    panel._edit_effect(clip, clip.effects[0])
    script(side.tool)
    effect = controller.project.find_clip(clip_id)[1].effects[0]
    assert effect.keyframes == {} and effect.params == {"strength": 90}
    controller.undo_stack.undo()
    assert controller.project.find_clip(clip_id)[1].effects[0].keyframes

    def script(dialog):  # an effect without animated setting, and the audio effects, have no keyframe bar
        _choose(dialog, "Couleurs négatives")
        assert dialog._keyframe_panel.isHidden()
        dialog.reject()

    panel.open_effects()
    script(side.tool)
    controller.clear_selection()

    def script(dialog):
        dialog._show_effect("blur")
        dialog._diamonds["strength"].click()
        dialog.confirm_button.click()

    panel.open_effects()  # effect block
    script(side.tool)
    (block,) = controller.project.tracks_of("effect")[0].clips
    assert list(block.effects[0].keyframes) == ["strength"]
    window.editor.timeline_panel.timeline.grab()


def test_settings_do_not_hide_the_picture_and_lock_the_timeline(qtbot, window):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QApplication

    controller, player, side = window.controller, window.player, window.editor.side_panel
    panel, view = window.editor.timeline_panel, window.editor.preview.view
    controller.create_project("Panneau")
    window._show_page(window.editor)
    window.resize(1100, 700)  # smallest window
    window.show()
    qtbot.waitExposed(window)
    video = _import(qtbot, controller, "sample.mp4")
    controller.add_media_clip(video.id, 0.0)
    width = view.width()
    panel.open_effects()
    _choose(side.tool, "Correction de couleur")
    QApplication.processEvents()
    assert QApplication.activeModalWidget() is None
    assert view.isVisible() and view.width() == width  # the picture keeps its place
    assert not side._tabs.isVisible() and side.tool.confirm_button.isVisible()
    assert not view._editable() and not panel.delete_action.isEnabled() and not panel.timeline._add_track.isEnabled()

    # A click on the clip only moves the cursor
    timeline, before = panel.timeline, controller.project.to_dict()
    start = timeline._clip_rect(0, 1.0, 1.0).topLeft().toPoint() + QPoint(0, 20)
    qtbot.mousePress(timeline, Qt.MouseButton.LeftButton, pos=start)
    assert player.position == pytest.approx(1.0, abs=0.05)
    qtbot.mouseMove(timeline, start + QPoint(20, 0))
    qtbot.mouseRelease(timeline, Qt.MouseButton.LeftButton, pos=start + QPoint(20, 0))
    assert player.position == pytest.approx(1.5, abs=0.05)
    assert controller.project.to_dict() == before

    side.tool._show_list()  # another effect can be chosen
    assert player._preview is None and not side.tool.confirm_button.isVisible()
    controller.close_project()  # closing the project closes the settings
    assert side.tool is None and panel._locked is False and view._locked is False
    assert side._tabs.isVisible() and panel.timeline._add_track.isEnabled()


def test_space_is_typed_in_a_text_and_plays_elsewhere(qtbot, window):
    from PySide6.QtCore import Qt

    controller, player, side = window.controller, window.player, window.editor.side_panel
    controller.create_project("Clavier")
    window._show_page(window.editor)
    window.show()
    window.activateWindow()
    qtbot.waitActive(window)
    window.editor.timeline_panel.text_action.trigger()
    edit = side.tool.edit
    qtbot.waitUntil(edit.hasFocus)
    for key in ("a", " ", "b"):
        qtbot.keyClicks(edit, key)
    qtbot.keyClick(edit, Qt.Key.Key_Left)
    qtbot.keyClicks(edit, "c")
    assert edit.toPlainText() == "a cb" and not player.playing
    side.tool._play_button.click()
    assert player.playing
    qtbot.keyClick(edit, Qt.Key.Key_Escape)  # cancels
    assert side.tool is None and not player.playing and controller.project.duration == 0


def test_volume_is_heard_before_being_applied(qtbot, window):
    controller, player, side = window.controller, window.player, window.editor.side_panel
    controller.create_project("Volume")
    window._show_page(window.editor)
    sound = _import(qtbot, controller, "tone.wav")
    controller.add_media_clip(sound.id, 0.0)
    clip_id = next(iter(controller.selected_clips))
    window.editor.timeline_panel._edit_volume(controller.project.find_clip(clip_id)[1], {clip_id})
    side.tool.editor._slider.setValue(30)
    qtbot.waitUntil(lambda: player._current.find_clip(clip_id)[1].volume == 0.3, timeout=2000)
    assert controller.project.find_clip(clip_id)[1].volume == 1.0
    side.tool.confirm_button.click()
    assert controller.project.find_clip(clip_id)[1].volume == 0.3


def test_choosing_an_applied_effect_modifies_it(qtbot, window):
    controller, side, panel = window.controller, window.editor.side_panel, window.editor.timeline_panel
    controller.create_project("Doublon")
    window._show_page(window.editor)
    image = _import(qtbot, controller, "image.png")
    controller.add_media_clip(image.id, 0.0)
    clip_id = next(iter(controller.selected_clips))
    controller.add_effect({clip_id}, "blur", {"strength": 70}, {"strength": [(0, 10), (2, 70)]})
    panel.open_effects()
    _choose(side.tool, "Flou")
    assert side.tool._keyframes == {"strength": [(0, 10), (2, 70)]}  # its settings, not the default ones
    side.tool._show_list()
    _choose(side.tool, "Saturation")
    assert side.tool._keyframes == {}
    _choose(side.tool, "Flou")
    side.tool._go_to(2.0)
    side.tool._editors["strength"]._slider.setValue(30)
    side.tool.confirm_button.click()
    (effect,) = controller.project.find_clip(clip_id)[1].effects
    assert effect.keyframes == {"strength": [(0, 10), (2, 30)]}


def test_preview_only_plays_the_selected_clip(qtbot, window):
    controller, player = window.controller, window.player
    side, panel = window.editor.side_panel, window.editor.timeline_panel
    controller.create_project("Lecture")
    window._show_page(window.editor)
    video = _import(qtbot, controller, "sample.mp4")
    for start in (0.0, 2.0, 4.0):
        controller.add_media_clip(video.id, start)
    middle = controller.project.tracks_of("video")[0].clips[1]
    controller.select_clips([middle.id])
    panel.open_effects()
    _choose(side.tool, "Flou")
    player.seek(middle.end - 0.2)
    side.tool._play_button.click()
    qtbot.waitUntil(lambda: not player.playing, timeout=3000)
    assert middle.end - 0.05 < player.position < middle.end  # on its last picture

    side.tool._play_button.click()  # at the end: starts again
    assert player.playing and middle.start <= player.position < middle.start + 0.1
    side.tool._play_button.click()
    player.seek(middle.start + 1.0)
    side.tool._play_button.click()  # in the middle: goes on
    assert player.position == pytest.approx(middle.start + 1.0, abs=0.1)
    side.tool._play_button.click()
    player.seek(5.0)
    side.tool._play_button.click()  # outside: goes back to the clip
    assert player.position < middle.start + 0.1
    side.tool.reject()
    assert not player.playing

    last = controller.project.tracks_of("video")[0].clips[2]
    controller.select_clips([last.id])
    panel.open_effects()
    player.seek(last.end - 0.1)
    side.tool._play_button.click()
    qtbot.waitUntil(lambda: not player.playing, timeout=3000)
    assert last.contains(player.position)  # its last picture, not the black one after the montage
    side.tool.reject()

    player.seek(middle.end - 0.1)
    player.play()  # without settings, the whole montage is played
    qtbot.waitUntil(lambda: player.position > middle.end + 0.1, timeout=3000)
    player.pause()


def test_unsaved_changes_are_asked_in_french(qtbot, window, monkeypatch):
    from PySide6.QtCore import Qt

    from edison.model.project import TextContent

    controller = window.controller
    controller.create_project("<b>Montage</b>")
    window._show_page(window.editor)
    seen = []

    def answer(action):
        """Use the next message as the user would, then return the answer of the window."""
        def run(dialog):
            dialog.show()
            seen.append([button.text() for button in dialog.buttons.values()])
            action(dialog)
        monkeypatch.setattr(messages.MessageDialog, "exec", run)
        return window._confirm_discard()

    assert answer(None) is True and not seen  # nothing to save: no question
    controller.add_text(0.0, TextContent("a"))
    assert controller.is_dirty
    assert answer(lambda dialog: qtbot.keyClick(dialog, Qt.Key.Key_Escape)) is False
    assert answer(lambda dialog: dialog.close()) is False
    assert answer(lambda dialog: dialog.buttons[messages.DISCARD].click()) is True
    assert controller.is_dirty
    assert answer(lambda dialog: qtbot.keyClick(dialog, Qt.Key.Key_Return)) is True  # saves
    assert not controller.is_dirty
    assert seen[0] == ["Ne pas enregistrer", "Annuler", "Enregistrer"]


def test_enter_never_deletes_a_project(qtbot, window, monkeypatch):
    from PySide6.QtCore import Qt

    window.controller.create_project("Important")
    path = Path(window.controller.path)

    def press_enter(dialog):
        dialog.show()
        qtbot.keyClick(dialog, Qt.Key.Key_Return)

    monkeypatch.setattr(messages.MessageDialog, "exec", press_enter)
    window.delete_project(str(path), "Important")
    assert path.exists()


def test_long_lists_are_shortened():
    assert messages.bullet_list(["a", "b"]) == "• a\n• b"
    assert messages.bullet_list([str(i) for i in range(20)]).endswith("• 7\n… et 12 de plus")


def test_delete_key_removes_the_selected_media(qtbot, window):
    from PySide6.QtCore import Qt

    controller, media_list = window.controller, window.editor.import_panel._list
    controller.create_project("Médias")
    window._show_page(window.editor)
    window.show()
    window.activateWindow()
    qtbot.waitActive(window)
    video = _import(qtbot, controller, "sample.mp4")
    controller.add_media_clip(video.id, 0.0)
    _import(qtbot, controller, "tone.wav")  # the most recent one is first, after "+"

    def click(row):
        rect = media_list.visualItemRect(media_list.item(row))
        qtbot.mouseClick(media_list.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())

    clips = len(list(controller.project.iter_clips()))
    click(1)
    assert controller.selected_clips  # the clip is still selected, but the media was clicked last
    qtbot.keyClick(media_list, Qt.Key.Key_Delete)
    assert [media.name for media in controller.project.media] == [video.name]
    assert len(list(controller.project.iter_clips())) == clips

    click(1)
    qtbot.keyClick(media_list, Qt.Key.Key_Delete)  # used in the timeline: refused
    assert len(controller.project.media) == 1 and len(list(controller.project.iter_clips())) == clips

    controller.select_clips([next(controller.project.iter_clips())[1].id])  # now the key is for the clip
    assert media_list.selected_media() is None
    qtbot.keyClick(media_list, Qt.Key.Key_Delete)
    assert controller.project.duration == 0
    controller.undo_stack.undo()
    controller.undo_stack.undo()
    assert len(controller.project.media) == 2


def test_work_is_recovered_after_a_crash(qtbot, window, monkeypatch):
    from edison.controller.recent import find_backup
    from edison.model.project import TextContent

    controller = window.controller
    controller.create_project("Panne")
    path = controller.path
    controller.back_up()
    assert find_backup(path) is None  # nothing to save
    controller.add_text(0.0, TextContent("Précieux"))
    saved = path.read_text(encoding="utf-8")
    controller.back_up()
    assert path.read_text(encoding="utf-8") == saved and controller.is_dirty
    backup = find_backup(path)
    content = backup.read_bytes()

    controller.save()
    assert find_backup(path) is None  # not needed any more
    controller.undo_stack.undo()
    controller.back_up()
    controller.close_project()
    assert find_backup(path) is None  # closed normally
    path.write_text(saved, encoding="utf-8")

    def crash_then_answer(answer):
        controller.close_project()
        backup.write_bytes(content)  # what a crash leaves
        modified = path.stat().st_mtime_ns
        os.utime(backup, ns=(modified, modified))  # same time: the clock of the files is not precise on Windows
        monkeypatch.setattr(messages, "ask_recovery", lambda *_args: answer)
        window.open_project(str(path))

    crash_then_answer(messages.CANCEL)
    assert controller.project is None and find_backup(path) is not None
    crash_then_answer(messages.RECOVER)
    assert controller.path == path and controller.is_dirty
    assert [clip.text.content for _, clip in controller.project.iter_clips()] == ["Précieux"]
    assert find_backup(path) is not None  # kept until the project is saved
    crash_then_answer(messages.DISCARD)
    assert controller.project.duration == 0 and not controller.is_dirty and find_backup(path) is None
    backup.write_text("{", encoding="utf-8")  # unreadable: ignored
    assert find_backup(path) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts")
def test_windows_shortcut(tmp_path):
    from edison.config import WINDOWS_APP_ID
    from edison.shortcut import create_shortcut

    create_shortcut(tmp_path / "Edison.lnk")
    content = (tmp_path / "Edison.lnk").read_bytes()
    for text in ("-m edison", "pythonw.exe", "logo.ico", WINDOWS_APP_ID):
        assert text.encode("utf-16-le") in content
