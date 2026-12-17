"""Transitions between two touching clips."""

import numpy as np
import pytest
from PySide6.QtCore import Qt

from edison.config import SAMPLE_RATE
from edison.media.probe import probe_media
from edison.model import editing
from edison.model.project import BLACK, CROSSFADE, VIDEO, Media, Project, TextContent
from edison.render.audio_effects import AudioEffectCache
from edison.render.renderer import MediaSources, mix_audio, render_frame
from test_ui import _import, window  # noqa: F401 (fixture)


@pytest.fixture
def colors(tmp_path):
    """Project with a red picture (0 to 5 s) which touches a blue one (5 to 10 s)."""
    import cv2

    project = Project.create("Couleurs")
    project.width, project.height = 64, 36
    for name, bgr in (("rouge", (0, 0, 200)), ("bleu", (200, 0, 0))):
        path = tmp_path / f"{name}.png"
        cv2.imwrite(str(path), np.full((36, 64, 3), bgr, np.uint8))
        media = probe_media(str(path))
        project.media.append(media)
        editing.add_media(project, media, project.duration)
    return project


def _pixel(project, time):
    sources = MediaSources()
    pixel = render_frame(project, time, 64, 36, sources)[18, 32].tolist()
    sources.close()
    return pixel


def test_crossfade_mixes_the_two_clips(colors):
    right = colors.tracks_of(VIDEO)[0].clips[1]
    editing.set_transition(colors, right.id, CROSSFADE, 2.0)
    assert _pixel(colors, 4.9) == [200, 0, 0]
    assert _pixel(colors, 5.5) == pytest.approx([150, 0, 50], abs=1)
    assert _pixel(colors, 6.0) == pytest.approx([100, 0, 100], abs=1)
    assert _pixel(colors, 7.1) == [0, 0, 200]
    assert colors.duration == 10  # no clip is moved


def test_crossfade_of_clips_of_different_sizes(colors):
    left, right = colors.tracks_of(VIDEO)[0].clips
    right.scale = 0.5  # the corners only show the first clip, which must disappear progressively
    editing.set_transition(colors, right.id, CROSSFADE, 2.0)
    sources = MediaSources()
    corner = [render_frame(colors, time, 64, 36, sources)[1, 1, 0] for time in (5.0, 6.0, 6.9, 7.0)]
    sources.close()
    assert corner == pytest.approx([200, 100, 10, 0], abs=2)


def test_fade_to_black(colors):
    right = colors.tracks_of(VIDEO)[0].clips[1]
    editing.set_transition(colors, right.id, BLACK, 2.0)
    assert _pixel(colors, 5.5) == pytest.approx([100, 0, 0], abs=1)
    assert _pixel(colors, 6.0) == pytest.approx([0, 0, 0], abs=1)
    assert _pixel(colors, 6.5) == pytest.approx([0, 0, 100], abs=1)


def test_first_video_goes_on_then_stays_on_its_last_picture(project, video_media):
    left, _ = editing.add_media(project, video_media, 0.0)
    right, _ = editing.add_media(project, video_media, 2.0)
    sources = MediaSources()
    last = render_frame(project, 1.95, 320, 180, sources)
    second = render_frame(project, 2.5, 320, 180, sources)
    editing.set_transition(project, right.id, CROSSFADE, 1.0)
    mixed = render_frame(project, 2.5, 320, 180, sources).astype(int)
    assert np.abs(mixed - (last.astype(int) + second) / 2).mean() < 4
    # The result does not depend on what was shown before (the same file is read at two places)
    for time in (2.9, 2.1, 0.3, 2.5):
        picture = render_frame(project, time, 320, 180, sources)
    assert np.array_equal(picture, mixed)
    sources.close()


def test_sound_is_crossfaded(project, video_media, audio_media, audio_store):
    first = editing.add_media(project, audio_media, 0.0)[0]
    editing.trim_clip(project, first.id, "end", -0.5)  # 0.5 s of sound is left after its end
    video, sound = editing.add_media(project, video_media, 0.5)
    track = project.find_clip(sound.id)[0]
    assert track.touching_before(sound) is first
    editing.set_transition(project, sound.id, CROSSFADE, 0.4)
    assert not video.transition  # nothing before it

    def level(samples, frequency):
        window_ = samples[:, 0] * np.hanning(len(samples))
        bin_ = round(frequency * len(samples) / SAMPLE_RATE)
        return np.abs(np.fft.rfft(window_))[bin_ - 1:bin_ + 2].max()

    def part(start, end, **options):
        return mix_audio(project, int(start * SAMPLE_RATE), int((end - start) * SAMPLE_RATE), audio_store, **options)

    start, end = part(0.5, 0.6), part(0.8, 0.9)
    assert level(start, 660) > level(end, 660) * 3 and level(end, 440) > level(start, 440) * 3
    assert level(part(0.95, 1.05), 660) < level(start, 660) / 50
    # Also with a processed sound, which must be computed beyond the end of the clip
    editing.set_speed(project, {first.id}, 1.25)
    sound.start = video.start = first.end
    cache = AudioEffectCache(audio_store)
    cache.prepare(project)
    after = mix_audio(project, int((first.end + 0.02) * SAMPLE_RATE), 4800, audio_store, cache)
    assert level(after, 660) > level(start, 660) / 4


