"""Voice-over, with a simulated microphone (no test needs or opens a real one)."""

import math
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from edison.config import recordings_dir
from edison.media import recorder
from edison.model import editing
from edison.ui import record_panel
from test_ui import _import, window  # noqa: F401 (fixture)


class FakeStream:
    """Microphone giving a 440 Hz sound in real time."""

    latency = 0.02
    loudness = 0.5

    def __init__(self, samplerate, channels, dtype, device, callback):
        if device == 2 and samplerate != 44100:
            raise FakeSoundDevice.PortAudioError("Invalid sample rate")
        if device == 3:
            raise FakeSoundDevice.PortAudioError("Device unavailable")
        self.rate, self.callback, self.active = samplerate, callback, False

    def start(self):
        self.active = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        block, position = self.rate // 100, 0
        info = SimpleNamespace(currentTime=0.0, inputBufferAdcTime=0.0)
        while self.active:
            samples = np.sin(np.arange(position, position + block) * 2 * math.pi * 440 / self.rate)
            self.callback((samples * self.loudness * 32767).astype(np.int16)[:, None], block, info, None)
            position += block
            time.sleep(0.01)

    def close(self):
        self.active = False
        self._thread.join()


class FakeSoundDevice:
    class PortAudioError(Exception):
        pass

    InputStream = FakeStream
    devices = [{"name": "Interne", "max_input_channels": 2, "hostapi": 0, "default_samplerate": 48000.0},
               {"name": "Enceintes", "max_input_channels": 0, "hostapi": 0, "default_samplerate": 48000.0},
               {"name": "Micro USB", "max_input_channels": 1, "hostapi": 0, "default_samplerate": 44100.0},
               {"name": "Occupé", "max_input_channels": 1, "hostapi": 0, "default_samplerate": 48000.0},
               {"name": "Interne (autre système)", "max_input_channels": 2, "hostapi": 1, "default_samplerate": 48000.0}]

    @staticmethod
    def query_hostapis(index):
        return {"name": ("ALSA", "Autre")[index]}

    @classmethod
    def query_devices(cls, device=None, kind=None):
        if kind is None:
            return cls.devices
        if not cls.devices:
            raise cls.PortAudioError("No input device")
        return cls.devices[device or 0]


@pytest.fixture
def microphone(monkeypatch):
    """Replace the microphone; the list receives the recordings thrown away."""
    thrown = []
    monkeypatch.setattr(recorder, "sounddevice", FakeSoundDevice)
    monkeypatch.setattr(record_panel, "_throw_away", lambda path: (thrown.append(path), path.unlink(missing_ok=True)))
    monkeypatch.setattr(record_panel, "COUNTDOWN", 1)
    return thrown


@pytest.fixture
def studio(qtbot, window, microphone):  # noqa: F811
    """Project with a 2 s video, in the editor."""
    window.controller.create_project("Voix")
    window._show_page(window.editor)
    video = _import(qtbot, window.controller, "sample.mp4")
    window.controller.add_media_clip(video.id, 0.0)
    return window


def _record(qtbot, window, seconds):  # noqa: F811
    panel = window.editor.side_panel.tool
    panel._countdown.setInterval(10)
    panel.record_button.click()
    qtbot.waitUntil(lambda: panel._state == record_panel.RECORDING)
    qtbot.wait(int(seconds * 1000))
    return panel


def _stop(qtbot, panel):
    panel.record_button.click()
    qtbot.waitUntil(lambda: panel._state == record_panel.RECORDED, timeout=5000)


def test_devices_are_listed_once(microphone, monkeypatch):
    assert recorder.input_devices() == [(None, "Micro par défaut"), (2, "Micro USB"), (3, "Occupé")]
    monkeypatch.setattr(FakeSoundDevice, "devices", [])
    assert recorder.input_devices() == []


def test_linux_sound_server_gives_a_single_microphone(microphone, monkeypatch):
    server = {"name": "pipewire", "max_input_channels": 64, "hostapi": 0, "default_samplerate": 44100.0}
    monkeypatch.setattr(FakeSoundDevice, "devices", FakeSoundDevice.devices + [server])
    assert recorder.input_devices() == [(None, "Micro par défaut du système")]


