"""Recording panels: what is common to every source, and the voice-over."""

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QFile, Qt, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QLabel, QProgressBar, QPushButton

from edison.config import recordings_dir
from edison.media.recorder import AudioRecorder, RecordingError, input_devices
from edison.model import editing
from edison.ui import icons, theme
from edison.ui.tool_panel import ToolPanel
from edison.ui.widgets import ComboBox
from edison.utils import format_time

logger = logging.getLogger(__name__)

COUNTDOWN = 3
NO_SOUND = "none"  # choice of the list of microphones

READY, COUNTING, RECORDING, READING, RECORDED = range(5)


def _throw_away(path: Path) -> None:
    """Move a refused recording to the recycle bin, where it can still be found."""
    if path.exists() and not QFile.moveToTrash(str(path)):
        logger.warning("%s cannot be moved to the recycle bin: kept", path)


class RecordPanel(ToolPanel):
    """Countdown, recording, then listening before adding the result to the project.

    A subclass places the widgets in ``self.content``, then calls :meth:`prepare`. It implements :meth:`start_capture` and
    :meth:`stop_capture`; the latter ends by calling :meth:`on_captured`.

    Parameters
    ----------
    controller : ProjectController
        Receives the recording.
    player : Player
        Plays the montage during the recording, and the result.
    """

    SOUND_OPTIONAL = False  # True if it is possible to record without a microphone

    recording_changed = Signal(bool)
    progressed = Signal(object)  # (start, duration) on the timeline, or None when nothing is being recorded

    def __init__(self, controller, player, title: str, parent=None):
        super().__init__(player, controller.project, None, title, "Ajouter", parent)
        self._controller = controller
        self._start = player.position  # place of the recording on the timeline
        self._state = READY
        self._path: Path | None = None
        self._result = None  # (media, preview, waveform) once the file has been read
        self._skipped = 0.0  # what was recorded before the beginning of the montage
        self._remaining = 0

        self.time_label = QLabel()
        self.time_label.setObjectName("RecordTime")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.record_button = QPushButton()
        self.record_button.setMinimumHeight(40)
        self.record_button.clicked.connect(self.toggle_recording)
        self.play_along = QCheckBox("Lire le montage pendant l'enregistrement")
        self.play_along.setChecked(True)
        self.place = QCheckBox("Placer l'enregistrement dans la trame")
        self.place.setToolTip("Sinon, il est seulement ajouté à vos médias.")
        self.place.setChecked(True)
        self.place.toggled.connect(self._on_place_changed)
        self.status = QLabel()
        self.status.setObjectName("Muted")
        self.status.setWordWrap(True)
        self._recorder = AudioRecorder()
        self._quiet = False  # the microphone has not captured anything
        self.microphones = ComboBox()
        for device, name in input_devices():
            self.microphones.addItem(name, device)
        if self.SOUND_OPTIONAL:
            self.microphones.addItem("Sans son", NO_SOUND)
        self.microphones.currentIndexChanged.connect(self._open_microphone)
        self.meter = QProgressBar()
        self.meter.setObjectName("Meter")
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        self.headphones = QCheckBox("J'ai un casque : garder le son du montage")
        self.headphones.setToolTip("Sans casque, le micro enregistrerait aussi le son du montage.")
        self.play_along.toggled.connect(lambda: self.update_inputs())
        self._poll = QTimer(self, interval=50)
        self._poll.timeout.connect(self._on_poll)
        self._countdown = QTimer(self, interval=1000)
        self._countdown.timeout.connect(self._count)
        player.position_changed.connect(self._on_position_changed)

    def prepare(self) -> None:
        """Open the microphone and wait for the user."""
        self._set_state(READY)
        self.status.setText(self.ready_text())
        self._open_microphone()
        self._poll.start()

    # --------------------------------------------------- written by subclasses
    def start_capture(self, path: Path) -> None:
        """Start recording to ``path``. Raises :class:`RecordingError` if it is not possible."""
        raise NotImplementedError

    def stop_capture(self) -> None:
        """Finish the file, then call :meth:`on_captured`."""
        raise NotImplementedError

    def new_path(self) -> Path:
        """Return the file of the next recording."""
        raise NotImplementedError

    def ready_text(self) -> str:
        """Explain what will be done."""
        raise NotImplementedError

    def update_inputs(self) -> None:
        """Enable the settings according to the state."""
        self.microphones.setEnabled(self._state == READY)
        self.headphones.setEnabled(self._state == READY and self.play_along.isChecked())

    def on_tick(self) -> None:
        """Called every few milliseconds, to show the progress."""

    def can_record(self) -> bool:
        """False if what is filmed is not available."""
        return True

    def plays_montage(self) -> bool:
        """True if the montage must be played during the recording."""
        return self.play_along.isChecked()

    # ------------------------------------------------------------- microphone
    def _open_microphone(self) -> None:
        self._recorder.close()
        if self.microphones.currentData() == NO_SOUND:
            return
        if self.microphones.count() == 0:
            self._no_microphone("Aucun micro n'a été trouvé. Branchez-en un, puis rouvrez ce panneau.")
            return
        try:
            self._recorder.open(self.microphones.currentData())
        except RecordingError as error:
            self._no_microphone(str(error))
            return
        self.record_button.setEnabled(self.can_record())
        if self.can_record():
            self.status.setText(self.ready_text())

    def _no_microphone(self, message: str) -> None:
        if self.SOUND_OPTIONAL:
            self.microphones.setCurrentIndex(self.microphones.findData(NO_SOUND))
        else:
            self.record_button.setEnabled(False)
        self.status.setText(message)

    def _on_poll(self) -> None:
        self.meter.setValue(round(min(1.0, self._recorder.level) ** 0.5 * 100))  # closer to what is heard
        self.on_tick()

    # ------------------------------------------------------------------ state
    @property
    def busy(self) -> bool:
        """True from the countdown to the end of the recording."""
        return self._state in (COUNTING, RECORDING)

    def _set_state(self, state: int) -> None:
        was_recording, self._state = self._state == RECORDING, state
        texts = {READY: "Enregistrer", COUNTING: "Annuler le décompte", RECORDING: "Arrêter",
                 READING: "Enregistrer", RECORDED: "Recommencer"}
        self.record_button.setText(texts[state])
        self.record_button.setIcon(icons.icon("stop" if self.busy else "record", theme.TEXT, 16))
        self.record_button.setObjectName("" if state == RECORDED else "DangerPrimary")
        self.record_button.style().unpolish(self.record_button)  # the style depends on the name
        self.record_button.style().polish(self.record_button)
        self.record_button.setEnabled(state != READING)
        self.confirm_button.setEnabled(state == RECORDED)
        self._play_button.setVisible(state == RECORDED)
        self.play_along.setEnabled(state == READY)
        if state == READY:
            self.time_label.setText(format_time(0))
        self.update_inputs()
        if was_recording != (state == RECORDING):
            self.recording_changed.emit(state == RECORDING)
            self.progressed.emit(None)

    def show_elapsed(self, elapsed: float) -> None:
        """Show the duration already recorded."""
        self.time_label.setText(format_time(elapsed))
        if self.place.isChecked():
            self.progressed.emit((self._start, elapsed))

    def _on_place_changed(self) -> None:
        if self._state == RECORDED:
            self._show_result()
        elif self._state == READY and self.record_button.isEnabled():
            self.status.setText(self.ready_text())

    def fail(self, message: str) -> None:
        """Go back to the beginning and explain why."""
        self._countdown.stop()
        self._player.set_held(False)
        self._player.pause()
        self._set_state(READY)
        self.status.setText(message)

    def _on_position_changed(self, position: float) -> None:
        """Until the recording starts, its place follows the cursor."""
        if self._state == READY and not self._closed:
            self._start = position
            if self.record_button.isEnabled():  # otherwise a problem is being explained
                self.status.setText(self.ready_text())

    # -------------------------------------------------------------- recording
    def toggle_recording(self) -> None:
        """Main button: start the countdown, stop, or start again."""
        if self._state == RECORDING:
            self.stop_recording()
        elif self._state == COUNTING:
            self._countdown.stop()
            self._player.set_held(False)
            self._set_state(READY)
            self.status.setText(self.ready_text())
        elif self._state in (READY, RECORDED):
            self._player.pause()
            self._player.set_preview(None)
            self._forget_take()
            self._player.set_range(None)
            self._player.seek(self._start)
            self._player.set_held(True, silent=self.is_silent())
            self._remaining = COUNTDOWN
            self._set_state(COUNTING)
            self.status.setText("Préparez-vous…")
            self.time_label.setText(str(self._remaining))
            self._countdown.start()

    def is_silent(self) -> bool:
        """True if the montage must not be heard: the microphone would record it."""
        return not self.headphones.isChecked() and self.microphones.currentData() != NO_SOUND

    def _count(self) -> None:
        self._remaining -= 1
        if self._remaining > 0:
            self.time_label.setText(str(self._remaining))
            return
        self._countdown.stop()
        self._path = self.new_path()
        try:
            self.start_capture(self._path)
        except RecordingError as error:
            self.fail(str(error))
            return
        self._set_state(RECORDING)
        self.time_label.setText(format_time(0))
        self.status.setText("Enregistrement en cours…")
        # At the end of the montage, play() would start again from the beginning
        if self.plays_montage() and self._start < self._player.duration - 1 / self._player.fps:
            self._player.play()

    def stop_recording(self) -> None:
        """Finish the recording and read its file."""
        if self._state == RECORDING:
            self._player.set_held(False)
            self._player.pause()
            self._set_state(READING)
            self.status.setText("Lecture de l'enregistrement…")
            self.stop_capture()

    def on_captured(self, path: Path, skipped: float = 0.0) -> None:
        """The file is complete. ``skipped`` seconds were recorded before the montage started
        (negative: the recording started after it)."""
        self._skipped = skipped if self.plays_montage() else 0.0
        if not self._closed:
            self._controller.read_recording(str(path), self._on_read)

    def _on_read(self, result, error: str) -> None:
        if self._closed:
            if result is not None:
                self._controller.discard_recording(result[0])
            return
        if result is None:
            self.fail(error)
            return
        self._result = result
        self._set_state(RECORDED)
        self.time_label.setText(format_time(result[0].duration))
        self._show_result()
        if self._quiet:
            self.status.setText("Le micro n'a presque rien capté : vérifiez qu'il n'est pas coupé.")

    def _show_result(self) -> None:
        """Show the recording in the timeline, or play it alone if it only goes to the library."""
        self._player.pause()
        self.update_preview()
        start, skipped = self._placement() if self.place.isChecked() else (0.0, 0.0)
        self.status.setText(
            "Votre enregistrement est affiché dans la trame. Cliquez sur « Ajouter » pour le garder."
            if self.place.isChecked() else
            "Il s'écoute seul. Cliquez sur « Ajouter » pour le garder dans vos médias.")
        self._player.set_range(start, start + self._result[0].duration - skipped)
        self._player.seek(start)

    def _placement(self) -> tuple[float, float]:
        """Return the start on the timeline and the beginning to hide."""
        return self._start + max(0.0, -self._skipped), max(0.0, self._skipped)

    # ----------------------------------------------------------------- result
    def build_preview(self, project) -> bool:
        if self._result is None:
            return False
        media = self._result[0]
        project.media.append(media)
        if self.place.isChecked():
            editing.add_recording(project, media, *self._placement())
        else:  # alone, as it goes to the library
            for track in project.tracks:
                track.clips.clear()
            editing.add_recording(project, media, 0.0)
        return True

    def commit(self) -> None:
        place = self._placement() if self.place.isChecked() else None
        self._controller.add_recording(*self._result, place)

    def _forget_take(self, keep_file: bool = False) -> None:
        """Forget the recording, which must not be shown any more."""
        if self._result is not None:
            self._controller.discard_recording(self._result[0])
            self._result = None
        if self._path is not None:
            if not keep_file:
                self._player.release_files()
                _throw_away(self._path)
            self._path = None

    # ---------------------------------------------------------------- closing
    def reject(self) -> None:
        """Escape and "Annuler": a recording in progress is only stopped, never lost by mistake."""
        if self.busy:
            self.toggle_recording()
        else:
            super().reject()
            self._forget_take()

    def interrupt(self) -> None:
        """The project is being closed: the file of the recording is kept."""
        self._countdown.stop()
        if self._state == RECORDING:
            self._closed = True  # the result will not be read
            self.stop_capture()
            self._closed = False
            self._set_state(READING)
        super().reject()
        self._forget_take(keep_file=True)

    def _close(self) -> None:
        self._countdown.stop()
        self._poll.stop()
        self._recorder.close()
        self._player.set_held(False)
        self._player.pause()
        self._player.position_changed.disconnect(self._on_position_changed)
        super()._close()
        self._player.seek(self._start)


