"""Main window: header with the "Fichier" menu, home page and editing page."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMenu, QMenuBar,
                               QStackedWidget, QToolButton, QWidget)

from edison.config import APP_NAME, ASSETS_DIR, PROJECT_EXTENSION, projects_dir
from edison.controller.player import Player
from edison.controller.project_controller import ProjectController
from edison.controller.recent import delete_project, find_backup, recent_projects, remove_backup
from edison.model.project import ProjectFileError
from edison.ui import icons, messages, theme
from edison.ui.dialogs import NameDialog
from edison.ui.editor_page import EditorPage
from edison.ui.home_page import HomePage
from edison.ui.preview import FullscreenOverlay

PROJECT_FILTER = f"Projets Edison (*{PROJECT_EXTENSION})"


class HeaderBar(QWidget):
    """Top bar: logo + title (back to the home page), project name, "Fichier" menu, save status, recording."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("HeaderBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        # Logo and title in ONE button: clicking either goes back to the home page.
        self.home_button = QToolButton()
        self.home_button.setObjectName("HomeButton")
        self.home_button.setText("EDISON")
        self.home_button.setIcon(QIcon(str(ASSETS_DIR / "logo.png")))
        self.home_button.setIconSize(QSize(30, 30))
        self.home_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.home_button.setToolTip("Retour à l'accueil")
        self.home_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.project_label = QLabel()
        self.project_label.setObjectName("ProjectLabel")
        self.menu_bar = QMenuBar()
        self.menu_bar.setNativeMenuBar(False)
        self.status_label = QLabel()
        self.status_label.setObjectName("Muted")
        self.record_audio_button = self._record_button("microphone", "REC audio", "Enregistrer une voix-off au micro")
        self.record_video_button = self._record_button("camera", "REC vidéo", "Filmer la webcam ou l'écran")
        self.recording_label = QLabel("●  Enregistrement")
        self.recording_label.setObjectName("Recording")
        self.recording_label.hide()
        self._blink = QTimer(self, interval=600)
        self._blink.timeout.connect(self._on_blink)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 18, 6)
        layout.setSpacing(8)
        layout.addWidget(self.home_button)
        layout.addWidget(self.project_label)
        layout.addSpacing(16)
        layout.addWidget(self.menu_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch()
        layout.addWidget(self.status_label)
        layout.addSpacing(8)
        layout.addWidget(self.recording_label)
        layout.addWidget(self.record_audio_button)
        layout.addWidget(self.record_video_button)

    @staticmethod
    def _record_button(icon: str, text: str, tooltip: str) -> QToolButton:
        button = QToolButton()
        button.setObjectName("ToolbarButton")
        button.setIcon(icons.icon(icon, theme.DANGER, 18))
        button.setText(text)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setToolTip(tooltip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def set_recording(self, recording: bool) -> None:
        """Show that a recording is in progress, wherever the user looks."""
        self.recording_label.setVisible(recording)
        self._on_blink(restart=True)
        self._blink.start() if recording else self._blink.stop()

    def _on_blink(self, restart: bool = False) -> None:
        dot = "○" if not restart and self.recording_label.text().startswith("●") else "●"
        self.recording_label.setText(f"{dot}  Enregistrement")


class MainWindow(QMainWindow):
    """Application window."""

    def __init__(self):
        super().__init__()
        self.controller = ProjectController(self)
        self.player = Player(self.controller, self)
        self.setWindowIcon(QIcon(str(ASSETS_DIR / "logo.png")))
        self.resize(1440, 880)
        self.setMinimumSize(1100, 700)

        self.header = HeaderBar()
        self.header.home_button.clicked.connect(self.show_home)
        self.setMenuWidget(self.header)
        self._create_file_menu()

        self.home = HomePage()
        self.home.new_project_requested.connect(self.new_project)
        self.home.open_project_requested.connect(self.open_project)
        self.home.delete_project_requested.connect(self.delete_project)
        self.home.browse_requested.connect(self.open_project)
        self.editor = EditorPage(self.controller, self.player)
        self.header.record_audio_button.clicked.connect(self.editor.record_voice)
        self.header.record_video_button.clicked.connect(self.editor.record_video)
        self.editor.tool_changed.connect(self.header.record_audio_button.setDisabled)
        self.editor.tool_changed.connect(self.header.record_video_button.setDisabled)
        self.editor.recording_changed.connect(self.header.set_recording)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.home)
        self.stack.addWidget(self.editor)
        self.setCentralWidget(self.stack)
        self.fullscreen = FullscreenOverlay(self.player, self)
        self.editor.preview.fullscreen_requested.connect(self.fullscreen.open)

        self.controller.dirty_changed.connect(self._update_header)
        self.controller.project_renamed.connect(self._update_header)
        self.controller.project_opened.connect(self._update_header)
        self.controller.missing_media.connect(self._warn_missing_media)
        self._show_page(self.home)

    # ================================================================= menu
    def _create_file_menu(self) -> None:
        menu = self.header.menu_bar.addMenu("Fichier")
        self.rename_action = self._action(menu, "Renommer le projet…", "Ctrl+R", self.rename_project)
        menu.addSeparator()
        self._action(menu, "Nouveau projet…", QKeySequence.StandardKey.New, self.new_project)
        self._action(menu, "Ouvrir un projet…", QKeySequence.StandardKey.Open, self.open_project)
        self.recent_menu = QMenu("Projets récents", menu)
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        menu.addMenu(self.recent_menu)
        menu.addSeparator()
        self.save_action = self._action(menu, "Enregistrer", QKeySequence.StandardKey.Save, self.save_project)
        self.save_as_action = self._action(menu, "Enregistrer sous…", "Ctrl+Shift+S", self.save_project_as)
        menu.addSeparator()
        self.delete_action = self._action(menu, "Supprimer le projet…", None, self.delete_current_project)
        menu.addSeparator()
        self._action(menu, "Quitter", "Ctrl+Q", self.close)

    def _action(self, menu: QMenu, text: str, shortcut, slot) -> QAction:
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(slot)
        menu.addAction(action)
        self.addAction(action)  # shortcut active even when the menu is closed
        return action

    def _fill_recent_menu(self) -> None:
        self.recent_menu.clear()
        paths = recent_projects()
        for path in paths:
            self.recent_menu.addAction(Path(path).stem, lambda p=path: self.open_project(p)).setToolTip(path)
        if not paths:
            self.recent_menu.addAction("Aucun projet récent").setEnabled(False)

    # ================================================================ pages
    def _show_page(self, page: QWidget) -> None:
        self.stack.setCurrentWidget(page)
        in_editor = page is self.editor
        for action in (self.rename_action, self.save_action, self.save_as_action, self.delete_action):
            action.setEnabled(in_editor)
        if in_editor:
            # Keyboard focus in the editor: the Space key plays at once, without clicking anywhere first.
            self.editor.timeline_panel.timeline.setFocus()
        else:
            self.home.refresh()
        self._update_header()

    def show_home(self) -> None:
        """Close the project (after confirmation) and go back to the home page."""
        if self.stack.currentWidget() is self.editor and self._confirm_discard():
            self.controller.close_project()
            self._show_page(self.home)

    def _update_header(self) -> None:
        project = self.controller.project
        in_project = project is not None and self.stack.currentWidget() is self.editor
        self.header.record_audio_button.setVisible(in_project)
        self.header.record_video_button.setVisible(in_project)
        self.header.project_label.setVisible(in_project)  # hidden on the home page: "Fichier" follows the title
        if not in_project:
            self.header.status_label.setText("")
            self.setWindowTitle(APP_NAME)
            return
        self.header.project_label.setText(f"/  {project.name}")
        if self.controller.is_dirty:
            self.header.status_label.setText("Modifications non enregistrées")
        elif self.controller.last_saved:
            self.header.status_label.setText(f"Enregistré à {self.controller.last_saved:%H:%M}")
        self.setWindowTitle(f"{project.name}{' *' if self.controller.is_dirty else ''} — {APP_NAME}")

    # ======================================================= project files
    def _confirm_discard(self) -> bool:
        """Ask what to do with unsaved changes. Returns False if the user cancels."""
        if not self.controller.is_dirty:
            return True
        answer = messages.ask_save(self, self.controller.project.name)
        if answer == messages.SAVE:
            return self.save_project()
        return answer == messages.DISCARD

    def new_project(self) -> None:
        """Ask for a name and create a project."""
        if not self._confirm_discard():
            return
        name = NameDialog.ask(self, "Nouveau projet", "Créer")
        if not name:
            return
        try:
            self.controller.create_project(name)
        except OSError as error:
            messages.warning(self, "Création impossible", f"Le projet n'a pas pu être créé :\n{error}")
            return
        self._show_page(self.editor)

    def open_project(self, path: str | None = None) -> None:
        """Open a project file (asks for it if ``path`` is not given)."""
        if not self._confirm_discard():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Ouvrir un projet", str(projects_dir()), PROJECT_FILTER)
            if not path:
                return
        recover = False
        if find_backup(path) is not None:
            answer = messages.ask_recovery(self, Path(path).stem)
            if answer == messages.CANCEL:
                return
            recover = answer == messages.RECOVER
            if not recover:
                remove_backup(path)
        try:
            self.controller.open_project(path, recover)
        except ProjectFileError as error:
            messages.warning(self, "Ouverture impossible", str(error))
            return
        self._show_page(self.editor)

    def save_project(self) -> bool:
        """Save the project. Returns True on success."""
        try:
            self.controller.save()
        except OSError as error:
            messages.warning(self, "Enregistrement impossible", f"Le projet n'a pas pu être enregistré :\n{error}")
            return False
        return True

    def save_project_as(self) -> bool:
        """Save the project to a new file."""
        start = str(self.controller.path or projects_dir() / f"{self.controller.project.name}{PROJECT_EXTENSION}")
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer sous", start, PROJECT_FILTER)
        if not path:
            return False
        path = str(Path(path).with_suffix(PROJECT_EXTENSION))
        try:
            self.controller.save(path)
        except OSError as error:
            messages.warning(self, "Enregistrement impossible", f"Le projet n'a pas pu être enregistré :\n{error}")
            return False
        self._update_header()
        return True

    def rename_project(self) -> None:
        """Rename the project."""
        name = NameDialog.ask(self, "Renommer le projet", "Renommer", self.controller.project.name)
        if name:
            self.controller.rename(name)

    def _confirm_delete(self, name: str) -> bool:
        return messages.confirm(
            self, "Supprimer le projet ?",
            f"« {name} » sera placé dans la corbeille. Les vidéos et les sons importés ne sont pas supprimés.",
            "Supprimer")

    def _move_to_trash(self, path: str) -> None:
        try:
            delete_project(path)
        except OSError as error:
            messages.warning(self, "Suppression impossible", str(error))

    def delete_project(self, path: str, name: str) -> None:
        """Delete a project of the home page (after confirmation)."""
        if self._confirm_delete(name):
            self._move_to_trash(path)
            self.home.refresh()

    def delete_current_project(self) -> None:
        """"Fichier > Supprimer le projet": delete the open project and go back to the home page."""
        path, name = str(self.controller.path), self.controller.project.name
        if self._confirm_delete(name):
            self.controller.close_project()
            self._move_to_trash(path)
            self._show_page(self.home)

    def _warn_missing_media(self, names: list) -> None:
        messages.warning(self, "Médias introuvables",
                         f"Ces fichiers ont été déplacés ou supprimés :\n\n{messages.bullet_list(names)}\n\n"
                         "Leurs clips restent dans la trame mais apparaissent en rouge.")

    def closeEvent(self, event) -> None:
        if self.stack.currentWidget() is self.editor and not self._confirm_discard():
            event.ignore()
            return
        self.editor.export_panel.cancel_and_wait()
        self.player.shutdown()
        self.controller.close_project()  # while every view still exists to receive the signals
        event.accept()
