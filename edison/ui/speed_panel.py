"""Speed of video and audio clips, seen and heard while it is being chosen."""

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton

from edison.effects import Param
from edison.model import editing
from edison.ui.effects_panel import ParamEditor
from edison.ui.tool_panel import ToolPanel
from edison.utils import format_time

PRESETS = (0.5, 1.0, 1.5, 2.0)


class SpeedPanel(ToolPanel):
    """Choose the speed of clips (0.25 to 4).

    Parameters
    ----------
    player, project, played
        See :class:`ToolPanel`.
    speed : float
        Current speed.
    clip_ids : set of str
        Clips to change (the linked ones follow).
    commit : callable
        ``commit(speed)`` applies it for real (undoable).
    """

    def __init__(self, player, project, played, speed: float, clip_ids: set, commit, parent=None):
        super().__init__(player, project, played, "Vitesse", "Appliquer", parent)
        self._clip_ids = editing.expand_links(project, clip_ids)
        self._commit = commit
        self.editor = ParamEditor(Param("speed", "Vitesse", 1, editing.MIN_SPEED, editing.MAX_SPEED, 0.05,
                                        suffix="x"), speed)
        self.editor.changed.connect(self.schedule_preview)
        presets = QHBoxLayout()
        for preset in PRESETS:
            button = QPushButton(f"{preset:g}x".replace(".", ","))
            button.clicked.connect(lambda _checked=False, value=preset: self.choose(value))
            presets.addWidget(button)
        self.status = QLabel()
        self.status.setWordWrap(True)
        hint = QLabel("Sous 1x, le clip est ralenti et devient plus long. La voix garde sa hauteur ; le son peut "
                      "mettre quelques secondes à arriver dans l'aperçu.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self.content.addWidget(self.editor)
        self.content.addLayout(presets)
        self.content.addWidget(self.status)
        self.content.addWidget(hint)
        self.content.addStretch()
        self.update_preview()

    def choose(self, speed: float) -> None:
        """Select a speed and show it."""
        self.editor.set_value(speed)
        self.schedule_preview()

    def build_preview(self, project) -> bool:
        try:
            editing.set_speed(project, self._clip_ids, self.editor.value())
        except editing.EditError as error:
            self.status.setText(str(error))
            self.confirm_button.setEnabled(False)
            return False
        self.confirm_button.setEnabled(True)
        clips = [clip for _, clip in project.iter_clips() if clip.id in self._clip_ids]
        start, end = min(clip.start for clip in clips), max(clip.end for clip in clips)
        self.status.setText(f"Nouvelle durée : {format_time(end - start)}")
        self._player.set_range(start, end)
        return True

    def commit(self) -> None:
        self._commit(self.editor.value())
