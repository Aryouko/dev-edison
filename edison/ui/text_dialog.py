"""Text pop-up: content and style of a text clip, with live preview."""

import copy
from dataclasses import replace

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QColorDialog, QDialog, QFormLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

from edison.effects import Param
from edison.model.project import TextContent
from edison.render.text import FONTS
from edison.ui.effects_dialog import PREVIEW_DELAY_MS, ParamEditor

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


class TextDialog(QDialog):
    """Write a text and choose its style; the render area shows the result while typing.

    Parameters
    ----------
    parent : QWidget
        Parent window.
    player : Player
        Player showing the preview.
    project : Project
        Current project (never modified by the dialog).
    preview : callable
        ``preview(project_copy, text)`` puts the text in a copy of the project.
    commit : callable
        ``commit(text)`` applies it for real (undoable).
    text : TextContent, optional
        Text to modify (a new text if not given).
    """

    def __init__(self, parent, player, project, preview, commit, text: TextContent | None = None):
        super().__init__(parent)
        self._player = player
        self._project = project
        self._preview_function = preview
        self._commit = commit
        self._original = text or TextContent("Votre texte")
        self._timer = QTimer(self, singleShot=True, interval=PREVIEW_DELAY_MS)
        self._timer.timeout.connect(self._update_preview)
        self.setWindowTitle("Texte")
        self.setMinimumWidth(420)

        title = QLabel("Modifier le texte" if text else "Ajouter un texte")
        title.setObjectName("DialogTitle")
        self.edit = QPlainTextEdit(self._original.content)
        self.edit.setTabChangesFocus(True)
        self.edit.setFixedHeight(90)
        self.edit.selectAll()
        self.edit.textChanged.connect(self._on_changed)
        form = QFormLayout()
        form.setSpacing(12)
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
        cancel = QPushButton("Annuler")
        cancel.clicked.connect(self.reject)
        self.apply_button = QPushButton("Appliquer" if text else "Ajouter")
        self.apply_button.setObjectName("Primary")
        self.apply_button.clicked.connect(self.accept)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(cancel)
        footer.addWidget(self.apply_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(self.edit)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addLayout(footer)
        self.edit.setFocus()
        self._update_preview()

    def value(self) -> TextContent:
        """Text and style currently chosen."""
        return replace(self._original, content=self.edit.toPlainText().strip("\n"),
                       **{name: editor.value() for name, editor in self.editors.items()})

    def _on_changed(self) -> None:
        self.apply_button.setEnabled(bool(self.value().content.strip()))
        self._timer.start()

    def _update_preview(self) -> None:
        text = self.value()
        if text.content.strip():
            preview = copy.deepcopy(self._project)
            self._preview_function(preview, text)
            self._player.set_preview(preview)

    def done(self, result: int) -> None:
        """Every way of closing the dialog goes through here."""
        self._timer.stop()
        self._player.set_preview(None)
        if result == QDialog.DialogCode.Accepted:
            self._commit(self.value())
        super().done(result)

    @classmethod
    def run(cls, parent, *args, **kwargs) -> None:
        """Open the dialog over the Import/Export area, so that the render area stays visible."""
        dialog = cls(parent, *args, **kwargs)
        dialog.adjustSize()
        dialog.move(parent.window().mapToGlobal(QPoint(24, 90)))
        dialog.exec()
