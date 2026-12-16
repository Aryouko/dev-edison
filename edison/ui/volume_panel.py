"""Volume of audio clips, heard while it is being chosen."""

from PySide6.QtWidgets import QLabel

from edison.effects import Param
from edison.model import editing
from edison.ui.effects_panel import ParamEditor
from edison.ui.tool_panel import ToolPanel


class VolumePanel(ToolPanel):
    """Choose the volume of audio clips (0 to 200 %).

    Parameters
    ----------
    player, project, played
        See :class:`ToolPanel`.
    volume : float
        Current volume (1.0 = 100 %).
    clip_ids : set of str
        Clips to change.
    commit : callable
        ``commit(volume)`` applies it for real (undoable).
    """

    def __init__(self, player, project, played, volume: float, clip_ids: set, commit, parent=None):
        super().__init__(player, project, played, "Volume", "Appliquer", parent)
        self._clip_ids = clip_ids
        self._commit = commit
        self.editor = ParamEditor(Param("volume", "Volume", 100, 0, 200, suffix=" %"), volume * 100)
        self.editor.changed.connect(self.schedule_preview)
        hint = QLabel("100 % correspond au volume d'origine. Lancez la lecture pour écouter le résultat.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self.content.addWidget(self.editor)
        self.content.addWidget(hint)
        self.content.addStretch()

    def build_preview(self, project) -> bool:
        editing.set_volume(project, self._clip_ids, self.editor.value() / 100)
        return True

    def commit(self) -> None:
        self._commit(self.editor.value() / 100)
