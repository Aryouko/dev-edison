"""Real-time playback of the timeline (picture and sound).

* Pictures are rendered by a worker thread with :func:`render_frame`; only the
  latest requested time is rendered, so the interface never waits.
* Sound is mixed by :func:`mix_audio` inside the ``sounddevice`` callback.
* Both threads read a copy of the project, refreshed after every change,
  so the interface can edit the project while they read it.
* The effects panel can show a temporary version of the project
  (:meth:`Player.set_preview`) without changing the real one.
"""

from __future__ import annotations

import copy
import logging
import threading
import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QImage

from edison.config import CHANNELS, SAMPLE_RATE
from edison.model.project import AUDIO
from edison.render.audio_effects import is_processed
from edison.render.renderer import MediaSources, mix_audio, preview_size, render_frame

try:
    import sounddevice
except OSError:  # PortAudio missing: playback stays silent
    sounddevice = None

logger = logging.getLogger(__name__)

SKIP_SECONDS = 5.0
RELEASE_TIMEOUT = 2.0  # seconds


class _RenderWorker(QThread):
    """Thread rendering preview pictures."""

    frame_ready = Signal(float, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._condition = threading.Condition()
        self._project = None
        self._requested: float | None = None
        self._running = True
        self._releasing = False

    def set_project(self, project) -> None:
        """Use a new copy of the project for the next pictures."""
        with self._condition:
            self._project = project

    def request(self, position: float) -> None:
        """Ask for the picture at ``position`` (replaces a request not rendered yet)."""
        with self._condition:
            self._requested = position
            self._condition.notify()

    def release_files(self) -> None:
        """Close the files being read, and wait until it is done (they open again when needed)."""
        with self._condition:
            self._releasing = True
            self._condition.notify_all()
            self._condition.wait_for(lambda: not self._releasing or not self.isRunning(), timeout=RELEASE_TIMEOUT)

    def stop(self) -> None:
        """Stop the thread and wait for it."""
        with self._condition:
            self._running = False
            self._condition.notify()
        self.wait()

    def run(self) -> None:
        sources = MediaSources()
        try:
            while True:
                with self._condition:
                    while self._running and self._requested is None and not self._releasing:
                        self._condition.wait()
                    if self._releasing:
                        sources.close()
                        self._releasing = False
                        self._condition.notify_all()
                        continue
                    if not self._running:
                        return
                    position, project = self._requested, self._project
                    self._requested = None
                if project is None:
                    continue
                width, height = preview_size(project)
                try:
                    frame = render_frame(project, position, width, height, sources)
                except Exception:
                    logger.exception("Preview rendering failed at %.2f s", position)
                    continue
                image = QImage(frame.data, width, height, 3 * width, QImage.Format.Format_RGB888).copy()
                self.frame_ready.emit(position, image)
        finally:
            sources.close()


class Player(QObject):
    """Playback state: position, play/pause, volume.

    Parameters
    ----------
    controller : ProjectController
        Controller of the open project.
    """

    position_changed = Signal(float)
    playing_changed = Signal(bool)
    frame_ready = Signal(QImage)
    volume_changed = Signal()
    duration_changed = Signal()  # the played project changed (clips added, project opened...)

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self._controller = controller
        self._snapshot = None  # copy of the project
        self._preview = None  # temporary project shown by the effects panel
        self._current = None  # what is played: the preview if any, else the copy
        self._position = 0.0
        self._range: tuple[float, float] | None = None  # part played while the settings of a tool are open
        self._playing = False
        self._held = False  # a recording is in progress: the playback must not be disturbed
        self._silent = False
        self.started_at: float | None = None  # perf_counter() of the last start
        self._volume = 1.0
        self._muted = False
        self._clock_start = 0.0
        self._position_start = 0.0
        self._audio_sample = 0
        self._stream = None
        self._preparing = threading.Lock()
        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._tick)
        self._worker = _RenderWorker(self)
        self._worker.frame_ready.connect(self._on_frame_ready)
        self._worker.start()
        controller.project_changed.connect(self._refresh_snapshot)
        controller.project_opened.connect(self._on_project_opened)
        controller.project_closed.connect(self._on_project_closed)

    # ------------------------------------------------------------ properties
    @property
    def position(self) -> float:
        """Current time, in seconds."""
        return self._position

    @property
    def preview(self):
        """Temporary project being shown instead of the real one, or None."""
        return self._preview

    @property
    def duration(self) -> float:
        """Length of the montage, in seconds."""
        return self._current.duration if self._current else 0.0

    @property
    def fps(self) -> float:
        """Frame rate of the project."""
        return self._current.fps if self._current else 30.0

    @property
    def playing(self) -> bool:
        """True during playback."""
        return self._playing

    @property
    def volume(self) -> float:
        """Playback volume, from 0 to 1."""
        return self._volume

    @property
    def muted(self) -> bool:
        """True if the sound is muted."""
        return self._muted

    # --------------------------------------------------------------- actions
    def toggle(self) -> None:
        """Play or pause."""
        if self._held:
            return
        if self._playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        """Start playback from the current position (from the start if at the end).

        With a range (see :meth:`set_range`), only this part is played.
        """
        start, end = self._played_part()
        if self._playing or end <= start:
            return
        if not start - 1e-3 <= self._position < end - 1e-3:
            self._position = start
        self._playing = True
        self._restart_clock()
        self.started_at = self._clock_start
        self._start_audio()
        self._timer.start()
        self.playing_changed.emit(True)

    def pause(self) -> None:
        """Pause playback."""
        if not self._playing:
            return
        self._playing = False
        self._timer.stop()
        self._stop_audio()
        self.playing_changed.emit(False)

    def seek(self, position: float) -> None:
        """Go to ``position`` (in seconds)."""
        if not self._held:
            self._go_to(position)

    def _go_to(self, position: float) -> None:
        self._position = min(max(position, 0.0), self.duration)
        if self._playing:
            self._restart_clock()
        self.position_changed.emit(self._position)
        self._worker.request(self._position)

    def skip(self, direction: int) -> None:
        """Go back (-1) or forward (+1) by a few seconds."""
        self.seek(self._position + direction * SKIP_SECONDS)

    def step_frame(self, direction: int) -> None:
        """Go to the previous (-1) or next (+1) frame."""
        self.seek(self._position + direction / self.fps)

    def set_volume(self, volume: float) -> None:
        """Set the playback volume (0 to 1)."""
        self._volume = min(max(volume, 0.0), 1.0)
        self._muted = self._volume == 0
        self.volume_changed.emit()

    def set_muted(self, muted: bool) -> None:
        """Mute or unmute the sound."""
        self._muted = muted
        self.volume_changed.emit()

    def set_held(self, held: bool, silent: bool = False) -> None:
        """While held, the user can neither pause nor move the cursor: only :meth:`play` and :meth:`pause`
        called by the recording act. ``silent`` mutes the montage without changing the volume button."""
        self._held = held
        self._silent = held and silent
        if held:
            self.started_at = None

    def set_range(self, start: float | None, end: float = 0.0) -> None:
        """Only play between two times (None: the whole montage). The cursor can still be moved anywhere."""
        self._range = None if start is None else (start, end)

    def _played_part(self) -> tuple[float, float]:
        if self._range is None:
            return 0.0, self.duration
        start, end = self._range
        return start, min(end, self.duration) - 0.5 / self.fps  # stops on the last picture of the part

    def set_preview(self, project) -> None:
        """Play a temporary version of the project (None goes back to the real project).

        The caller gives a copy: it is used as is, without being copied again.
        """
        self._preview = project
        self._use_current()

    def refresh(self) -> None:
        """Render the current picture again."""
        self._worker.request(self._position)

    def release_files(self) -> None:
        """Close the files of the preview: Windows refuses to delete a file which is open."""
        self._worker.release_files()

    def shutdown(self) -> None:
        """Stop playback and the render thread (when the application closes)."""
        self.pause()
        self._worker.stop()

    # -------------------------------------------------------------- internal
    def _restart_clock(self) -> None:
        self._clock_start = time.perf_counter()
        self._position_start = self._position
        self._audio_sample = int(round(self._position * SAMPLE_RATE))

    def _tick(self) -> None:
        position = self._position_start + time.perf_counter() - self._clock_start
        _, end = self._played_part()
        if position >= end:
            self._position = end
            self.pause()
        else:
            self._position = position
        self.position_changed.emit(self._position)
        self._worker.request(self._position)

    def _start_audio(self) -> None:
        if sounddevice is None:
            return
        try:
            self._stream = sounddevice.OutputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32",
                                                    callback=self._audio_callback)
            self._stream.start()
        except Exception:  # no audio device: the picture still plays
            logger.warning("Audio output unavailable", exc_info=True)
            self._stream = None

    def _stop_audio(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                logger.warning("Cannot close the audio output", exc_info=True)
            self._stream = None

    def _audio_callback(self, outdata, frames, _time_info, _status) -> None:
        """Called by the audio thread: fill ``outdata`` with the next samples."""
        project = self._current
        start = self._audio_sample
        self._audio_sample += frames
        if project is None or self._muted or self._silent:
            outdata.fill(0)
            return
        try:
            mixed = mix_audio(project, start, frames, self._controller.audio_store, self._controller.audio_effects)
            outdata[:] = mixed * self._volume
        except Exception:  # an exception would stop the audio stream
            logger.exception("Audio mixing failed")
            outdata.fill(0)

    def _refresh_snapshot(self) -> None:
        project = self._controller.project
        self._snapshot = copy.deepcopy(project) if project else None
        self._use_current()

    def _use_current(self) -> None:
        self._current = self._preview or self._snapshot
        self._worker.set_project(self._current)
        if self._current is not None and any(
                track.kind == AUDIO and is_processed(clip) for track, clip in self._current.iter_clips()):
            threading.Thread(target=self._prepare_sounds, args=(self._current,), daemon=True).start()
        if self._position > self.duration:
            self._go_to(self.duration)
        else:
            self._worker.request(self._position)
        self.duration_changed.emit()

    def _prepare_sounds(self, project) -> None:
        """Compute the audio effects in the background; until then the clips play without them."""
        with self._preparing:
            if project is self._current:  # otherwise a setting has changed again in the meantime
                self._controller.audio_effects.prepare(project)

    def _on_project_opened(self) -> None:
        self.pause()
        self._refresh_snapshot()
        self.seek(0.0)

    def _on_project_closed(self) -> None:
        self.pause()
        self._snapshot = self._preview = self._current = None
        self._range = None
        self._held = self._silent = False
        self._worker.set_project(None)
        self._position = 0.0
        self.duration_changed.emit()

    def _on_frame_ready(self, _position: float, image: QImage) -> None:
        self.frame_ready.emit(image)
