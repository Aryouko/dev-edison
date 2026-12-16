"""Writing of a video recorded live, then of its sound (no Qt dependency)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import av
import numpy as np

from edison.media.ffmpeg import NO_WINDOW, ffmpeg_exe
from edison.utils import fit_size

FRAME_RATE = 30
MAX_WIDTH, MAX_HEIGHT = 1920, 1080  # a larger screen is reduced, to be encoded in real time


class VideoWriter:
    """H.264 file with exactly :data:`FRAME_RATE` pictures per second.

    A webcam or a screen does not give its pictures regularly: the last one is repeated when
    one is missing, so the file lasts as long as the recording. The file is fragmented: it can
    still be read if the application stops before :meth:`close`.
    """

    def __init__(self, path: Path):
        self.path = path
        self.started_at: float | None = None  # perf_counter() of the first picture
        self.frames = 0
        self._container = None
        self._stream = None
        self._last = None

    def add(self, pixels: np.ndarray, captured_at: float) -> None:
        """Add a BGRA picture captured at ``captured_at`` (perf_counter)."""
        if self._container is None:
            self._open(pixels.shape[1], pixels.shape[0])
            self.started_at = captured_at
        index = int((captured_at - self.started_at) * FRAME_RATE + 0.5)
        if index < self.frames:  # more pictures than needed
            return
        self._repeat_until(index)
        picture = av.VideoFrame.from_ndarray(np.ascontiguousarray(pixels), format="bgra")
        self._last = picture.reformat(self._stream.width, self._stream.height, "yuv420p")
        self._encode()

    def close(self, ended_at: float) -> None:
        """Finish the file."""
        if self._container is None:
            return
        self._repeat_until(int((ended_at - self.started_at) * FRAME_RATE))
        self._container.mux(self._stream.encode(None))
        self._container.close()
        self._container = None

    @property
    def duration(self) -> float:
        """Length of the file, in seconds."""
        return self.frames / FRAME_RATE

    def _open(self, width: int, height: int) -> None:
        if width > MAX_WIDTH or height > MAX_HEIGHT:
            width, height = fit_size(width, height, MAX_WIDTH, MAX_HEIGHT)
        self._container = av.open(str(self.path), "w", format="mp4",
                                  options={"movflags": "frag_keyframe+empty_moov+default_base_moof"})
        self._stream = self._container.add_stream("libx264", rate=FRAME_RATE)
        self._stream.width, self._stream.height = width - width % 2, height - height % 2  # H.264 needs even sizes
        self._stream.pix_fmt = "yuv420p"
        self._stream.options = {"preset": "veryfast", "crf": "20", "g": str(FRAME_RATE)}

    def _repeat_until(self, index: int) -> None:
        while self.frames < index:
            self._encode()

    def _encode(self) -> None:
        self._last.pts = self.frames
        self._container.mux(self._stream.encode(self._last))
        self.frames += 1


def finish_video(video: VideoWriter, sound: Path | None, delay: float, target: Path) -> None:
    """Write the final file: the recorded pictures, and the sound if any.

    Parameters
    ----------
    video : VideoWriter
        Closed writer; its file is replaced by ``target``.
    sound : Path or None
        Sound recorded at the same time.
    delay : float
        Time between the first picture and the first sample (negative: the sound started first).
    target : Path
        File to create.

    Raises
    ------
    OSError
        If FFmpeg cannot write the file.
    """
    command = [ffmpeg_exe(), "-y", "-v", "error", "-i", str(video.path)]
    if sound is not None:
        # The silence is really written: a delay stored in the file would be ignored by some readers
        shift = (f"adelay={round(delay * 1000)}:all=1" if delay >= 0
                 else f"atrim=start={-delay:.4f},asetpts=PTS-STARTPTS")
        command += ["-i", str(sound), "-map", "0:v", "-map", "1:a", "-af", f"{shift},apad",
                    "-c:a", "aac", "-b:a", "192k", "-t", f"{video.duration:.4f}"]
    command += ["-c:v", "copy", "-movflags", "+faststart", str(target)]
    result = subprocess.run(command, capture_output=True, creationflags=NO_WINDOW)
    if result.returncode != 0:
        lines = result.stderr.decode(errors="replace").strip().splitlines()
        raise OSError(lines[-1] if lines else "FFmpeg")
    video.path.unlink(missing_ok=True)
    if sound is not None:
        sound.unlink(missing_ok=True)