class VoicePanel(RecordPanel):
    """Record the microphone, while the montage is played (voice-over) or not."""

    def __init__(self, controller, player, parent=None):
        super().__init__(controller, player, "Enregistrer une voix-off", parent)
        label = QLabel("Micro")
        label.setObjectName("Muted")
        for widget in (label, self.microphones, self.meter, self.time_label, self.record_button, self.status,
                       self.place, self.play_along, self.headphones):
            self.content.addWidget(widget)
        self.content.addStretch()
        self.prepare()

    def ready_text(self) -> str:
        if self.place.isChecked():
            return f"Parlez quand vous voulez : votre voix sera placée au curseur ({format_time(self._start)})."
        return "Le son sera ajouté à vos médias, sans être placé dans la trame."

    def new_path(self) -> Path:
        return recordings_dir() / f"Voix-off {datetime.now():%Y-%m-%d %Hh%Mm%S}.wav"

    def start_capture(self, path: Path) -> None:
        if not self._recorder.active:
            raise RecordingError("Le micro ne répond plus. Vérifiez qu'il est branché, puis rouvrez ce panneau.")
        self._recorder.start(path)

    def stop_capture(self) -> None:
        take = self._recorder.stop()
        if take.error or not take.frames:
            self.fail(take.error or "Le micro n'a envoyé aucun son.")
            return
        self._quiet = take.is_quiet
        started = self._player.started_at
        self.on_captured(take.path, started - take.started_at if started is not None else 0.0)

    def on_tick(self) -> None:
        if self._state == RECORDING:
            self.show_elapsed(self._recorder.elapsed)
            if self._recorder.error or not self._recorder.active:  # disk full, microphone unplugged
                self.stop_recording()
