"""Integration tests: import, render_frame, audio mix and export."""

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from edison.config import SAMPLE_RATE
from edison.media.ffmpeg import ffmpeg_exe
from edison.media.probe import UnsupportedMediaError, probe_media
from edison.media.storyboard import build_storyboard, keyframe_times
from edison.media.video_decoder import VideoDecoder
from edison.model import editing
from edison.render.exporter import ExportError, ExportSettings, export_project
from edison.render.renderer import MediaSources, mix_audio, render_frame

ASSETS = Path(__file__).parent / "assets"


def test_probe_reads_the_video_properties(video_media):
    assert video_media.kind == "video"
    assert (video_media.width, video_media.height) == (320, 180)
    assert video_media.duration == pytest.approx(2.0, abs=0.1)
    assert video_media.has_audio


def test_unsupported_file_is_refused(tmp_path):
    fake = tmp_path / "notes.txt"
    fake.write_text("not a media")
    with pytest.raises(UnsupportedMediaError):
        probe_media(str(fake))


def test_render_frame_shows_the_top_clip(project, video_media):
    editing.add_media(project, video_media, 1.0)
    sources = MediaSources()
    try:
        empty = render_frame(project, 0.5, 160, 90, sources)
        frame = render_frame(project, 1.5, 160, 90, sources)
    finally:
        sources.close()
    assert frame.shape == (90, 160, 3)
    assert empty.max() == 0
    assert frame.mean() > 20


def test_mix_applies_volume(project, video_media, audio_store):
    video, audio = editing.add_media(project, video_media, 0.0)
    loud = mix_audio(project, 0, SAMPLE_RATE // 2, audio_store)
    editing.set_volume(project, {audio.id}, 0.5)
    quiet = mix_audio(project, 0, SAMPLE_RATE // 2, audio_store)
    assert np.abs(loud).max() > 0.1
    assert np.abs(quiet).max() == pytest.approx(np.abs(loud).max() / 2, rel=0.05)


def test_export_of_a_short_montage_is_readable(tmp_path, project, video_media, audio_media, audio_store):
    clips = editing.add_media(project, video_media, 0.0)
    editing.cut_clips(project, {c.id for c in clips}, 1.0)
    editing.add_media(project, audio_media, 0.5)
    output = tmp_path / "montage.mp4"
    progress = []
    export_project(project, ExportSettings(str(output), width=320, height=180, fps=24), audio_store,
                   on_progress=lambda fraction, _remaining: progress.append(fraction))
    exported = probe_media(str(output))
    assert exported.duration == pytest.approx(2.0, abs=0.1)
    assert exported.has_audio
    assert progress[-1] == pytest.approx(1.0)


def test_export_of_an_empty_timeline_fails(tmp_path, project, audio_store):
    with pytest.raises(ExportError):
        export_project(project, ExportSettings(str(tmp_path / "empty.mp4")), audio_store)


@pytest.mark.parametrize("through_link", [False, True])
def test_export_never_overwrites_a_source_file(tmp_path, project, audio_store, through_link):
    source = tmp_path / "source.mp4"
    shutil.copy(ASSETS / "sample.mp4", source)
    content = source.read_bytes()
    media = probe_media(str(source))
    project.media.append(media)
    editing.add_media(project, media, 0.0)
    output = source
    if through_link:  # the same file under another name
        output = tmp_path / "link.mp4"
        os.link(source, output)
    with pytest.raises(ExportError):
        export_project(project, ExportSettings(str(output), width=320, height=180), audio_store)
    assert source.read_bytes() == content


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotated_video_is_displayed_upright(tmp_path, angle):
    """Phones record portrait videos as landscape pictures with a rotation tag."""
    path = tmp_path / "phone.mp4"
    subprocess.run([ffmpeg_exe(), "-v", "error", "-display_rotation", str(angle), "-i", str(ASSETS / "sample.mp4"),
                    "-c", "copy", str(path)], check=True)
    media = probe_media(str(path))
    assert (media.width, media.height) == ((320, 180) if angle == 180 else (180, 320))
    # Reference: the ffmpeg executable applies the rotation by itself
    raw = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], check=True, capture_output=True).stdout
    expected = np.frombuffer(raw, np.uint8).reshape(media.height, media.width, 3).astype(int)
    decoder = VideoDecoder(str(path))
    try:
        picture = decoder.frame_at(0.0, media.width, media.height)
    finally:
        decoder.close()
    assert np.abs(picture.astype(int) - expected).mean() < 5


