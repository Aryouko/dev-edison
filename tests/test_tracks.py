"""Tracks which are hidden or muted."""

import json

import numpy as np

from edison.config import SAMPLE_RATE
from edison.model import editing
from edison.model.project import AUDIO, EFFECT, TEXT, VIDEO, Project, TextContent
from edison.render.renderer import MediaSources, mix_audio, render_frame, visible_layers
from test_ui import _import, window  # noqa: F401 (fixture)


def _track(project, kind):
    return project.tracks_of(kind)[0]


def test_hidden_tracks_are_neither_seen_nor_heard(project, video_media, audio_store):
    editing.add_media(project, video_media, 0.0)
    editing.add_text(project, 0.0, TextContent("Bonjour"))
    editing.add_effect_block(project, 0.0, "negative", {})
    sources = MediaSources()

    def picture():
        return render_frame(project, 0.5, 320, 180, sources)

    full = picture()
    for kind in (TEXT, EFFECT, VIDEO):
        editing.toggle_track(project, _track(project, kind).id)
        assert not np.array_equal(picture(), full)
        editing.toggle_track(project, _track(project, kind).id)
        assert np.array_equal(picture(), full)
    editing.toggle_track(project, _track(project, TEXT).id)
    assert [clip.text for clip, _ in visible_layers(project, 0.5)] == [None]  # not selectable either
    sources.close()

    assert np.abs(mix_audio(project, 0, SAMPLE_RATE, audio_store)).max() > 0.01
    editing.toggle_track(project, _track(project, AUDIO).id)
    assert not mix_audio(project, 0, SAMPLE_RATE, audio_store).any()
    assert project.duration == editing.DEFAULT_TEXT_DURATION  # the montage keeps its length


def test_hidden_is_saved_and_old_projects_are_read(project):
    _track(project, AUDIO).hidden = True
    data = json.loads(json.dumps(project.to_dict()))
    assert [t.hidden for t in Project.from_dict(data).tracks] == [False, True, False]
    for track in data["tracks"]:
        del track["hidden"]
    assert not any(t.hidden for t in Project.from_dict(data).tracks)


def test_track_is_hidden_from_its_header(qtbot, window):  # noqa: F811
    from PySide6.QtCore import QPoint, Qt

    from edison.ui.timeline import HEADER_WIDTH

    controller, timeline = window.controller, window.editor.timeline_panel.timeline
    controller.create_project("Pistes")
    window._show_page(window.editor)
    window.show()
    _import(qtbot, controller, "sample.mp4")
    controller.add_media_clip(controller.project.media[0].id, 0.0)
    button = QPoint(HEADER_WIDTH - 22, int(timeline._track_top(0)) + 24)
    qtbot.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=button)
    assert controller.project.tracks[0].hidden
    timeline.grab()
    qtbot.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=button - QPoint(60, 0))  # the name does nothing
    assert controller.project.tracks[0].hidden
    controller.undo_stack.undo()
    assert not controller.project.tracks[0].hidden
