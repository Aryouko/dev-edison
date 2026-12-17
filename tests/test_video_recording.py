"""Recording of the webcam and of the screen, with simulated pictures (no real device is opened)."""

import math
import os
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import av
import numpy as np
import pytest
from PySide6.QtCore import QObject, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame

from edison.config import recordings_dir
from edison.controller import capture
from edison.controller.capture import Source, best_format
from edison.media.audio import decode_to_cache, open_samples
from edison.media.probe import probe_media
from edison.media.video_writer import VideoWriter, finish_video
from edison.ui import camera_panel, record_panel
from test_recording import FakeSoundDevice, _record, _stop, microphone, studio  # noqa: F401 (fixtures)
from test_ui import window  # noqa: F401


class FakeDevice(QObject):
    """Sends 25 red pictures per second, with an odd size."""

    silent = False

    def __init__(self, video_capture):
        super().__init__(video_capture)
        self._capture = video_capture
        self._timer = QTimer(self, interval=40)
        self._timer.timeout.connect(self._send)
        self._timer.start()

    def _send(self):
        if not self.silent:
            image = QImage(321, 181, QImage.Format.Format_RGB32)
            image.fill(QColor("#ff0000"))
            self._capture._encoder.add_frame(QVideoFrame(image))


@pytest.fixture
def camera(monkeypatch, microphone):  # noqa: F811
    """Replace the webcam and the screen; the list receives the sources which have been opened."""
    opened = []

    def open_source(self, source):
        self.close_source()
        opened.append(source.label)
        self._device = FakeDevice(self)

    def close_source(self):
        device, self._device = self._device, None
        if device is not None:
            device._timer.stop()

    monkeypatch.setattr(capture.VideoCapture, "open", open_source)
    monkeypatch.setattr(capture.VideoCapture, "close_source", close_source)
    monkeypatch.setattr(camera_panel, "video_sources", lambda: [
        Source("Webcam : Test", object()), Source("Écran", QGuiApplication.primaryScreen())])
    return opened


def _write(path, times, end):
    writer = VideoWriter(path)
    for number, time in enumerate(times):
        pixels = np.zeros((181, 321, 4), np.uint8)
        pixels[:, :, 2] = 250 if number % 2 else 0  # red or black
        writer.add(pixels, 100.0 + time)
    writer.close(100.0 + end)
    return writer


def test_irregular_pictures_give_a_regular_video(tmp_path):
    writer = _write(tmp_path / "a.partie.mp4", [0.0, 0.01, 0.1, 0.5, 0.51, 0.9], 2.0)
    finish_video(writer, None, 0.0, tmp_path / "a.mp4")
    media = probe_media(str(tmp_path / "a.mp4"))
    assert (media.width, media.height, media.has_audio) == (320, 180, False)
    assert media.fps == pytest.approx(30, abs=0.01) and media.duration == pytest.approx(2.0, abs=0.04)
    with av.open(str(tmp_path / "a.mp4")) as file:
        times = [float(frame.time) for frame in file.decode(video=0)]
    assert np.allclose(np.diff(times), 1 / 30, atol=1e-3) and len(times) == 60
    assert not writer.path.exists()


def test_large_screen_is_reduced(tmp_path):
    writer = VideoWriter(tmp_path / "b.mp4")
    writer.add(np.zeros((1800, 2880, 4), np.uint8), 0.0)
    writer.close(0.1)
    media = probe_media(str(writer.path))
    assert media.height == 1080 and media.width == 1728


@pytest.mark.parametrize("delay, expected", [(0.25, 0.75), (-0.25, 0.25)])
def test_sound_is_aligned_with_the_pictures(tmp_path, delay, expected):
    sound = tmp_path / "c.wav"
    samples = np.zeros(48000, np.int16)
    samples[24000:26400] = (np.sin(np.arange(2400) * 2 * math.pi * 1000 / 48000) * 20000).astype(np.int16)
    with wave.open(str(sound), "wb") as file:
        file.setparams((1, 2, 48000, 0, "NONE", ""))
        file.writeframes(samples.tobytes())
    writer = _write(tmp_path / "c.partie.mp4", [0.0, 1.0], 2.0)
    finish_video(writer, sound, delay, tmp_path / "c.mp4")
    decoded = open_samples(decode_to_cache(str(tmp_path / "c.mp4")))[:, 0]
    assert np.argmax(np.abs(decoded) > 0.2) / 48000 == pytest.approx(expected, abs=0.01)
    assert len(decoded) / 48000 == pytest.approx(2.0, abs=0.05)  # as long as the video
    assert not sound.exists()


def test_best_format_is_the_largest_smooth_one():
    def entry(width, height, rate):
        return SimpleNamespace(resolution=lambda: QSize(width, height), maxFrameRate=lambda: rate)

    hd, vga, slow, huge = entry(1280, 720, 30), entry(640, 480, 60), entry(1920, 1080, 5), entry(3840, 2160, 30)
    assert best_format([vga, slow, hd, huge]) is hd
    assert best_format([slow]) is slow and best_format([]) is None