def test_transitions_follow_the_edits(colors):
    track = colors.tracks_of(VIDEO)[0]
    left, right = track.clips
    with pytest.raises(editing.EditError):
        editing.set_transition(colors, left.id, CROSSFADE, 1.0)
    editing.set_transition(colors, right.id, CROSSFADE, 99.0)
    assert right.transition_duration == editing.MAX_TRANSITION
    assert Project.from_dict(colors.to_dict()).find_clip(right.id)[1].transition == CROSSFADE
    editing.cut_clips(colors, {right.id}, 7.0)
    editing.duplicate_clips(colors, {right.id})
    editing.tidy_transitions(colors)
    assert [clip.transition for clip in track.clips] == ["", CROSSFADE, "", ""]
    assert right.transition_duration == pytest.approx(2.0)  # not longer than its clip
    editing.trim_clip(colors, left.id, "end", -1.0)
    editing.tidy_transitions(colors)
    assert not right.transition and _pixel(colors, 5.5) == [0, 0, 200]


def test_missing_media_does_not_stop_the_rendering(colors):
    right = colors.tracks_of(VIDEO)[0].clips[1]
    editing.set_transition(colors, right.id, CROSSFADE, 2.0)
    colors.media[0] = Media("x", "/nowhere.mp4", VIDEO, 5.0, width=64, height=36, fps=25)
    assert _pixel(colors, 6.0) == pytest.approx([0, 0, 100], abs=1)


def test_transition_panel(qtbot, window):  # noqa: F811
    controller, player, side = window.controller, window.player, window.editor.side_panel
    panel, timeline = window.editor.timeline_panel, window.editor.timeline_panel.timeline
    controller.create_project("Transitions")
    window._show_page(window.editor)
    media = _import(qtbot, controller, "sample.mp4")
    controller.add_media_clip(media.id, 0.0)
    controller.add_media_clip(media.id, 2.0)
    track = controller.project.tracks_of(VIDEO)[0]
    left, right = track.clips
    assert not panel.transition_action.isEnabled()
    controller.select_junction(track.id, left.id, right.id)
    panel.transition_action.trigger()
    assert player._range == (1.0, 4.0) and player._current.find_clip(right.id)[1].transition == CROSSFADE
    timeline.grab()
    side.tool.kind._combo.setCurrentIndex(1)
    side.tool.confirm_button.click()
    right = controller.project.find_clip(right.id)[1]
    (sound,) = controller.project.linked_clips(right)
    assert (right.transition, sound.transition) == (BLACK, BLACK)  # picture and sound together
    timeline.grab()
    controller.move_clips({right.id, sound.id}, 1.0, right.id, track.id)
    assert not controller.project.find_clip(right.id)[1].transition
    controller.undo_stack.undo()
    assert controller.project.find_clip(right.id)[1].transition == BLACK
    controller.set_transition(right.id, "")
    assert not any(clip.transition for _, clip in controller.project.iter_clips())


def test_remove_a_transition(qtbot, window):  # noqa: F811
    controller, side = window.controller, window.editor.side_panel
    panel, timeline = window.editor.timeline_panel, window.editor.timeline_panel.timeline
    controller.create_project("Retirer")
    window._show_page(window.editor)
    media = _import(qtbot, controller, "sample.mp4")
    controller.add_media_clip(media.id, 0.0)
    controller.add_media_clip(media.id, 2.0)
    track = controller.project.tracks_of(VIDEO)[0]
    left, right = track.clips

    def transitions():
        return [clip.transition for _, clip in controller.project.iter_clips() if clip.transition]

    # a click on the icon selects the transition, then "Suppr" removes it (picture and sound), undoable
    controller.set_transition(right.id, CROSSFADE, 1.0)
    index = controller.project.tracks.index(track)
    icon = timeline._transition_icon(timeline._clip_rect(index, right.start, 1.0)).center().toPoint()
    controller.clear_selection()
    assert not panel.delete_action.isEnabled()
    qtbot.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=icon)
    assert controller.selected_junction == (track.id, left.id, right.id) and panel.delete_action.isEnabled()
    panel.delete_action.trigger()
    assert not transitions() and len(controller.project.tracks_of(VIDEO)[0].clips) == 2
    assert not panel.delete_action.isEnabled()
    controller.undo_stack.undo()
    assert transitions() == [CROSSFADE, CROSSFADE]

    # button of the panel, only there when the transition exists
    panel.edit_transition()
    assert not side.tool.remove_button.isHidden()
    side.tool.remove_button.click()
    assert not transitions() and side.tool is None
    panel.edit_transition()
    assert side.tool.remove_button.isHidden()
    side.tool.reject()


def test_texts_can_fade(project):
    editing.add_text(project, 0.0, TextContent("A"), 2.0)
    second = editing.add_text(project, 2.0, TextContent("B"), 2.0)
    editing.set_transition(project, second.id, CROSSFADE, 1.0)
    sources = MediaSources()
    assert render_frame(project, 2.5, 320, 180, sources).any()
    sources.close()