def test_recorder_writes_every_sample(microphone, tmp_path):
    microphone_2 = recorder.AudioRecorder()
    microphone_2.open(2)  # only accepts 44100 Hz
    path = tmp_path / "voix.wav"
    microphone_2.start(path)
    time.sleep(0.3)
    take = microphone_2.stop()
    microphone_2.close()
    with wave.open(str(path)) as file:
        assert file.getframerate() == 44100 and file.getnframes() == take.frames > 8000
        samples = np.frombuffer(file.readframes(take.frames), np.int16)
    # No block is missing or repeated: the sound is still a pure sine
    phase = np.unwrap(np.angle(np.exp(1j * 2 * np.pi * 440 / 44100 * np.arange(len(samples)))))
    amplitudes = np.linalg.lstsq(np.stack([np.sin(phase), np.cos(phase)], 1), samples, rcond=None)[0]
    assert np.hypot(*amplitudes) == pytest.approx(0.5 * 32767, rel=0.01)
    with pytest.raises(recorder.RecordingError):
        microphone_2.open(3)


def test_voice_is_placed_where_the_cursor_was(qtbot, studio):
    controller, player = studio.controller, studio.player
    player.seek(0.5)
    studio.header.record_audio_button.click()
    assert not studio.header.record_audio_button.isEnabled()
    panel = _record(qtbot, studio, 0.5)
    assert player.playing and player._silent and not player.muted  # watched, but not heard by the microphone
    assert not studio.header.recording_label.isHidden()
    before = player.position
    player.toggle()  # Space key
    player.seek(0.0)
    assert player.playing and player.position >= before  # the recording is not disturbed
    _stop(qtbot, panel)
    assert not player.playing and player.position == pytest.approx(0.5, abs=0.1)
    assert studio.header.recording_label.isHidden()
    assert len(controller.project.media) == 1  # nothing is added before the confirmation
    player.toggle()
    assert player.playing and not player._silent  # the result can be heard
    panel.confirm_button.click()

    voice = controller.project.media[1]
    (clip,) = controller.selected_clips
    track, clip = controller.project.find_clip(clip)
    assert track.kind == "audio" and clip.media_id == voice.id
    assert Path(voice.path).parent == recordings_dir()
    assert clip.start - clip.in_point == pytest.approx(0.5, abs=0.1)
    assert clip.start >= 0.5 and clip.source_end == pytest.approx(voice.duration)
    assert controller.waveforms[voice.id] is not None and controller.audio_store.get(voice.id) is not None
    assert studio.header.record_audio_button.isEnabled()
    controller.undo_stack.undo()
    assert controller.project.find_clip(clip.id) is None or not controller.project.is_media_used(voice.id)


def test_cursor_can_be_moved_before_recording(qtbot, studio):
    studio.editor.record_voice()
    panel = studio.editor.side_panel.tool
    studio.player.seek(1.2)
    assert "00:01.20" in panel.status.text()
    _record(qtbot, studio, 0.2)
    _stop(qtbot, panel)
    studio.player.seek(0.3)  # while listening: the place does not change
    panel.confirm_button.click()
    (clip_id,) = studio.controller.selected_clips
    assert studio.controller.project.find_clip(clip_id)[1].start == pytest.approx(1.2, abs=0.1)


def test_recording_goes_on_after_the_end_of_the_montage(qtbot, studio):
    player = studio.player
    player.seek(1.7)
    studio.editor.record_voice()
    panel = _record(qtbot, studio, 0.8)
    assert not player.playing and panel._state == record_panel.RECORDING
    _stop(qtbot, panel)
    assert player.duration > 2.3  # the preview contains the end of the voice
    panel.reject()
    player.seek(player.duration)  # at the end: the montage must not start again from the beginning
    studio.editor.record_voice()
    panel = _record(qtbot, studio, 0.2)
    assert not player.playing and player.position == pytest.approx(2.0, abs=0.05)
    panel.reject()


def test_sound_alone_goes_to_the_library(qtbot, studio):
    controller, player = studio.controller, studio.player
    state = controller.project.timeline_state()
    studio.editor.record_voice()
    studio.editor.side_panel.tool.play_along.setChecked(False)
    panel = _record(qtbot, studio, 0.3)
    assert not player.playing
    _stop(qtbot, panel)
    timeline = studio.editor.timeline_panel.timeline
    assert len(list(timeline.project.iter_clips())) == 3
    panel.place.setChecked(False)  # can be changed after the recording
    assert len(list(timeline.project.iter_clips())) == 1
    assert player.duration == pytest.approx(panel._result[0].duration)  # heard alone
    panel.confirm_button.click()
    assert len(controller.project.media) == 2 and controller.project.timeline_state() == state
    assert player.duration == pytest.approx(2.0, abs=0.05)


