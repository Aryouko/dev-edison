"""Animated effect parameters."""

import numpy as np
import pytest

from edison.effects import VIDEO, effects_of
from edison.model import editing
from edison.model.project import ProjectFileError, load_project, save_project, value_at
from edison.render.renderer import MediaSources, render_frame

FADE_TO_GREY = {"strength": [(0.5, 0), (1.5, 100)]}


@pytest.fixture
def animated(project, video_media):
    """Video becoming black and white between 0.5 s and 1.5 s."""
    video, _audio = editing.add_media(project, video_media, 3.0)
    editing.add_effect(project, {video.id}, "black_and_white", {"strength": 100}, FADE_TO_GREY)
    return project, video


def colorfulness(project, time):
    sources = MediaSources()
    try:
        frame = render_frame(project, time, 160, 90, sources).astype(int)
    finally:
        sources.close()
    return (frame.max(axis=2) - frame.min(axis=2)).mean()


def test_value_between_before_and_after_the_keyframes():
    points = [(1.0, 10.0), (2.0, 20.0), (4.0, 0.0)]
    assert [value_at(points, t) for t in (0, 1, 1.5, 2, 3, 4, 9)] == [10, 10, 15, 20, 10, 0, 0]
    assert value_at([(1.0, 7.0)], 3) == 7


def test_the_effect_changes_during_the_clip(animated):
    project, _ = animated
    start, middle, end = (colorfulness(project, t) for t in (3.1, 4.0, 4.8))
    assert start > middle > end
    assert end < 3


def test_the_animation_stays_on_the_same_pictures(animated):
    project, video = animated
    reference = colorfulness(project, 4.0)
    editing.trim_clip(project, video.id, "start", 0.7)  # the picture of 4.0 s does not move
    assert colorfulness(project, 4.0) == pytest.approx(reference)
    editing.cut_clips(project, editing.expand_links(project, {video.id}), 4.2)
    left, right = project.tracks_of("video")[0].clips
    assert left.effects[0].keyframes == right.effects[0].keyframes
    assert left.effects[0].keyframes is not right.effects[0].keyframes
    assert colorfulness(project, 4.0) == pytest.approx(reference)
    assert editing.can_merge(left, right)
    editing.update_effect(project, right.id, right.effects[0].id, {"strength": 100}, {})
    assert not editing.can_merge(left, right)


def test_times_are_counted_from_the_beginning_of_a_trimmed_clip(animated):
    project, video = animated
    editing.trim_clip(project, video.id, "start", 0.5)
    effect = video.effects[0]
    editing.update_effect(project, video.id, effect.id, {"strength": 0}, {"strength": [(1.0, 5), (0.0, 1)]})
    assert effect.keyframes == {"strength": [(0.5, 1.0), (1.5, 5.0)]}  # sorted, in source time
    editing.update_effect(project, video.id, effect.id, {"strength": 3})
    assert effect.keyframes and effect.params == {"strength": 3}


def test_keyframes_are_saved(tmp_path, animated):
    project, _ = animated
    path = tmp_path / "animated.edison"
    save_project(project, path)
    assert load_project(path).to_dict() == project.to_dict()
    path.write_text(path.read_text().replace('"keyframes": {', '"keyframes": {"size": [[1]], '))
    with pytest.raises(ProjectFileError):
        load_project(path)


@pytest.mark.parametrize("effect", effects_of(VIDEO), ids=lambda e: e.type_id)
def test_every_parameter_can_be_animated(effect):
    picture = np.random.default_rng(0).integers(0, 255, (90, 160, 3), dtype=np.uint8)
    for param in effect.params:
        if param.can_animate:
            for value in np.linspace(param.minimum, param.maximum, 7):  # values between the steps of the slider
                result = effect.apply(picture.copy(), 0.4, effect.values({param.name: value}), 3.0)
                assert result.shape == picture.shape
