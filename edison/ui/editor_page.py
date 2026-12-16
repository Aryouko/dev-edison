"""Editing page: Import/Export tabs, render area and timeline."""

import logging

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSplitter, QStackedWidget,
                               QVBoxLayout, QWidget)

from edison.ui.export_panel import ExportPanel
from edison.ui.import_panel import ImportPanel
from edison.ui.layer_editor import LayerEditorView
from edison.ui.preview import PreviewPanel
from edison.ui.record_panel import RecordPanel, VoicePanel
from edison.ui.timeline import TimelinePanel

logger = logging.getLogger(__name__)


class _Toast(QLabel):
    """Short message shown at the bottom of the page for a few seconds."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setWordWrap(True)
        self.setMaximumWidth(520)
        self._timer = QTimer(self, singleShot=True, interval=3500)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str) -> None:
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 28)
        self.show()
        self.raise_()
        self._timer.start()


class _SidePanel(QFrame):
    """Top left area: the "Import" and "Export" tabs, or the settings of the tool being used."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.import_panel = ImportPanel(controller)
        self.export_panel = ExportPanel(controller)
        stack = QStackedWidget()
        stack.addWidget(self.import_panel)
        stack.addWidget(self.export_panel)
        tab_bar = QFrame()
        tab_bar.setObjectName("TabBar")
        tabs = QHBoxLayout(tab_bar)
        tabs.setContentsMargins(4, 4, 4, 4)
        tabs.setSpacing(4)
        group = QButtonGroup(self)
        for index, name in enumerate(("Import", "Export")):
            button = QPushButton(name)
            button.setObjectName("Tab")
            button.setCheckable(True)
            button.setChecked(index == 0)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            group.addButton(button, index)
            tabs.addWidget(button)
        group.idClicked.connect(stack.setCurrentIndex)
        self._tabs = QWidget()
        tabs_layout = QVBoxLayout(self._tabs)
        tabs_layout.setContentsMargins(0, 0, 0, 0)
        tabs_layout.setSpacing(10)
        tabs_layout.addWidget(tab_bar, 0, Qt.AlignmentFlag.AlignLeft)
        tabs_layout.addWidget(stack, 1)
        self.tool = None  # ToolPanel currently shown
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(14, 14, 14, 12)
        self._layout.addWidget(self._tabs)

    def show_tool(self, tool) -> None:
        """Replace the tabs by the settings of a tool."""
        self.tool = tool
        self._tabs.hide()
        self._layout.addWidget(tool)
        tool.show()
        tool.setFocus()

    def close_tool(self) -> None:
        """Show the tabs again."""
        self._layout.removeWidget(self.tool)
        self.tool.hide()
        self.tool.deleteLater()
        self.tool = None
        self._tabs.show()


class EditorPage(QWidget):
    """Editing page."""

    tool_changed = Signal(bool)  # a tool has been opened (True) or closed (False)
    recording_changed = Signal(bool)

    def __init__(self, controller, player, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self._controller = controller
        self._player = player
        self.side_panel = _SidePanel(controller)
        self.side_panel.setMinimumWidth(300)
        preview_frame = QFrame()
        preview_frame.setObjectName("Panel")
        self.preview = PreviewPanel(controller, player, LayerEditorView(controller, player))
        frame_layout = QVBoxLayout(preview_frame)
        frame_layout.setContentsMargins(0, 0, 0, 0)
        frame_layout.addWidget(self.preview)

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self.side_panel)
        top.addWidget(preview_frame)
        top.setStretchFactor(1, 1)
        top.setSizes([380, 900])
        top.setChildrenCollapsible(False)

        timeline_frame = QFrame()
        timeline_frame.setObjectName("Panel")
        self.timeline_panel = TimelinePanel(controller, player)
        timeline_layout = QVBoxLayout(timeline_frame)
        timeline_layout.setContentsMargins(0, 0, 0, 0)
        timeline_layout.addWidget(self.timeline_panel)

        main = QSplitter(Qt.Orientation.Vertical)
        main.addWidget(top)
        main.addWidget(timeline_frame)
        main.setStretchFactor(0, 3)
        main.setStretchFactor(1, 2)
        main.setSizes([520, 380])
        main.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(main)

        self.timeline_panel.tool_opened.connect(self._open_tool)
        controller.project_closed.connect(self._interrupt_tool)
        self._toast = _Toast(self)
        controller.message.connect(self._toast.show_message)
        self._add_shortcut(Qt.Key.Key_Space, player.toggle)
        self._add_shortcut(Qt.Key.Key_Left, lambda: player.step_frame(-1))
        self._add_shortcut(Qt.Key.Key_Right, lambda: player.step_frame(1))

    def _add_shortcut(self, key, slot) -> None:
        action = QAction(self)
        action.setShortcut(QKeySequence(key))
        action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        action.triggered.connect(slot)
        self.addAction(action)

    def _open_tool(self, tool) -> None:
        """Show the settings of a tool; until it is closed, the project can only be played."""
        self._cancel_tool()
        tool.finished.connect(self._on_tool_finished)
        if isinstance(tool, RecordPanel):
            tool.recording_changed.connect(self.recording_changed)
            tool.progressed.connect(self.timeline_panel.timeline.set_recording)
        self._lock(True)
        self.side_panel.show_tool(tool)
        self.tool_changed.emit(True)

    def record_voice(self) -> None:
        """Open the settings of the voice-over."""
        self._player.pause()
        self._open_tool(VoicePanel(self._controller, self._player))

    def record_video(self) -> None:
        """Open the settings of the recording of the webcam or of the screen."""
        try:
            from edison.ui.camera_panel import CameraPanel  # loads Qt Multimedia only when it is needed
        except ImportError:
            logger.exception("Qt Multimedia unavailable")
            self._controller.message.emit("L'enregistrement vidéo n'est pas disponible sur cet ordinateur.")
            return
        self._player.pause()
        self._open_tool(CameraPanel(self._controller, self._player))

    def _on_tool_finished(self) -> None:
        self.side_panel.close_tool()
        self._lock(False)
        self.timeline_panel.timeline.setFocus()
        self.tool_changed.emit(False)

    def _interrupt_tool(self) -> None:
        if self.side_panel.tool is not None:
            self.side_panel.tool.interrupt()

    def _cancel_tool(self) -> None:
        if self.side_panel.tool is not None:
            self.side_panel.tool.reject()

    def _lock(self, locked: bool) -> None:
        self.timeline_panel.set_locked(locked)
        self.preview.view.set_locked(locked)

    @property
    def export_panel(self) -> "ExportPanel":
        return self.side_panel.export_panel

    @property
    def import_panel(self) -> "ImportPanel":
        return self.side_panel.import_panel
