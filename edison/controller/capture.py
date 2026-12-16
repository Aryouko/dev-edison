"""Webcam and screen: pictures received from Qt Multimedia, encoded by a thread.

The encoder of Qt is not used: it only relies on the graphics card, and fails on the
computers whose card cannot encode. PyAV encodes everywhere.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np
from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QGuiApplication, QImage, QScreen
from PySide6.QtMultimedia import QCamera, QCameraDevice, QMediaCaptureSession, QMediaDevices, QScreenCapture, QVideoSink

from edison.media.video_writer import FRAME_RATE, VideoWriter, finish_video

logger = logging.getLogger(__name__)

MAX_WAITING = 4  # pictures waiting to be encoded; on a slow computer, the next ones are skipped


@dataclass
class Source:
    """Something which can be filmed."""

    label: str
    device: QCameraDevice | QScreen

    @property
    def is_screen(self) -> bool:
        """True for a screen, False for a webcam."""
        return isinstance(self.device, QScreen)


def video_sources() -> list[Source]:
    """Return the webcams, then the screens."""
    sources = [Source(f"Webcam : {device.description()}", device) for device in QMediaDevices.videoInputs()]
    screens = QGuiApplication.screens()
    for number, screen in enumerate(screens, 1):
        size = screen.size() * screen.devicePixelRatio()
        label = f"Écran {number} : {screen.name()}, {size.width()} x {size.height()}"
        sources.append(Source(label if len(screens) > 1 else "Écran", screen))
    return sources


def best_format(formats: list):
    """Return the largest camera format up to 1080p which is still smooth, or None."""
    def score(entry):
        size = entry.resolution()
        fits = size.width() <= 1920 and size.height() <= 1080
        area = size.width() * size.height()
        return entry.maxFrameRate() >= 24, fits, area if fits else -area, entry.maxFrameRate()

    return max(formats, key=score, default=None)


def x11_input(screen: QScreen) -> tuple[str, dict]:
    """Return the FFmpeg input (and its options) which films one screen of a Linux X11 desktop."""
    ratio = screen.devicePixelRatio()
    corner = screen.geometry().topLeft()  # in real pixels, unlike the size
    size = screen.size()
    return f"{os.environ.get('DISPLAY', ':0')}+{corner.x()},{corner.y()}", {
        "video_size": f"{round(size.width() * ratio)}x{round(size.height() * ratio)}",
        "framerate": str(FRAME_RATE), "draw_mouse": "1"}


class _GrabbedPicture:
    """Picture of :class:`_X11Screen`, read like a ``QVideoFrame``."""

    def __init__(self, frame):
        self._frame = frame

    def toImage(self) -> QImage:
        pixels = self._frame.to_ndarray(format="bgra")
        height, width = pixels.shape[:2]
        return QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_RGB32).copy()


class _X11Screen(QObject):
    """Films one screen with FFmpeg. With several screens, Qt films the whole desktop or fails."""

    errorOccurred = Signal(str)

    def __init__(self, screen: QScreen, on_frame, parent=None, container_format: str = "x11grab"):
        super().__init__(parent)
        self._input = x11_input(screen)
        self._format = container_format
        self._on_frame = on_frame
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._thread.join(timeout=2)

    def _run(self) -> None:
        name, options = self._input
        try:
            with av.open(name, format=self._format, options=options) as container:
                for frame in container.decode(video=0):
                    if self._stopped.is_set():
                        return
                    self._on_frame(_GrabbedPicture(frame))
        except (av.error.FFmpegError, OSError) as error:
            if not self._stopped.is_set():
                self.errorOccurred.emit(str(error))


class _Encoder(QThread):
    """Converts the pictures, shows them and writes them while recording."""

    picture_ready = Signal(QImage)
    written = Signal(str, float, str)  # file, perf_counter() of its first picture, problem

    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._writer: VideoWriter | None = None
        self._error = ""
        self.started_at: float | None = None

    def add_frame(self, frame) -> None:
        """Called for each picture, from the thread of the camera."""
        if self._queue.qsize() < MAX_WAITING:
            self._queue.put(("frame", frame, time.perf_counter()))

    def begin(self, path: Path) -> None:
        """Start writing."""
        self.started_at = None
        self._queue.put(("begin", path))

    def end(self, path: Path, sound: Path | None, sound_started_at: float | None) -> None:
        """Finish ``path``, then emit :attr:`written`."""
        self._queue.put(("end", path, sound, sound_started_at, time.perf_counter()))

    def finish(self) -> None:
        """Handle what is waiting, then stop the thread."""
        self._queue.put(("quit",))
        self.wait()

    def run(self) -> None:
        while True:
            action, *values = self._queue.get()
            if action == "quit":
                return
            try:
                getattr(self, f"_{action}")(*values)
            except Exception as error:  # full disk, unreadable picture...
                logger.exception("Video recording: %s failed", action)
                self._error = self._error or f"La vidéo n'a pas pu être enregistrée ({error})."
                if action == "end":
                    self.written.emit("", 0.0, self._error)

    def _frame(self, frame, captured_at: float) -> None:
        image = frame.toImage()
        if image.isNull():
            return
        if image.format() not in (QImage.Format.Format_RGB32, QImage.Format.Format_ARGB32,
                                  QImage.Format.Format_ARGB32_Premultiplied):
            image = image.convertToFormat(QImage.Format.Format_RGB32)
        if self._writer is not None and not self._error:
            rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
            self._writer.add(rows[:, :4 * image.width()].reshape(image.height(), image.width(), 4), captured_at)
            self.started_at = self._writer.started_at
        self.picture_ready.emit(image.scaledToWidth(min(480, image.width())))

    def _begin(self, path: Path) -> None:
        self._error = ""
        self._writer = VideoWriter(path.with_suffix(".partie.mp4"))

    def _end(self, path: Path, sound, sound_started_at, ended_at: float) -> None:
        writer, self._writer = self._writer, None
        writer.close(ended_at)
        if not writer.frames:
            if sound is not None:
                sound.unlink(missing_ok=True)
            self.written.emit("", 0.0, self._error or "Aucune image n'a été reçue. Vérifiez que la caméra ou la "
                                                      "capture de l'écran est autorisée.")
            return
        delay = sound_started_at - writer.started_at if sound_started_at is not None else 0.0
        finish_video(writer, sound, delay, path)
        self.written.emit(str(path), writer.started_at, "")


class VideoCapture(QObject):
    """Source being filmed. Pictures are shown as soon as it is open, written from begin() to end()."""

    picture_ready = Signal(QImage)
    written = Signal(str, float, str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._session = QMediaCaptureSession(self)
        self._sink = QVideoSink(self)
        self._session.setVideoSink(self._sink)
        self._device = None  # QCamera or QScreenCapture
        self._encoder = _Encoder(self)
        self._encoder.picture_ready.connect(self.picture_ready)
        self._encoder.written.connect(self.written)
        # Direct: the time of each picture does not depend on what the interface is doing
        self._sink.videoFrameChanged.connect(self._encoder.add_frame, Qt.ConnectionType.DirectConnection)
        self._encoder.start(QThread.Priority.HighPriority)

    @property
    def is_open(self) -> bool:
        """True while a source is being filmed."""
        return self._device is not None

    @property
    def elapsed(self) -> float:
        """Duration since the first recorded picture."""
        started = self._encoder.started_at
        return time.perf_counter() - started if started is not None else 0.0

    def open(self, source: Source) -> None:
        """Start filming; :attr:`failed` is emitted if it is not possible."""
        self.close_source()
        if source.is_screen and QGuiApplication.platformName() == "xcb":
            self._device = _X11Screen(source.device, self._encoder.add_frame, self)
        elif source.is_screen:
            self._device = QScreenCapture(self)
            self._device.setScreen(source.device)
            self._session.setScreenCapture(self._device)
        else:
            self._device = QCamera(source.device, self)
            camera_format = best_format(source.device.videoFormats())
            if camera_format is not None:
                self._device.setCameraFormat(camera_format)
            self._session.setCamera(self._device)
        self._device.errorOccurred.connect(self._on_error)
        self._device.start()

    def close_source(self) -> None:
        """Stop filming: the light of the webcam goes out."""
        device, self._device = self._device, None
        if device is not None:
            device.errorOccurred.disconnect(self._on_error)
            device.stop()
            self._session.setCamera(None)
            self._session.setScreenCapture(None)
            device.deleteLater()

    def begin(self, path: Path) -> None:
        """Start writing the pictures."""
        self._encoder.begin(path)

    def end(self, path: Path, sound: Path | None = None, sound_started_at: float | None = None) -> None:
        """Finish the file, with the sound recorded at the same time."""
        self._encoder.end(path, sound, sound_started_at)

    def close(self) -> None:
        """Stop everything; a file being written is finished first."""
        self.close_source()
        self._encoder.finish()

    def _on_error(self, error, text: str = "") -> None:
        logger.warning("Capture failed: %s %s", error, text)
        self.failed.emit("Cette source ne répond pas. Vérifiez qu'elle est autorisée et qu'aucune autre "
                         "application ne l'utilise.")