# --------------------------------------------------------------- storyboard
def test_keyframe_times_are_those_of_the_file(tmp_path):
    path = tmp_path / "keyframes.mp4"
    subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(ASSETS / "sample.mp4"), "-an", "-c:v", "libx264",
                    "-force_key_frames", "0,0.6,1.2", "-sc_threshold", "0", str(path)], check=True)
    assert keyframe_times(str(path)) == pytest.approx([0.0, 0.6, 1.2], abs=0.021)


def test_storyboard_follows_the_video(video_media):
    storyboard = build_storyboard(video_media)
    assert len(storyboard.pictures) == 4  # 2 s, one picture every 0.5 s
    assert storyboard.pictures[0].shape[0] == 96
    assert not np.array_equal(storyboard.pictures[0], storyboard.pictures[-1])
    assert [storyboard.index_at(t) for t in (-1, 0, 0.6, 99)] == [0, 0, 1, 3]
    assert build_storyboard(video_media, is_cancelled=lambda: True) is None


# ------------------------------------------------------------------- images
def test_image_is_imported_as_a_picture_of_fixed_duration():
    from edison.config import DEFAULT_IMAGE_DURATION
    from edison.media.probe import video_thumbnail

    image = probe_media(str(ASSETS / "image.png"))
    assert (image.kind, image.duration, image.has_audio) == ("image", DEFAULT_IMAGE_DURATION, False)
    assert (image.width, image.height) == (320, 180)
    assert video_thumbnail(image, 160).shape == (90, 160, 3)


def test_unreadable_image_is_refused(tmp_path):
    fake = tmp_path / "broken.png"
    fake.write_text("not an image")
    with pytest.raises(UnsupportedMediaError):
        probe_media(str(fake))


def test_image_goes_on_a_video_track_can_be_extended_and_is_rendered(project):
    image = probe_media(str(ASSETS / "image.png"))
    project.media.append(image)
    (clip,) = editing.add_media(project, image, 0.0)
    assert project.find_clip(clip.id)[0].kind == "video"
    editing.trim_clip(project, clip.id, "end", 10.0)  # an image has no length limit
    assert clip.duration == pytest.approx(15.0)
    sources = MediaSources()
    try:
        frame = render_frame(project, 12.0, 160, 90, sources)
    finally:
        sources.close()
    assert frame.mean() > 20


def test_transparent_image_is_superimposed_on_the_video(tmp_path, project, video_media):
    from PIL import Image

    rgba = np.zeros((180, 320, 4), dtype=np.uint8)
    rgba[:, :160] = (255, 0, 0, 255)  # left half: opaque red, right half: transparent
    path = tmp_path / "half.png"
    Image.fromarray(rgba).save(path)
    image = probe_media(str(path))
    project.media.append(image)
    editing.add_media(project, video_media, 0.0)
    (overlay,) = editing.add_media(project, image, 0.0, project.tracks_of("video")[0].id)  # goes on a new top track
    sources = MediaSources()
    try:
        alone = render_frame(project, 1.0, 320, 180, sources)
        editing.set_transform(project, overlay.id, 0.75, 0.5, 0.5)  # right half of the output, half size
        moved = render_frame(project, 1.0, 320, 180, sources)
    finally:
        sources.close()
    assert tuple(alone[90, 40]) == (255, 0, 0)  # opaque part of the image
    assert tuple(alone[90, 280]) != (255, 0, 0) and alone[90, 280].max() > 0  # the video is seen through
    assert tuple(moved[90, 200]) == (255, 0, 0)  # the image moved and shrank
    assert tuple(moved[90, 40]) != (255, 0, 0)


