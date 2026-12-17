"""Transition between two touching clips."""

from PySide6.QtWidgets import QFormLayout, QLabel, QPushButton

from edison.effects import Param
from edison.model import editing
from edison.model.project import BLACK, CROSSFADE, Clip
from edison.ui import icons
from edison.ui.effects_panel import ParamEditor
from edison.ui.tool_panel import ToolPanel

TRANSITIONS = ((CROSSFADE, "Fondu enchaîné"), (BLACK, "Fondu au noir"))
CONTEXT = 1.0  # seconds played before and after the transition


class TransitionPanel(ToolPanel):
    """Choose the kind and the length of a transition.

    Parameters
    ----------
    player, project
        See :class:`ToolPanel`.
    clip : Clip
        Clip on the right of the junction.
    commit : callable
        ``commit(kind, duration)`` applies it for real (undoable); an empty kind removes it.
    """

    def __init__(self, player, project, clip: Clip, commit, parent=None):
        super().__init__(player, project, None, "Transition", "Appliquer", parent)
        self._clip = clip
        self._commit = commit
        longest = max(editing.MIN_TRANSITION, min(editing.MAX_TRANSITION, int(clip.duration * 10) / 10))
        self.kind = ParamEditor(Param("kind", "Type", CROSSFADE, choices=TRANSITIONS), clip.transition or CROSSFADE)
        self.duration = ParamEditor(Param("duration", "Durée", 1, editing.MIN_TRANSITION, longest, 0.1, suffix=" s"),
                                    min(clip.transition_duration or 1.0, longest))
        self.kind.changed.connect(self.update_preview)
        self.duration.changed.connect(self.schedule_preview)
        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("Type", self.kind)
        form.addRow("Durée", self.duration)
        hint = QLabel("Les clips ne bougent pas : le premier continue pendant la transition (ou reste sur sa "
                      "dernière image). Entre deux morceaux qui se suivent dans la même vidéo, un fondu enchaîné "
                      "ne se voit pas.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self.content.addLayout(form)
        self.content.addWidget(hint)
        self.remove_button = QPushButton(icons.icon("trash", size=16), "Retirer la transition")
        self.remove_button.clicked.connect(self._remove)
        self.remove_button.setVisible(bool(clip.transition))
        self.content.addWidget(self.remove_button)
        self.content.addStretch()
        self.update_preview()
        player.seek(clip.start + self.duration.value() / 2)  # in the middle: the mix is visible

    def build_preview(self, project) -> bool:
        duration = self.duration.value()
        editing.set_transition(project, self._clip.id, self.kind.value(), duration)
        self._player.set_range(max(0.0, self._clip.start - CONTEXT), self._clip.start + duration + CONTEXT)
        return True

    def _remove(self) -> None:
        self.reject()
        self._commit("", 0.0)

    def commit(self) -> None:
        self._commit(self.kind.value(), self.duration.value())
