"""Messages and questions, with the look of Edison.

They replace ``QMessageBox``, whose buttons and icons come from the system (and may be in
another language than the rest of the interface).
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from edison.config import ASSETS_DIR

SAVE, DISCARD, CANCEL, RECOVER = "save", "discard", "cancel", "recover"
_MASCOT_SIZE = 104
_TEXT_WIDTH = 340
_MAX_LISTED = 8


class MessageDialog(QDialog):
    """Mascot, title, text and buttons. ``answer`` holds the key of the clicked button.

    Parameters
    ----------
    parent : QWidget
        Widget the message is about.
    title, text : str
        Content; ``text`` is never read as HTML (it may contain file names).
    buttons : list of tuple
        ``(key, label, style)`` from left to right; ``style`` is "Primary", "Danger",
        "DangerPrimary" or "" for a plain button.
    default : str
        Key of the button clicked by Enter.
    cancel : str
        Answer given by Escape or by closing the window.
    mascot : str
        Name of the picture (``assets/mascot_<name>.png``).
    """

    def __init__(self, parent: QWidget, title: str, text: str, buttons: list[tuple[str, str, str]],
                 default: str, cancel: str, mascot: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.answer = cancel
        self.buttons: dict[str, QPushButton] = {}

        picture = QLabel()
        picture.setPixmap(self._mascot(mascot))
        heading = QLabel(title)
        heading.setObjectName("DialogTitle")
        heading.setWordWrap(True)
        # Invisible break points: a long path has no space where the line could be cut
        message = QLabel(text.replace("/", "/​").replace("\\", "\\​"))
        message.setObjectName("Message")
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.setWordWrap(True)
        message.setFixedWidth(_TEXT_WIDTH)
        texts = QVBoxLayout()
        texts.setSpacing(8)
        texts.addStretch()
        texts.addWidget(heading)
        texts.addWidget(message)
        texts.addStretch()
        top = QHBoxLayout()
        top.setSpacing(20)
        top.addWidget(picture, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addLayout(texts, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        for key, label, style in buttons:
            button = QPushButton(label)
            button.setObjectName(style)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, key=key: self._choose(key))
            row.addWidget(button)
            self.buttons[key] = button
        self.buttons[default].setDefault(True)
        self.buttons[default].setFocus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(20)
        layout.addLayout(top)
        layout.addLayout(row)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

    def _mascot(self, name: str) -> QPixmap:
        ratio = self.devicePixelRatioF()
        size = round(_MASCOT_SIZE * ratio)
        pixmap = QPixmap(str(ASSETS_DIR / f"mascot_{name}.png")).scaled(
            size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(ratio)
        return pixmap

    def _choose(self, key: str) -> None:
        self.answer = key
        self.accept()


def _ask(parent, title, text, buttons, default, cancel, mascot) -> str:
    dialog = MessageDialog(parent, title, text, buttons, default, cancel, mascot)
    dialog.exec()
    dialog.deleteLater()
    return dialog.answer


def info(parent, title: str, text: str, action: str | None = None) -> bool:
    """Show good news. Returns True if the optional ``action`` button was clicked."""
    buttons = [("ok", "OK", "Primary")]
    if action:
        buttons.insert(0, ("action", action, ""))
    return _ask(parent, title, text, buttons, "ok", "ok", "waving") == "action"


def warning(parent, title: str, text: str) -> None:
    """Explain why something is not possible."""
    _ask(parent, title, text, [("ok", "J'ai compris", "Primary")], "ok", "ok", "sleeping")


def confirm(parent, title: str, text: str, action: str) -> bool:
    """Ask before something destructive. ``action`` names it on the button; Enter cancels."""
    buttons = [(CANCEL, "Annuler", ""), ("action", action, "DangerPrimary")]
    return _ask(parent, title, text, buttons, CANCEL, CANCEL, "laptop") == "action"


def ask_save(parent, project_name: str) -> str:
    """Ask what to do with unsaved changes. Returns SAVE, DISCARD or CANCEL."""
    buttons = [(DISCARD, "Ne pas enregistrer", "Danger"), (CANCEL, "Annuler", ""), (SAVE, "Enregistrer", "Primary")]
    return _ask(parent, "Enregistrer avant de quitter le projet ?",
                f"« {project_name} » contient des modifications non enregistrées. Sans enregistrement, "
                "elles seront perdues.", buttons, SAVE, CANCEL, "laptop")


def ask_recovery(parent, project_name: str) -> str:
    """Ask what to do with changes found in an automatic backup. Returns RECOVER, DISCARD or CANCEL."""
    buttons = [(DISCARD, "Ignorer", "Danger"), (CANCEL, "Annuler", ""), (RECOVER, "Récupérer", "Primary")]
    return _ask(parent, "Récupérer votre travail ?",
                f"Edison s'est arrêté avant l'enregistrement de « {project_name} ». Une copie de secours contient "
                "vos dernières modifications.", buttons, RECOVER, CANCEL, "laptop")


def bullet_list(lines: list[str]) -> str:
    """Return one bullet per line; a very long list is shortened so that the message fits the screen."""
    shown = [f"• {line}" for line in lines[:_MAX_LISTED]]
    if len(lines) > _MAX_LISTED:
        shown.append(f"… et {len(lines) - _MAX_LISTED} de plus")
    return "\n".join(shown)
