"""Base of the panels showing the settings of a tool (effect, text, volume).

They take the place of the Import/Export tabs instead of opening a window: the render area,
which shows the result while the settings change, is never hidden.
"""

import copy

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from edison.ui import icons

PREVIEW_DELAY_MS = 40  # groups the changes made while a slider is dragged


class ToolPanel(QWidget):
    """Title, scrollable settings, then "Lire l'aperçu", "Annuler" and confirmation buttons.

    A subclass fills ``self.content`` and implements :meth:`build_preview` and :meth:`commit`.
    The project is only modified by :meth:`commit`.

    Parameters
    ----------
    player : Player
        Player showing the preview.
    project : Project
        Current project (never modified by the panel).
    played : tuple of float
        ``(start, end)`` of the edited clips on the timeline: the only part played while the
        panel is open (None: everything).
    title, confirm_text : str
        Texts of the panel and of its confirmation button.
    """

    finished = Signal()  # confirmed or cancelled: the panel can be removed

    def __init__(self, player, project, played: tuple[float, float] | None, title: str, confirm_text: str, parent=None):
        super().__init__(parent)
        self._player = player
        self._project = project
        self._was_playing = player.playing
        player.set_range(*(played or (None,)))
        self._closed = False
        self._preview_timer = QTimer(self, singleShot=True, interval=PREVIEW_DELAY_MS)
        self._preview_timer.timeout.connect(self.update_preview)

        heading = QLabel(title)
        heading.setObjectName("DialogTitle")
        inner = QWidget()
        inner.setObjectName("Transparent")
        self.content = QVBoxLayout(inner)
        self.content.setContentsMargins(0, 0, 8, 0)
        self.content.setSpacing(10)
        scroll = QScrollArea()  # keeps every setting reachable when the window is small
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(inner)

        self._play_button = QPushButton()
        self._play_button.clicked.connect(player.toggle)
        player.playing_changed.connect(self._update_play_button)
        self._update_play_button(player.playing)
        self.cancel_button = QPushButton("Annuler")
        self.cancel_button.clicked.connect(self.reject)
        self.confirm_button = QPushButton(confirm_text)
        self.confirm_button.setObjectName("Primary")
        self.confirm_button.clicked.connect(self.accept)
        footer = QHBoxLayout()
        footer.addWidget(self._play_button)
        footer.addStretch()
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.confirm_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(heading)
        layout.addWidget(scroll, 1)
        layout.addLayout(footer)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.reject,
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)

    # --------------------------------------------------- written by subclasses
    def build_preview(self, project) -> bool:
        """Apply the current settings to ``project`` (a copy). Returns False to show the real project."""
        raise NotImplementedError

    def commit(self) -> None:
        """Apply the current settings for real (undoable)."""
        raise NotImplementedError

    # ---------------------------------------------------------------- preview
    def schedule_preview(self) -> None:
        """Show the new settings in a moment (called at each change)."""
        self._preview_timer.start()

    def update_preview(self) -> None:
        """Show the current settings in the render area."""
        preview = copy.deepcopy(self._project)
        self._player.set_preview(preview if self.build_preview(preview) else None)

    def _update_play_button(self, playing: bool) -> None:
        self._play_button.setIcon(icons.icon("pause" if playing else "play", size=16))
        self._play_button.setText("Pause" if playing else "Lire l'aperçu")

    # ---------------------------------------------------------------- closing
    def accept(self) -> None:
        """Apply the settings and close the panel."""
        if not self._closed and self.confirm_button.isEnabled():
            self._close()
            self.commit()
            self.finished.emit()

    def reject(self) -> None:
        """Close the panel without changing the project."""
        if not self._closed:
            self._close()
            self.finished.emit()

    def interrupt(self) -> None:
        """Close the panel because the project is being closed."""
        self.reject()

    def _close(self) -> None:
        self._closed = True
        self._preview_timer.stop()
        if self._player.playing and not self._was_playing:
            self._player.pause()
        self._player.set_range(None)
        self._player.set_preview(None)
        self._player.playing_changed.disconnect(self._update_play_button)
