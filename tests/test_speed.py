"""Slow motion and fast motion."""

import numpy as np
import pytest

from edison.config import SAMPLE_RATE
from edison.model import editing
from edison.model.project import AUDIO, VIDEO, Project, TextContent
from edison.render.audio_effects import AudioEffectCache
from edison.render.renderer import MediaSources, mix_audio, render_frame
from test_ui import _import, window  # noqa: F401 (fixture)


def _clips(project):
    return [clip for kind in (VIDEO, AUDIO) for track in project.tracks_of(kind) for clip in track.clips]


def test_speed_changes_the_length_of_the_linked_clips(project, video_media):
    video, sound = editing.add_media(project, video_media, 1.0)
    editing.set_speed(project, {video.id}, 2.0)
    for clip in (video, sound):
        assert (clip.start, clip.duration, clip.speed) == (1.0, pytest.approx(1.0), 2.0)
        assert clip.source_end == pytest.approx(video_media.duration)
    editing.set_speed(project, {sound.id}, 0.5)
    assert video.duration == pytest.approx(4.0)
    assert Project.from_dict(project.to_dict()).find_clip(video.id)[1].speed == 0.5


def test_pictures_follow_the_speed(project, video_media):
    video, _ = editing.add_media(project, video_media, 0.0)
    sources = MediaSources()
    normal = [render_frame(project, time, 320, 180, sources) for time in (0.4, 1.0, 1.8)]
    for speed in (2.0, 0.5):
        editing.set_speed(project, {video.id}, speed)
        for time, picture in zip((0.4, 1.0, 1.8), normal):
            assert np.array_equal(render_frame(project, time / speed, 320, 180, sources), picture)
    sources.close()


def test_cut_trim_and_merge_at_another_speed(project, video_media):
    video, _ = editing.add_media(project, video_media, 0.0)
    editing.set_speed(project, {video.id}, 2.0)
    editing.cut_clips(project, editing.expand_links(project, {video.id}), 0.4)
    left, right = project.tracks_of(VIDEO)[0].clips
    assert right.in_point == pytest.approx(0.8) and left.source_end == pytest.approx(0.8)
    assert editing.can_merge(left, right)
    assert editing.trim_bounds(project, right.id, "end")[1] == pytest.approx(0.0, abs=1e-6)  # end of the file
    editing.trim_clip(project, right.id, "start", 0.1)
    assert right.in_point == pytest.approx(1.0)
    editing.trim_clip(project, right.id, "start", -5.0)  # stops at the other clip
    assert right.start == pytest.approx(0.4) and right.in_point == pytest.approx(0.8)
    editing.merge_clips(project, project.tracks_of(VIDEO)[0].id, left.id, right.id)
    assert all(clip.duration == pytest.approx(1.0) for clip in _clips(project)) and len(_clips(project)) == 2


def test_impossible_speeds_change_nothing(project, video_media):
    first, _ = editing.add_media(project, video_media, 0.0)
    editing.add_media(project, video_media, 2.5)
    before = project.timeline_state()
    with pytest.raises(editing.EditError, match="place"):
        editing.set_speed(project, {first.id}, 0.5)
    text = editing.add_text(project, 0.0, TextContent("a"))
    with pytest.raises(editing.EditError):
        editing.set_speed(project, {text.id}, 2.0)
    editing.delete_clips(project, {text.id})
    assert [t for t in project.timeline_state()["tracks"] if t["kind"] != "text"] == before["tracks"]


def test_keyframes_stay_on_the_same_pictures(project, video_media):
    video, _ = editing.add_media(project, video_media, 0.0)
    editing.add_effect(project, {video.id}, "blur", {"strength": 10}, {"strength": [(0.5, 0), (1.0, 50)]})
    editing.set_speed(project, {video.id}, 2.0)
    effect = video.effects[0]
    assert effect.params_at(video.source_time(0.5))["strength"] == 50
    assert video.from_source(effect.keyframes) == {"strength": [(0.25, 0), (0.5, 50)]}
    editing.update_effect(project, video.id, effect.id, {}, {"strength": [(0.1, 5)]})
    assert effect.keyframes["strength"][0][0] == pytest.approx(0.2)


@pytest.mark.parametrize("speed", [0.5, 2.0])
def test_sound_keeps_its_pitch(project, video_media, audio_store, speed):
    video, _ = editing.add_media(project, video_media, 0.0)
    editing.set_speed(project, {video.id}, speed)
    count = int(video.duration * SAMPLE_RATE)
    cache = AudioEffectCache(audio_store)
    assert not mix_audio(project, 0, count, audio_store, cache).any()  # not ready: silent, never at the wrong speed
    sound = mix_audio(project, 0, count, audio_store, cache, compute=True)[:, 0]
    middle = sound[count // 4:3 * count // 4]
    assert np.argmax(np.abs(np.fft.rfft(middle))) * SAMPLE_RATE / len(middle) == pytest.approx(440, abs=4)
    tail = sound[int(count * 0.85):int(count * 0.95)]
    assert np.abs(tail).max() > 0.3 * np.abs(sound).max()  # until the end


def test_speed_panel(qtbot, window):  # noqa: F811
    controller, player, side = window.controller, window.player, window.editor.side_panel
    controller.create_project("Vitesse")
    window._show_page(window.editor)
    media = _import(qtbot, controller, "sample.mp4")
    controller.add_media_clip(media.id, 0.0)
    controller.add_media_clip(media.id, 3.0)
    clip = controller.project.tracks_of(VIDEO)[0].clips[0]
    window.editor.timeline_panel._edit_speed(clip, {clip.id})
    side.tool.choose(2.0)
    qtbot.waitUntil(lambda: player._current.find_clip(clip.id)[1].duration == pytest.approx(1.0), timeout=2000)
    assert clip.duration == pytest.approx(2.0) and player._range == (0.0, pytest.approx(1.0))
    side.tool.choose(0.5)  # no room
    qtbot.waitUntil(lambda: not side.tool.confirm_button.isEnabled(), timeout=2000)
    assert "place" in side.tool.status.text()
    side.tool.choose(1.5)
    qtbot.waitUntil(side.tool.confirm_button.isEnabled, timeout=2000)
    side.tool.confirm_button.click()
    assert controller.project.find_clip(clip.id)[1].speed == 1.5
    window.editor.timeline_panel.timeline.grab()
    controller.undo_stack.undo()
    assert controller.project.find_clip(clip.id)[1].speed == 1.0
