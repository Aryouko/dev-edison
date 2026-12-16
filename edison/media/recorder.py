"""Recording of the microphone to a WAV file (no Qt dependency)."""

from __future__ import annotations

import logging
import queue
import threading
import time
import wave
from pathlib import Path

import numpy as np

from edison.config import SAMPLE_RATE

try:
    import sounddevice
except OSError:  # PortAudio missing
    sounddevice = None

logger = logging.getLogger(__name__)

SOUND_SERVERS = {"pipewire", "pulse"}  # devices through which Linux shares the microphone between applications


SILENCE = 0.01  # loudness, from 0 to 1


class RecordingError(Exception):
    """The microphone cannot be used, with a message for the user."""


def input_devices() -> list[tuple[int | None, str]]:
    """Return ``[(device, name)]``, the default microphone first; empty without any microphone."""
    if sounddevice is None:
        return []
    try:
        default = sounddevice.query_devices(kind="input")
        devices = sounddevice.query_devices()
        system = sounddevice.query_hostapis(default["hostapi"])["name"]
    except (sounddevice.PortAudioError, ValueError):
        return []
    if system == "ALSA" and any(device["name"] in SOUND_SERVERS for device in devices):
        # The other names are the same microphone again: through the server, or directly, which fails
        # because the server already uses it. The microphone is chosen in the settings of the system.
        return [(None, "Micro par défaut du système")]
    # Windows lists each device once per audio system: only keep the default one
    return [(None, "Micro par défaut")] + [
        (index, device["name"]) for index, device in enumerate(devices)
        if device["max_input_channels"] > 0 and device["hostapi"] == default["hostapi"]
        and device["name"] != default["name"]
    ]


class _Take:
    """One recording: a thread writes the blocks, so a slow disk never blocks the microphone."""

    def __init__(self, path: Path, rate: int):
        self.path = path
        self.started_at: float | None = None  # perf_counter() when the first sample was captured
        self.frames = 0
        self.peak = 0.0
        self.error: str | None = None
        self.blocks: queue.SimpleQueue = queue.SimpleQueue()
        self._rate = rate
        self._thread = threading.Thread(target=self._write, daemon=True)
        self._thread.start()

    def _write(self) -> None:
        try:
            with wave.open(str(self.path), "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(self._rate)
                while (block := self.blocks.get()) is not None:
                    file.writeframes(block.astype("<i2").tobytes())
        except OSError as error:
            logger.exception("Cannot write %s", self.path)
            self.error = f"Le fichier n'a pas pu être écrit ({error.strerror})."

    @property
    def is_quiet(self) -> bool:
        """True if almost nothing was captured: the microphone is probably muted."""
        return self.peak < SILENCE

    def close(self) -> None:
        self.blocks.put(None)
        self._thread.join()


class AudioRecorder:
    """Microphone: level, and recording between :meth:`start` and :meth:`stop`.

    The stream is open before the recording, so that nothing is missed at its beginning.
    """

    def __init__(self):
        self._stream = None
        self._rate = SAMPLE_RATE
        self._take: _Take | None = None
        self._level = 0.0

    def open(self, device: int | None = None) -> None:
        """Start listening to a microphone (None: the default one).

        Raises
        ------
        RecordingError
            If it cannot be opened.
        """
        self.close()
        if sounddevice is None:
            raise RecordingError("PortAudio n'est pas installé : le son ne peut pas être enregistré.")
        try:
            try:
                self._stream = self._create_stream(device, SAMPLE_RATE)
            except sounddevice.PortAudioError:  # some devices only accept their own rate
                rate = int(sounddevice.query_devices(device, "input")["default_samplerate"])
                self._stream = self._create_stream(device, rate)
            self._stream.start()
        except (sounddevice.PortAudioError, ValueError) as error:
            logger.warning("Cannot open the microphone: %s", error)
            self.close()
            raise RecordingError("Ce micro ne répond pas. Vérifiez qu'il est branché et autorisé.") from error

    def _create_stream(self, device, rate: int):
        self._rate = rate
        return sounddevice.InputStream(samplerate=rate, channels=1, dtype="int16", device=device,
                                       callback=self._on_block)

    def close(self) -> None:
        """Stop listening (and recording)."""
        self.stop()
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.close()
            except sounddevice.PortAudioError:
                logger.warning("Cannot close the microphone", exc_info=True)
        self._level = 0.0

    @property
    def active(self) -> bool:
        """False if the microphone is closed or was unplugged."""
        return self._stream is not None and self._stream.active

    @property
    def recording(self) -> bool:
        """True between :meth:`start` and :meth:`stop`."""
        return self._take is not None

    @property
    def level(self) -> float:
        """Current loudness, from 0 to 1."""
        return self._level

    @property
    def elapsed(self) -> float:
        """Recorded duration, in seconds."""
        return self._take.frames / self._rate if self._take else 0.0

    @property
    def error(self) -> str | None:
        """Problem met while writing the file."""
        return self._take.error if self._take else None

    def start(self, path: Path) -> None:
        """Start writing to ``path``."""
        self._take = _Take(path, self._rate)

    def stop(self) -> _Take | None:
        """Finish the file. Returns the recording, or None if there was none."""
        take, self._take = self._take, None
        if take is not None:
            take.close()
        return take

    def _on_block(self, data, frames, info, _status) -> None:
        """Called by the audio thread."""
        peak = float(np.abs(data.astype(np.int32)).max()) / 32768 if frames else 0.0
        self._level = max(peak, self._level * 0.8)  # falls slowly, easier to read
        take = self._take
        if take is None:
            return
        if take.started_at is None:
            age = info.currentTime - info.inputBufferAdcTime
            if not 0 < age < 1:  # not given by every audio system
                age = max(self._stream.latency if self._stream else 0.0, frames / self._rate)
            take.started_at = time.perf_counter() - age
        take.peak = max(take.peak, peak)
        take.frames += frames
        take.blocks.put(data.copy())