def test_recording_is_shown_in_the_timeline_before_being_added(qtbot, studio):
    controller, timeline = studio.controller, studio.editor.timeline_panel.timeline
    studio.show()
    studio.player.seek(0.5)
    studio.editor.record_voice()
    panel = _record(qtbot, studio, 0.4)
    assert timeline._recording[0] == pytest.approx(0.5, abs=0.05) and timeline._recording[1] > 0.2
    _stop(qtbot, panel)
    assert timeline._recording is None
    (clip,) = [clip for _, clip in timeline.project.iter_clips() if timeline._is_new(clip)]
    assert clip.start == pytest.approx(0.5, abs=0.1) and clip.media_id in controller.waveforms
    timeline.grab()  # drawn without error
    assert controller.project.find_clip(clip.id) is None
    panel.reject()
    assert timeline.project is controller.project and clip.media_id not in controller.waveforms

    studio.editor.record_voice()
    panel = _record(qtbot, studio, 0.2)
    _stop(qtbot, panel)
    panel.confirm_button.click()
    assert timeline.project is controller.project
    assert not any(timeline._is_new(clip) for _, clip in controller.project.iter_clips())
    assert len(list(controller.project.iter_clips())) == 3


def test_escape_stops_before_cancelling(qtbot, studio, microphone):
    studio.show()
    studio.editor.record_voice()
    panel = _record(qtbot, studio, 0.2)
    path = panel._path
    panel.reject()  # Escape: stops, the voice is not lost
    qtbot.waitUntil(lambda: panel._state == record_panel.RECORDED, timeout=5000)
    assert path.exists() and not microphone
    _record(qtbot, studio, 0.2)  # "Recommencer"
    assert microphone == [path]
    _stop(qtbot, panel)
    second = panel._path
    panel.cancel_button.click()
    assert microphone == [path, second]
    assert studio.editor.side_panel.tool is None and len(studio.controller.project.media) == 1
    assert not panel._recorder.active  # the microphone is released


def test_closing_the_project_keeps_the_file(qtbot, studio, microphone):
    studio.editor.record_voice()
    panel = _record(qtbot, studio, 0.2)
    path = panel._path
    studio.controller.close_project()
    assert studio.editor.side_panel.tool is None and not panel._recorder.active
    assert path.exists() and not microphone and studio.header.recording_label.isHidden()
    with wave.open(str(path)) as file:
        assert file.getnframes() > 0
    studio.controller.create_project("Suivant")
    assert not studio.player._held


def test_problems_are_explained(qtbot, studio, monkeypatch):
    studio.editor.record_voice()
    panel = studio.editor.side_panel.tool
    panel.microphones.setCurrentIndex(2)  # used by another application
    assert "ne répond pas" in panel.status.text() and not panel.record_button.isEnabled()
    panel.microphones.setCurrentIndex(0)
    assert panel.record_button.isEnabled()
    _record(qtbot, studio, 0.2)
    panel._recorder._stream.active = False  # unplugged: what was said is kept
    qtbot.waitUntil(lambda: panel._state == record_panel.RECORDED, timeout=5000)
    panel.reject()

    monkeypatch.setattr(FakeStream, "loudness", 0.0)
    studio.editor.record_voice()
    panel = _record(qtbot, studio, 0.2)
    _stop(qtbot, panel)
    assert "presque rien" in panel.status.text()
    panel.reject()

    monkeypatch.setattr(FakeSoundDevice, "devices", [])
    studio.editor.record_voice()
    panel = studio.editor.side_panel.tool
    assert "Aucun micro" in panel.status.text() and not panel.record_button.isEnabled()


def test_skipped_beginning_is_only_trimmed(project, audio_media):
    (clip,) = editing.add_recording(project, audio_media, 2.0, 0.25)
    assert (clip.start, clip.in_point, clip.duration) == (2.0, 0.25, pytest.approx(audio_media.duration - 0.25))
