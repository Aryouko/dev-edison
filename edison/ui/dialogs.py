"""Small dialogs: project name."""

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget


class _Dialog(QDialog):
    """Dialog with a title, a content and "Annuler" / confirmation buttons."""

    def __init__(self, parent: QWidget, title: str, confirm_text: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(24, 22, 24, 20)
        self._layout.setSpacing(14)
        heading = QLabel(title)
        heading.setObjectName("DialogTitle")
        self._layout.addWidget(heading)
        self.content = QVBoxLayout()
        self.content.setSpacing(10)
        self._layout.addLayout(self.content)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Annuler")
        cancel.clicked.connect(self.reject)
        self.confirm_button = QPushButton(confirm_text)
        self.confirm_button.setObjectName("Primary")
        self.confirm_button.setDefault(True)
        self.confirm_button.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.confirm_button)
        self._layout.addSpacing(6)
        self._layout.addLayout(buttons)


class NameDialog(_Dialog):
    """Ask for a project name."""

    def __init__(self, parent, title: str, confirm_text: str, name: str = ""):
        super().__init__(parent, title, confirm_text)
        label = QLabel("Nom du projet")
        label.setObjectName("Muted")
        self.edit = QLineEdit(name)
        self.edit.setPlaceholderText("Mon super montage")
        self.edit.selectAll()
        self.edit.textChanged.connect(lambda text: self.confirm_button.setEnabled(bool(text.strip())))
        self.confirm_button.setEnabled(bool(name.strip()))
        self.content.addWidget(label)
        self.content.addWidget(self.edit)

    @classmethod
    def ask(cls, parent, title: str, confirm_text: str, name: str = "") -> str | None:
        """Show the dialog and return the name, or None if cancelled."""
        dialog = cls(parent, title, confirm_text, name)
        return dialog.edit.text().strip() if dialog.exec() == QDialog.DialogCode.Accepted else None
