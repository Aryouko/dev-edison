"""Recording of the webcam or of the screen."""

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from edison.config import recordings_dir
from edison.controller.capture import VideoCapture, video_sources
from edison.media.recorder import RecordingError
from edison.ui import icons, theme
from edison.ui.painting import rounded
from edison.ui.record_panel import COUNTING, READY, RECORDING, RecordPanel
from edison.ui.widgets import ComboBox
from edison.utils import format_time

FIRST_PICTURE_DELAY = 6.0  # seconds without any picture before giving up


class _CameraView(QWidget):
    """What the webcam sees, as in a mirror (the recorded video is not reversed)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(168)
        self._image: QImage | None = None
        self._text = ""

    def show_image(self, image: QImage) -> None:
        self._image = image
        self.update()

    def show_text(self, text: str) -> None:
        self._image, self._text = None, text
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect())
        painter.setClipPath(rounded(area, 10))
        painter.fillRect(area, QColor(theme.BACKGROUND))
        if self._image is None:
            painter.setPen(QColor(theme.TEXT_MUTED))
            painter.drawText(area.adjusted(20, 10, -20, -10),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._text)
            return
        size = self._image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        painter.translate(area.center())
        painter.scale(-1, 1)
        painter.drawImage(QRectF(-size.width() / 2, -size.height() / 2, size.width(), size.height()), self._image)


class _Remote(QFrame):
    """Small window which stays visible while the screen is filmed and Edison is minimized."""

    stop_requested = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("Remote")
        self.setWindowTitle("Edison — Enregistrement")
        self.label = QLabel()
        self.label.setObjectName("DialogTitle")
        self.label.setMinimumWidth(96)
        self.button = QPushButton()
        self.button.setObjectName("DangerPrimary")
        self.button.setIcon(icons.icon("stop", theme.TEXT, 16))
        self.button.clicked.connect(self.stop_requested)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 10, 10)
        layout.addWidget(self.label)
        layout.addWidget(self.button)

    def show_on(self, screen) -> None:
        """Show the window at the bottom right of a screen."""
        self.adjustSize()
        area = screen.availableGeometry()
        self.move(area.right() - self.width() - 24, area.bottom() - self.height() - 24)
        self.show()

    def mousePressEvent(self, event) -> None:
        if self.windowHandle() is not None:  # moved by any of its parts
            self.windowHandle().startSystemMove()

    def closeEvent(self, event) -> None:
        event.ignore()  # Alt+F4: stops the recording, the window is hidden then
        self.stop_requested.emit()


class CameraPanel(RecordPanel):
    """Record the webcam (with its picture in the panel) or the screen (Edison is minimized)."""

    SOUND_OPTIONAL = True

    def __init__(self, controller, player, parent=None):
        super().__init__(controller, player, "Enregistrer une vidéo", parent)
        self._capture = VideoCapture(self)
        self._capture.written.connect(self._on_written)
        self._capture.failed.connect(self._on_source_failed, Qt.ConnectionType.QueuedConnection)
        self._source_failed = False
        self._capture.picture_ready.connect(self._on_picture)
        self._window_state = None  # state of the main window before it was minimized
        self._remote = _Remote()
        self._remote.stop_requested.connect(self.toggle_recording)
        self._sources = video_sources()
        self.sources = ComboBox()
        for source in self._sources:
            self.sources.addItem(source.label)
        self.view = _CameraView()
        controls = QHBoxLayout()
        controls.addWidget(self.time_label)
        controls.addWidget(self.record_button, 1)
        form = QVBoxLayout()
        form.setSpacing(6)
        form.addWidget(self.sources)
        form.addWidget(self.microphones)
        form.addWidget(self.meter)
        self.content.addWidget(self.view)
        self.content.addLayout(controls)
        self.content.addWidget(self.status)
        self.content.addLayout(form)
        for widget in (self.place, self.play_along, self.headphones):
            self.content.addWidget(widget)
        self.content.addStretch()
        self.sources.currentIndexChanged.connect(self._on_source_changed)
        self.prepare()

    @property
    def source(self):
        """Selected webcam or screen."""
        return self._sources[self.sources.currentIndex()]

    # ----------------------------------------------------------------- source
    def _on_source_changed(self) -> None:
        self._capture.close_source()
        self._source_failed = False
        self.record_button.setEnabled(True)
        self.status.setText(self.ready_text())
        self.update_inputs()

    def update_inputs(self) -> None:
        super().update_inputs()
        screen = self.source.is_screen
        self.sources.setEnabled(self._state == READY)
        self.play_along.setVisible(not screen)  # the montage would hide what is filmed
        self.headphones.setVisible(not screen)
        # The webcam is only on when its picture is useful; the screen is not filmed before the countdown
        needed = self.busy or (self._state == READY and not screen and not self._source_failed)
        if needed and not self._capture.is_open:
            self.view.show_text("Ouverture de la webcam…")
            self._capture.open(self.source)
        elif not needed:
            self._capture.close_source()
            self.view.show_text("Aucune image")
        # The result is shown in the render area, and the screen would be filmed inside itself
        self.view.setVisible(not screen and (needed or self._state == READY))
        self._show_remote(screen and self.busy)

    def _show_remote(self, visible: bool) -> None:
        window = self.window()
        if visible:
            self._update_remote()
            if self._window_state is None:
                self._window_state = window.windowState()
                filmed = self.source.device
                others = [screen for screen in QGuiApplication.screens() if screen is not filmed]
                self._remote.show_on(others[0] if others else filmed)  # not filmed if possible
                window.showMinimized()
        elif self._window_state is not None:
            self._remote.hide()
            window.setWindowState(self._window_state)
            self._window_state = None
            window.raise_()
            window.activateWindow()

    def _update_remote(self) -> None:
        """Repeat the main button and the time in the small window."""
        self._remote.button.setText("Annuler" if self._state == COUNTING else "Arrêter")
        self._remote.label.setText(self.time_label.text())

    def _on_picture(self, image: QImage) -> None:
        if self._capture.is_open and not self.source.is_screen:
            self.view.show_image(image)

    def _on_source_failed(self, message: str) -> None:
        if self._state == RECORDING:  # what has been filmed is kept
            self.stop_recording()
            return
        if self._state not in (READY, COUNTING):
            return
        self._source_failed = True
        self.fail(message)
        self.record_button.setEnabled(self.source.is_screen)  # the screen is asked again at each attempt

    # -------------------------------------------------------------- recording
    def ready_text(self) -> str:
        text = "Edison se réduira pendant l'enregistrement. " if self.source.is_screen else ""
        if self.place.isChecked():
            return f"{text}La vidéo sera placée au curseur ({format_time(self._start)})."
        return f"{text}La vidéo sera ajoutée à vos médias, sans être placée dans la trame."

    def can_record(self) -> bool:
        return self.source.is_screen or not self._source_failed

    def plays_montage(self) -> bool:
        return not self.source.is_screen and super().plays_montage()

    def new_path(self) -> Path:
        name = "Écran" if self.source.is_screen else "Webcam"
        return recordings_dir() / f"{name} {datetime.now():%Y-%m-%d %Hh%Mm%S}.mp4"

    def start_capture(self, path: Path) -> None:
        if not self._capture.is_open:
            raise RecordingError("Cette source ne répond plus.")
        if self._recorder.active:
            self._recorder.start(path.with_suffix(".son.wav"))
        self._capture.begin(path)
        self._waited = 0.0

    def stop_capture(self) -> None:
        take = self._recorder.stop()
        self._quiet = take is not None and take.is_quiet
        if take is not None and (take.error or not take.frames):
            take.path.unlink(missing_ok=True)
            take = None
        self._capture.end(self._path, take.path if take else None, take.started_at if take else None)

    def _on_written(self, path: str, started_at: float, error: str) -> None:
        if self._closed:
            return
        if error:
            self.fail(error)
            return
        played_at = self._player.started_at
        self.on_captured(Path(path), played_at - started_at if played_at is not None else 0.0)

    def on_tick(self) -> None:
        if self._state == RECORDING:
            elapsed = self._capture.elapsed
            self._waited += self._poll.interval() / 1000
            if not elapsed and self._waited > FIRST_PICTURE_DELAY:
                self.stop_recording()  # explains that no picture was received
                return
            self.show_elapsed(elapsed)
        if self.busy:
            self._update_remote()

    def _close(self) -> None:
        self._show_remote(False)
        super()._close()
        self._capture.close()  # finishes the file if the project is closed during a recording
        self._remote.deleteLater()
