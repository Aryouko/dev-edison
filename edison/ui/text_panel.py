"""Text panel: content and style of a text clip, with live preview."""

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QFormLayout, QLabel, QPlainTextEdit, QPushButton

from edison.effects import Param
from edison.model.project import TextContent
from edison.render.text import FONTS
from edison.ui.effects_panel import ParamEditor
from edison.ui.tool_panel import ToolPanel

PARAMS = (
    Param("font", "Police", "poppins_bold", choices=tuple((key, name) for key, (name, _) in FONTS.items())),
    Param("size", "Taille", 12, 3, 40, suffix=" %"),
    Param("align", "Alignement", "center", choices=(("left", "À gauche"), ("center", "Centré"), ("right", "À droite"))),
    Param("outline", "Contour", 6, 0, 20, suffix=" %"),
)


class _ColorButton(QPushButton):
    """Button showing a colour; a click opens the colour picker."""

    changed = Signal()

    def __init__(self, color: str, title: str, parent=None):
        super().__init__(parent)
        self._title = title
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._choose)
        self._show(QColor(color) if QColor(color).isValid() else QColor("white"))

    def value(self) -> str:
        return self.text()

    def set_color(self, color: QColor) -> None:
        self._show(color)
        self.changed.emit()

    def _show(self, color: QColor) -> None:
        ink = "#000000" if color.lightness() > 128 else "#ffffff"
        self.setText(color.name())
        self.setStyleSheet(f"background: {color.name()}; color: {ink};")

    def _choose(self) -> None:
        color = QColorDialog.getColor(QColor(self.value()), self.window(), self._title)
        if color.isValid():
            self.set_color(color)


class TextPanel(ToolPanel):
    """Write a text and choose its style; the render area shows the result while typing.

    Parameters
    ----------
    player, project, played
        See :class:`ToolPanel`.
    preview : callable
        ``preview(project_copy, text)`` puts the text in a copy of the project.
    commit : callable
        ``commit(text)`` applies it for real (undoable).
    text : TextContent, optional
        Text to modify (a new text if not given).
    """

    def __init__(self, player, project, played, preview, commit, text: TextContent | None = None, parent=None):
        super().__init__(player, project, played, "Modifier le texte" if text else "Ajouter un texte",
                         "Appliquer" if text else "Ajouter", parent)
        self._preview_function = preview
        self._commit = commit
        self._original = text or TextContent("Votre texte")
        self.edit = QPlainTextEdit(self._original.content)
        self.edit.setTabChangesFocus(True)
        self.edit.setFixedHeight(76)
        self.edit.selectAll()
        self.edit.textChanged.connect(self._on_changed)
        form = QFormLayout()
        form.setSpacing(10)
        self.editors = {}
        for param in PARAMS:
            editor = ParamEditor(param, param.clamp(getattr(self._original, param.name)))
            form.addRow(param.label, editor)
            self.editors[param.name] = editor
        for name, label in (("color", "Couleur"), ("outline_color", "Couleur du contour")):
            editor = _ColorButton(getattr(self._original, name), label)
            form.addRow(label, editor)
            self.editors[name] = editor
        for editor in self.editors.values():
            editor.changed.connect(self._on_changed)
        hint = QLabel("Après validation, déplacez et redimensionnez le texte directement dans la zone de rendu.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self.content.addWidget(self.edit)
        self.content.addLayout(form)
        self.content.addWidget(hint)
        self.content.addStretch()
        self.setFocusProxy(self.edit)  # the text can be typed at once
        self.update_preview()

    def value(self) -> TextContent:
        """Text and style currently chosen."""
        return replace(self._original, content=self.edit.toPlainText().strip("\n"),
                       **{name: editor.value() for name, editor in self.editors.items()})

    def _on_changed(self) -> None:
        self.confirm_button.setEnabled(bool(self.value().content.strip()))
        self.schedule_preview()

    def build_preview(self, project) -> bool:
        text = self.value()
        if not text.content.strip():
            return False
        self._preview_function(project, text)
        return True

    def commit(self) -> None:
        self._commit(self.value())
