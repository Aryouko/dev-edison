"""Text clips: editing, drawing, saving."""

import numpy as np
import pytest

from edison.model import editing
from edison.model.editing import EditError
from edison.model.project import TEXT, VIDEO, Project, TextContent, load_project, save_project
from edison.render.renderer import MediaSources, layer_geometry, render_frame
from edison.render.text import FONTS, text_picture

RED = TextContent("Été à Vannes", color="#ff0000", outline=0)


def render(project, time=1.0, width=640, height=360):
    sources = MediaSources()
    try:
        return render_frame(project, time, width, height, sources)
    finally:
        sources.close()


def test_text_goes_on_a_text_track_in_front(project):
    assert not project.tracks_of(TEXT)  # created with the first text
    first = editing.add_text(project, 0.0, RED)
    editing.add_text(project, 2.0, RED)  # same time: another track
    assert len(project.tracks_of(TEXT)) == 2
    editing.add_track(project, VIDEO)
    assert [t.kind for t in project.tracks[:4]] == [TEXT, TEXT, VIDEO, VIDEO]
    editing.trim_clip(project, first.id, "end", 20.0)  # no source: no length limit
    assert first.duration == pytest.approx(25.0)
    editing.delete_clips(project, {c.id for _, c in project.iter_clips()})
    for track in project.tracks_of(TEXT):
        editing.remove_track(project, track.id)
    assert not project.tracks_of(TEXT)


def test_empty_text_is_refused(project):
    clip = editing.add_text(project, 0.0, RED)
    for operation, argument in ((editing.add_text, 0.0), (editing.set_text, clip.id)):
        with pytest.raises(EditError):
            operation(project, argument, TextContent("  \n"))
    assert clip.text == RED


def test_text_is_drawn_over_the_video_at_its_place(project, video_media):
    editing.add_media(project, video_media, 0.0)
    plain = render(project)
    clip = editing.add_text(project, 0.0, RED)
    left, top, width, height = layer_geometry(None, clip, 640, 360)
    frame = render(project)
    changed = np.any(frame != plain, axis=2)
    assert changed[top:top + height, left:left + width].any()
    changed[top:top + height, left:left + width] = False
    assert not changed.any()  # nothing outside of its frame
    assert (frame == (255, 0, 0)).all(axis=2).any()
    editing.set_transform(project, clip.id, 0.5, 0.9, 0.5)
    assert not np.any(render(project)[:180] != plain[:180])


def test_text_has_the_same_look_in_the_preview_and_the_export():
    import cv2

    project = Project.create("Tailles")
    editing.add_text(project, 0.0, TextContent("Edison\ndeux lignes", font="lobster"))
    small, large = render(project, width=640, height=360), render(project, width=1920, height=1080)
    reduced = cv2.resize(large, (640, 360), interpolation=cv2.INTER_AREA)
    assert small.max() == 255
    assert np.abs(small.astype(int) - reduced).mean() < 1.5


def test_long_text_fits_in_the_picture():
    project = Project.create("Long")
    clip = editing.add_text(project, 0.0, TextContent("un texte beaucoup trop long " * 8, size=30))
    left, _, width, _ = layer_geometry(None, clip, 640, 360)
    assert left >= 0 and width <= 640


@pytest.mark.parametrize("font", FONTS)
def test_every_font_draws_french_accents(font):
    def letter(character):
        return text_picture(TextContent(character, font=font), 200, 200)

    missing = letter("")  # no font has this character
    drawn = [letter(character) for character in "éèàçùêœÉÇ"]
    assert all(not np.array_equal(picture, missing) for picture in drawn)


def test_unknown_settings_of_a_project_file_are_replaced():
    assert text_picture(TextContent("a", font="?", color="?", align="?"), 50, 50).shape == (50, 50, 4)


def test_text_supports_effects_cut_merge_and_saving(tmp_path, project):
    clip = editing.add_text(project, 0.0, RED)
    before = render(project)
    editing.add_effect(project, {clip.id}, "blur", {"strength": 60})
    assert not np.array_equal(render(project), before)
    editing.cut_clips(project, {clip.id}, 2.0)
    track = project.tracks_of(TEXT)[0]
    left, right = track.clips
    editing.set_text(project, right.id, TextContent("autre"))
    assert left.text == RED and not editing.can_merge(left, right)
    path = tmp_path / "text.edison"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded.to_dict() == project.to_dict()
    assert loaded.tracks_of(TEXT)[0].clips[0].text == RED
    editing.set_text(project, right.id, RED)
    editing.merge_clips(project, track.id, left.id, right.id)
    assert len(track.clips) == 1