# ----------------------------------------------------------------- rotation
@pytest.fixture
def quadrants(tmp_path):
    """Project showing a square image: red top left, green top right, blue bottom left, white bottom right."""
    from PIL import Image

    from edison.model.project import Project

    pixels = np.zeros((100, 100, 3), dtype=np.uint8)
    pixels[:50, :50], pixels[:50, 50:], pixels[50:, :50], pixels[50:, 50:] = RED, GREEN, BLUE, WHITE
    path = tmp_path / "quadrants.png"
    Image.fromarray(pixels).save(path)
    project = Project.create("Rotation")
    project.width, project.height = 320, 180
    project.media.append(probe_media(str(path)))
    (clip,) = editing.add_media(project, project.media[0], 0.0)
    editing.set_transform(project, clip.id, 0.5, 0.5, 0.5)  # 90 x 90 pixels in the middle of 320 x 180
    return project, clip


RED, GREEN, BLUE, WHITE, BLACK = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)


@pytest.mark.parametrize("angle, expected", [
    (0, (RED, GREEN, BLUE, WHITE)), (90, (BLUE, RED, WHITE, GREEN)), (180, (WHITE, BLUE, GREEN, RED)),
    (-90, (GREEN, WHITE, RED, BLUE))])
def test_quarter_turns_are_clockwise_and_exact(quadrants, angle, expected):
    project, clip = quadrants
    editing.rotate_clips(project, {clip.id}, angle)
    sources = MediaSources()
    frame = render_frame(project, 1.0, 320, 180, sources)
    sources.close()
    assert tuple(tuple(int(v) for v in frame[y, x]) for y, x in ((60, 130), (60, 190), (120, 130), (120, 190))) == expected


def test_any_angle_turns_around_the_centre_like_the_frame_of_the_render_area(quadrants):
    project, clip = quadrants
    editing.set_transform(project, clip.id, 0.5, 0.5, 0.5, 45)
    sources = MediaSources()
    frame = render_frame(project, 1.0, 320, 180, sources)
    large = render_frame(project, 1.0, 640, 360, sources)
    sources.close()
    colors = [tuple(int(v) for v in frame[y, x]) for y, x in ((50, 160), (90, 200), (90, 120), (130, 160))]
    assert colors == [RED, GREEN, BLUE, WHITE]  # the top left corner is now at the top
    assert tuple(frame[50, 120]) == BLACK  # outside of the turned square
    assert frame[:26].max() == 0 and frame[28:32].max() > 0  # the corner is at 90 - 45 * sqrt(2) = 26.4
    reduced = large.reshape(180, 2, 320, 2, 3).mean(axis=(1, 3))
    assert np.abs(frame - reduced).mean() < 1  # same result in the preview and the export


def test_rotation_outside_of_the_picture_is_not_drawn(quadrants):
    project, clip = quadrants
    editing.set_transform(project, clip.id, 3.0, 3.0, 0.5, 30)
    sources = MediaSources()
    assert render_frame(project, 1.0, 320, 180, sources).max() == 0
    sources.close()


def test_rotation_is_normalised_saved_and_prevents_a_merge(tmp_path, quadrants):
    from edison.model.project import load_project, save_project

    project, clip = quadrants
    editing.rotate_clips(project, {clip.id}, 270)
    assert clip.rotation == -90
    path = tmp_path / "rotation.edison"
    save_project(project, path)
    assert load_project(path).to_dict() == project.to_dict()
    editing.cut_clips(project, {clip.id}, 2.0)
    left, right = project.tracks_of("video")[0].clips
    assert editing.can_merge(left, right)
    editing.reset_rotation(project, {right.id})
    assert right.rotation == 0 and not editing.can_merge(left, right)
