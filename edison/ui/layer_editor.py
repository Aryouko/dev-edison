"""Moving and resizing pictures directly in the render area.

The selected clip of a video or text track (image, video or text) gets a frame with four handles:
* drag inside the frame: move the picture (it snaps to the centre and to the edges);
* drag a corner: resize it (the centre stays in place, the proportions are kept);
* mouse wheel on the picture: resize it step by step;
* double-click: put it back in its original place;
* click on another picture: select it.

While dragging, a modified copy of the project is shown (``Player.set_preview``); the real
project changes once, when the mouse button is released: one undoable action per drag.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from edison.model.editing import MAX_SCALE, MIN_SCALE
from edison.model.project import Clip, Media, Project
from edison.render.renderer import layer_geometry, visible_layers
from edison.ui import theme
from edison.ui.preview import VideoView

HANDLE_SIZE = 10  # pixels
SNAP_DISTANCE = 8  # pixels of the screen
WHEEL_STEP = 1.1  # scale factor of one wheel notch
HINT = "Glisser pour déplacer  •  coins ou molette pour redimensionner  •  double-clic pour réinitialiser"


@dataclass
class _Drag:
    """A picture being moved or resized."""

    mode: str  # "move" or "scale"
    clip_id: str
    press: QPointF
    start: tuple[float, float, float]  # position_x, position_y, scale when the button was pressed
    preview: Project  # copy of the project shown while dragging
    clip: Clip  # the clip in that copy


class LayerEditorView(VideoView):
    """Render area where the pictures of the video tracks can be moved and resized."""

    def __init__(self, controller, player, parent=None):
        super().__init__(parent)
        self._controller = controller
        self._player = player
        self._drag: _Drag | None = None
        self._guides: list[tuple[str, float]] = []  # snapping lines shown while dragging ("x" or "y", value)
        self.setMouseTracking(True)
        controller.selection_changed.connect(self.update)
        controller.project_changed.connect(self.update)
        player.position_changed.connect(self.update)

    # ================================================================ geometry
    def _project(self) -> Project | None:
        return self._drag.preview if self._drag else self._controller.project

    def _target(self) -> tuple[Clip, Media | None] | None:
        """The selected picture visible at the cursor, if any (the one that can be edited)."""
        project = self._project()
        if project is None:
            return None
        selected = {self._drag.clip_id} if self._drag else self._controller.selected_clips
        return next(((clip, media) for clip, media in visible_layers(project, self._player.position)
                     if clip.id in selected), None)

    def _frame_of(self, clip: Clip, media: Media | None) -> QRectF:
        """Rectangle of a picture in the widget (same computation as the rendering)."""
        project, area = self._project(), self.image_rect()
        left, top, width, height = layer_geometry(media, clip, project.width, project.height)
        sx, sy = area.width() / project.width, area.height() / project.height
        return QRectF(area.left() + left * sx, area.top() + top * sy, width * sx, height * sy)

    @staticmethod
    def _corners(frame: QRectF) -> list[QPointF]:
        return [frame.topLeft(), frame.topRight(), frame.bottomLeft(), frame.bottomRight()]

    def _corner_at(self, frame: QRectF, position: QPointF) -> QPointF | None:
        return next((corner for corner in self._corners(frame)
                     if abs(corner.x() - position.x()) <= HANDLE_SIZE and abs(corner.y() - position.y()) <= HANDLE_SIZE),
                    None)

    def _layer_at(self, position: QPointF) -> Clip | None:
        """Picture in front under the mouse."""
        project = self._controller.project
        for clip, media in visible_layers(project, self._player.position):
            if self._frame_of(clip, media).contains(position):
                return clip
        return None

    # =================================================================== mouse
    def _editable(self) -> bool:
        return not self._empty and self._controller.project is not None

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._editable():
            return
        position = event.position()
        target = self._target()
        mode = None
        if target is not None:
            frame = self._frame_of(*target)
            if self._corner_at(frame, position) is not None:
                mode = "scale"
            elif frame.contains(position):
                mode = "move"
        if mode is None:  # click on another picture: select it, then it can be dragged at once
            clicked = self._layer_at(position)
            if clicked is None:
                return
            self._controller.select_clips([clicked.id])
            target, mode = self._target(), "move"
            if target is None:
                return
        clip = target[0]
        self._player.pause()
        preview = copy.deepcopy(self._controller.project)
        self._drag = _Drag(mode, clip.id, position, (clip.position_x, clip.position_y, clip.scale),
                           preview, preview.find_clip(clip.id)[1])
        self._player.set_preview(preview)

    def mouseMoveEvent(self, event) -> None:
        position = event.position()
        if self._drag is None:
            self._update_cursor(position)
            return
        if self._drag.mode == "move":
            self._move_to(position)
        else:
            self._scale_to(position)
        self._player.refresh()
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        drag, self._drag = self._drag, None
        if drag is None:
            return
        self._guides = []
        self._player.set_preview(None)
        values = (drag.clip.position_x, drag.clip.position_y, drag.clip.scale)
        if values != drag.start:
            self._controller.set_transform(drag.clip_id, *values)
        self._update_cursor(event.position())
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        target = self._target() if self._editable() else None
        if target is not None and self._frame_of(*target).contains(event.position()):
            self._controller.set_transform(target[0].id, 0.5, 0.5, 1.0)

    def wheelEvent(self, event) -> None:
        target = self._target() if self._editable() and self._drag is None else None
        if target is None or not self._frame_of(*target).contains(event.position()):
            event.ignore()
            return
        clip = target[0]
        scale = clip.scale * WHEEL_STEP ** (event.angleDelta().y() / 120)
        self._controller.set_transform(clip.id, clip.position_x, clip.position_y, scale)
        event.accept()

    def leaveEvent(self, _event) -> None:
        if self._drag is None:
            self.unsetCursor()

    def _update_cursor(self, position: QPointF) -> None:
        target = self._target() if self._editable() else None
        frame = self._frame_of(*target) if target else None
        corner = self._corner_at(frame, position) if frame else None
        if corner is not None:
            diagonal = (corner == frame.topLeft()) or (corner == frame.bottomRight())
            self.setCursor(Qt.CursorShape.SizeFDiagCursor if diagonal else Qt.CursorShape.SizeBDiagCursor)
        elif frame is not None and frame.contains(position):
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            self.setToolTip(HINT)
            return
        elif self._editable() and self._layer_at(position) is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()
        self.setToolTip("")

    # ============================================================ move, scale
    def _move_to(self, position: QPointF) -> None:
        drag, area, project = self._drag, self.image_rect(), self._drag.preview
        start_x, start_y, _ = drag.start
        x = start_x + (position.x() - drag.press.x()) / area.width()
        y = start_y + (position.y() - drag.press.y()) / area.height()
        # Half size of the picture (fraction of the output), for the snapping of its edges
        _, _, width, height = layer_geometry(project.get_media(drag.clip.media_id), drag.clip,
                                             project.width, project.height)
        half_width, half_height = width / project.width / 2, height / project.height / 2
        self._guides = []
        x = self._snap(x, half_width, SNAP_DISTANCE / area.width(), "x")
        y = self._snap(y, half_height, SNAP_DISTANCE / area.height(), "y")
        drag.clip.position_x, drag.clip.position_y = x, y

    def _snap(self, centre: float, half: float, tolerance: float, axis: str) -> float:
        """Align the centre or an edge of the picture on the centre or an edge of the output."""
        for target, offset in ((0.5, 0.0), (0.0, half), (1.0, -half)):  # centre, first edge, last edge
            if abs(centre - offset - target) <= tolerance:
                self._guides.append((axis, target))
                return target + offset
        return centre

    def _scale_to(self, position: QPointF) -> None:
        drag = self._drag
        _, _, start_scale = drag.start
        centre = self._frame_of(drag.clip, drag.preview.get_media(drag.clip.media_id)).center()
        pressed = math.dist((drag.press.x(), drag.press.y()), (centre.x(), centre.y()))
        current = math.dist((position.x(), position.y()), (centre.x(), centre.y()))
        if pressed > 1:
            drag.clip.scale = min(max(start_scale * current / pressed, MIN_SCALE), MAX_SCALE)

    # ================================================================ painting
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        target = self._target() if self._editable() else None
        if target is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self.image_rect()
        painter.setPen(QPen(QColor(theme.PRIMARY_LIGHT), 1, Qt.PenStyle.DashLine))
        for axis, value in self._guides:  # snapping lines
            if axis == "x":
                x = area.left() + value * area.width()
                painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            else:
                y = area.top() + value * area.height()
                painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        frame = self._frame_of(*target)
        painter.setPen(QPen(QColor(theme.ACCENT), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(frame)
        painter.setBrush(QColor(theme.CREAM))
        for corner in self._corners(frame):
            painter.drawRect(QRectF(corner.x() - HANDLE_SIZE / 2, corner.y() - HANDLE_SIZE / 2,
                                    HANDLE_SIZE, HANDLE_SIZE))