def test_webcam_is_recorded_and_placed(qtbot, studio, camera):  # noqa: F811
    controller, player = studio.controller, studio.player
    player.seek(0.5)
    studio.header.record_video_button.click()
    assert not studio.header.record_audio_button.isEnabled()
    panel = studio.editor.side_panel.tool
    qtbot.waitUntil(lambda: panel.view._image is not None)  # seen before recording
    assert camera == ["Webcam : Test"]
    _record(qtbot, studio, 1.0)
    assert player.playing and player._silent
    _stop(qtbot, panel)
    assert not panel._capture.is_open  # the light of the webcam is off
    panel.confirm_button.click()

    media = controller.project.media[-1]
    assert media.kind == "video" and media.has_audio and 0.6 < media.duration < 2.0
    assert Path(media.path).parent == recordings_dir()
    assert [path.name for path in recordings_dir().iterdir()] == [Path(media.path).name]  # no temporary file
    clips = [controller.project.find_clip(clip_id) for clip_id in controller.selected_clips]
    assert sorted(track.kind for track, _ in clips) == ["audio", "video"]
    assert all(clip.start == pytest.approx(0.5, abs=0.15) for _, clip in clips)
    with av.open(media.path) as file:
        pixel = next(file.decode(video=0)).to_ndarray(format="rgb24")[90, 160]
    assert pixel[0] > 220 and pixel[1] < 30 and pixel[2] < 30  # red and blue are not exchanged


def _is_open(path) -> bool:
    """True if this process has the file open."""
    return any(os.path.realpath(link) == os.path.realpath(path) for link in Path("/proc/self/fd").iterdir())


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
def test_refused_video_is_closed(qtbot, studio, camera, monkeypatch):  # noqa: F811
    thrown = []
    studio.editor.record_video()
    panel = _record(qtbot, studio, 0.5)
    _stop(qtbot, panel)
    path = panel._path
    qtbot.waitUntil(lambda: _is_open(path))  # shown in the render area

    # Windows refuses to delete an open file: it must be closed before being thrown away
    monkeypatch.setattr(record_panel, "_throw_away", lambda path: thrown.append(_is_open(path)))
    panel.reject()
    assert thrown == [False]


def test_screen_is_recorded_while_edison_is_minimized(qtbot, studio, camera):  # noqa: F811
    studio.show()
    studio.editor.record_video()
    panel = studio.editor.side_panel.tool
    panel.sources.setCurrentIndex(1)
    panel.microphones.setCurrentIndex(panel.microphones.findData(record_panel.NO_SOUND))
    assert not panel._capture.is_open and panel.play_along.isHidden()  # nothing is filmed yet
    _record(qtbot, studio, 0.4)
    assert studio.isMinimized() and panel._remote.isVisible() and not studio.player.playing
    qtbot.mouseClick(panel._remote.button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: panel._state == record_panel.RECORDED, timeout=5000)
    assert not studio.isMinimized() and not panel._remote.isVisible()
    media = panel._result[0]
    assert Path(media.path).name.startswith("Écran") and not media.has_audio
    panel.reject()


def test_closing_the_project_finishes_the_video(qtbot, studio, camera, microphone):  # noqa: F811
    studio.editor.record_video()
    panel = _record(qtbot, studio, 0.5)
    path = panel._path
    studio.controller.close_project()
    assert probe_media(str(path)).has_audio and not microphone  # complete, and not thrown away
    assert len(list(recordings_dir().iterdir())) == 1 and not panel._capture.is_open


def test_video_problems_are_explained(qtbot, studio, camera, monkeypatch):  # noqa: F811
    monkeypatch.setattr(FakeSoundDevice, "devices", [])
    studio.editor.record_video()
    panel = studio.editor.side_panel.tool
    assert panel.microphones.currentText() == "Sans son" and panel.record_button.isEnabled()

    panel._capture.failed.emit("Webcam occupée")
    qtbot.waitUntil(lambda: not panel.record_button.isEnabled())
    assert panel.status.text() == "Webcam occupée" and not panel._capture.is_open
    panel.sources.setCurrentIndex(1)
    panel.sources.setCurrentIndex(0)  # tries again
    assert panel.record_button.isEnabled() and panel._capture.is_open

    monkeypatch.setattr(FakeDevice, "silent", True)  # refused without any error
    monkeypatch.setattr(camera_panel, "FIRST_PICTURE_DELAY", 0.2)
    panel._countdown.setInterval(10)
    panel.record_button.click()
    qtbot.waitUntil(lambda: "Aucune image" in panel.status.text(), timeout=5000)
    assert panel._state == record_panel.READY
    panel.reject()
    assert studio.editor.side_panel.tool is None


def _screen(x, y, width, height, ratio=1.0):
    return SimpleNamespace(geometry=lambda: QRect(x, y, width, height), size=lambda: QSize(width, height),
                           devicePixelRatio=lambda: ratio)


def test_only_the_selected_x11_screen_is_filmed(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":1")
    name, options = capture.x11_input(_screen(0, 768, 1920, 1080))  # a second screen is above this one
    assert name == ":1+0,768" and options["video_size"] == "1920x1080"
    name, options = capture.x11_input(_screen(286, 0, 1360, 768))
    assert name == ":1+286,0" and options["video_size"] == "1360x768"
    assert capture.x11_input(_screen(1920, 0, 1280, 720, 1.5))[1]["video_size"] == "1920x1080"


def test_ffmpeg_pictures_are_received_until_the_end(qtbot, monkeypatch):
    """The thread is run with a test pattern of FFmpeg instead of the screen."""
    monkeypatch.setattr(capture, "x11_input", lambda _screen: ("color=red:size=320x180:rate=30,realtime", {}))
    received = []
    source = capture._X11Screen(None, received.append, container_format="lavfi")
    source.start()
    qtbot.waitUntil(lambda: len(received) > 5, timeout=5000)
    source.stop()
    count = len(received)
    qtbot.wait(100)
    assert len(received) == count and not source._thread.is_alive()
    image = received[0].toImage()
    color = image.pixelColor(100, 100)
    assert (image.width(), image.height()) == (320, 180) and color.red() > 240 and color.blue() < 15

    monkeypatch.setattr(capture, "x11_input", lambda _screen: ("unknown_filter", {}))
    source = capture._X11Screen(None, received.append, container_format="lavfi")
    with qtbot.waitSignal(source.errorOccurred, timeout=5000):
        source.start()
