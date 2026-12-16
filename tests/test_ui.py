"""Interface tests with pytest-qt."""

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from edison.ui import import_panel, theme
from edison.ui.main_window import MainWindow

ASSETS = Path(__file__).parent / "assets"


@pytest.fixture
def window(qtbot, qapp, tmp_path):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    qapp.setStyleSheet(theme.stylesheet())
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
    monkeypatch.setattr(import_panel.QMessageBox, "warning", lambda *args: shown.append(args[2]))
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


def test_text_is_added_then_modified_with_the_dialog(qtbot, window, monkeypatch):
    from PySide6.QtGui import QColor

    from edison.ui.text_dialog import TextDialog

    controller, panel = window.controller, window.editor.timeline_panel
    controller.create_project("Texte")
    window._show_page(window.editor)

    def answer(write, accept=True):
        def fake_exec(dialog):
            write(dialog)
            dialog._update_preview()
            assert controller.project.duration == duration_before  # only a copy is modified
            dialog.accept() if accept else dialog.reject()
        monkeypatch.setattr(TextDialog, "exec", fake_exec)

    duration_before = 0
    answer(lambda dialog: dialog.edit.setPlainText("Annulé"), accept=False)
    panel.text_action.trigger()
    assert controller.project.duration == 0 and window.player.duration == 0

    def write(dialog):
        dialog.edit.setPlainText("")
        assert not dialog.apply_button.isEnabled()
        dialog.edit.setPlainText("Bonjour")
        assert dialog.apply_button.isEnabled()

    answer(write)
    panel.text_action.trigger()
    (clip,) = controller.project.tracks_of("text")[0].clips
    assert clip.text.content == "Bonjour" and controller.selected_clips == {clip.id}

    duration_before = controller.project.duration
    answer(lambda dialog: dialog.editors["color"].set_color(QColor("#00ff00")))
    panel._on_clip_double_clicked(clip.id)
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


def test_effect_is_animated_with_the_dialog(qtbot, window, monkeypatch):
    from edison.ui.effects_dialog import EffectsDialog

    controller, player, panel = window.controller, window.player, window.editor.timeline_panel
    controller.create_project("Animation")
    window._show_page(window.editor)
    image = _import(qtbot, controller, "image.png")
    controller.add_media_clip(image.id, 2.0)
    clip_id = next(iter(controller.selected_clips))
    controller.trim_clip(clip_id, "start", 1.0)  # the clip goes from 3 s to 7 s
    monkeypatch.setattr(EffectsDialog, "exec", lambda dialog: script(dialog))

    def script(dialog):
        dialog._list.setCurrentRow([dialog._list.item(i).text() for i in range(dialog._list.count())].index("Flou"))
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
        dialog._apply()

    panel.open_effects()
    effect = controller.project.find_clip(clip_id)[1].effects[0]
    assert effect.keyframes == {"strength": [(1.0, 10.0), (pytest.approx(3.0), 90.0)]}  # times of the source

    def script(dialog):
        assert dialog._keyframes["strength"] == [(0.0, 10), (pytest.approx(2.0), 90)]
        for time in (0.0, 2.0):
            dialog._go_to(time)
            dialog._diamonds["strength"].click()
        assert dialog._keyframes == {}
        dialog._apply()

    clip = controller.project.find_clip(clip_id)[1]
    panel._edit_effect(clip, clip.effects[0])
    effect = controller.project.find_clip(clip_id)[1].effects[0]
    assert effect.keyframes == {} and effect.params == {"strength": 90}
    controller.undo_stack.undo()
    assert controller.project.find_clip(clip_id)[1].effects[0].keyframes

    def script(dialog):  # an effect without animated setting, and the audio effects, have no keyframe bar
        dialog._list.setCurrentRow([dialog._list.item(i).text() for i in range(dialog._list.count())].index(
            "Couleurs négatives"))
        assert dialog._keyframe_panel.isHidden()
        dialog.reject()

    panel.open_effects()
    controller.clear_selection()

    def script(dialog):
        dialog._show_effect("blur")
        dialog._diamonds["strength"].click()
        dialog._apply()

    panel.open_effects()  # effect block
    (block,) = controller.project.tracks_of("effect")[0].clips
    assert list(block.effects[0].keyframes) == ["strength"]
    window.editor.timeline_panel.timeline.grab()
