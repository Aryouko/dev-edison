"""Moving and resizing pictures directly in the render area.

The selected clip of a video or text track (image, video or text) gets a frame with handles:
* drag inside the frame: move the picture (it snaps to the centre and to the edges);
* drag a corner: resize it (the centre stays in place, the proportions are kept);
* drag the round handle: rotate it (it snaps to the multiples of 45 degrees);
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

from edison.model.editing import MAX_SCALE, MIN_SCALE, normalized_angle
from edison.model.project import Clip, Media, Project
from edison.render.renderer import layer_geometry, visible_layers
from edison.ui import theme
from edison.ui.preview import VideoView

HANDLE_SIZE = 10  # pixels
SNAP_DISTANCE = 8  # pixels of the screen
ROTATION_DISTANCE = 26  # pixels between the frame and the rotation handle
SNAP_ANGLE = 4  # degrees
WHEEL_STEP = 1.1  # scale factor of one wheel notch
HINT = "Glisser pour déplacer  •  coins ou molette pour redimensionner  •  poignée ronde pour pivoter  •  double-clic pour réinitialiser"


@dataclass
class _Drag:
    """A picture being moved or resized."""

    mode: str  # "move", "scale" or "rotate"
    clip_id: str
    press: QPointF
    start: tuple[float, float, float, float]  # position_x, position_y, scale, rotation when the button was pressed
    preview: Project  # copy of the project shown while dragging
    clip: Clip  # the clip in that copy


class LayerEditorView(VideoView):
    """Render area where the pictures of the video tracks can be moved and resized."""

    def __init__(self, controller, player, parent=None):
        super().__init__(parent)
        self._controller = controller
        self._player = player
        self._drag: _Drag | None = None
        self._locked = False  # the settings of a tool are open
        self._guides: list[tuple[str, float]] = []  # snapping lines shown while dragging ("x" or "y", value)
        self.setMouseTracking(True)
        controller.selection_changed.connect(self.update)
        controller.project_changed.connect(self.update)
        player.position_changed.connect(self.update)
        player.playing_changed.connect(self.update)

    def set_locked(self, locked: bool) -> None:
        """Only show the picture, without frame nor handles (while a tool shows its preview)."""
        self._locked = locked
        self.unsetCursor()
        self.setToolTip("")
        self.update()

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
        """Rectangle of a picture in the widget, before its rotation (same computation as the rendering)."""
        project, area = self._project(), self.image_rect()
        left, top, width, height = layer_geometry(media, clip, project.width, project.height)
        sx, sy = area.width() / project.width, area.height() / project.height
        return QRectF(area.left() + left * sx, area.top() + top * sy, width * sx, height * sy)

    @staticmethod
    def _turned(point: QPointF, frame: QRectF, angle: float) -> QPointF:
        """Turn a point around the centre of ``frame``, ``angle`` degrees clockwise."""
        cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        offset = point - frame.center()
        return frame.center() + QPointF(offset.x() * cos - offset.y() * sin, offset.x() * sin + offset.y() * cos)

    def _rotation_handle(self, frame: QRectF, angle: float) -> QPointF:
        """Place of the rotation handle (before the rotation): above the picture, or inside if it would be hidden."""
        top = QPointF(frame.center().x(), frame.top())
        outside = top - QPointF(0, ROTATION_DISTANCE)
        visible = QRectF(self.rect()).adjusted(HANDLE_SIZE, HANDLE_SIZE, -HANDLE_SIZE, -HANDLE_SIZE)
        return outside if visible.contains(self._turned(outside, frame, angle)) else top + QPointF(0, ROTATION_DISTANCE)

    def _handle_at(self, clip: Clip, frame: QRectF, position: QPointF) -> str | None:
        """What a click would do: "rotate", "scale", "move" or None (outside of the picture)."""
        position = self._turned(position, frame, -clip.rotation)  # as if the picture was upright
        handle = self._rotation_handle(frame, clip.rotation)
        if math.dist((handle.x(), handle.y()), (position.x(), position.y())) <= HANDLE_SIZE:
            return "rotate"
        if self._corner_at(frame, position) is not None:
            return "scale"
        return "move" if frame.contains(position) else None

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
            frame = self._frame_of(clip, media)
            if frame.contains(self._turned(position, frame, -clip.rotation)):
                return clip
        return None

    # =================================================================== mouse
    def _editable(self) -> bool:
        return not self._locked and not self._empty and self._controller.project is not None

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._editable():
            return
        position = event.position()
        target = self._target()
        mode = None
        if target is not None:
            mode = self._handle_at(target[0], self._frame_of(*target), position)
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
        self._drag = _Drag(mode, clip.id, position, (clip.position_x, clip.position_y, clip.scale, clip.rotation),
                           preview, preview.find_clip(clip.id)[1])
        self._player.set_preview(preview)

    def mouseMoveEvent(self, event) -> None:
        position = event.position()
        if self._drag is None:
            self._update_cursor(position)
            return
        if self._drag.mode == "move":
            self._move_to(position)
        elif self._drag.mode == "rotate":
            self._rotate_to(position)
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
        values = (drag.clip.position_x, drag.clip.position_y, drag.clip.scale, drag.clip.rotation)
        if values != drag.start:
            self._controller.set_transform(drag.clip_id, *values)
        self._update_cursor(event.position())
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        target = self._target() if self._editable() else None
        if target is not None and self._handle_at(target[0], self._frame_of(*target), event.position()):
            self._controller.set_transform(target[0].id, 0.5, 0.5, 1.0, 0.0)

    def wheelEvent(self, event) -> None:
        target = self._target() if self._editable() and self._drag is None else None
        if target is None or not self._handle_at(target[0], self._frame_of(*target), event.position()):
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
        mode = self._handle_at(target[0], frame, position) if target else None
        if mode == "scale":
            offset = position - frame.center()  # direction on the screen: also right for a rotated picture
            diagonal = offset.x() * offset.y() > 0
            self.setCursor(Qt.CursorShape.SizeFDiagCursor if diagonal else Qt.CursorShape.SizeBDiagCursor)
        elif mode == "rotate":
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.setToolTip("Glisser pour pivoter")
            return
        elif mode == "move":
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            self.setToolTip(HINT)
            return
        elif self._editable() and self._layer_at(position) is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()
        self.setToolTip("")

    # ==================================================== move, scale, rotate
    def _move_to(self, position: QPointF) -> None:
        drag, area, project = self._drag, self.image_rect(), self._drag.preview
        start_x, start_y, _, rotation = drag.start
        x = start_x + (position.x() - drag.press.x()) / area.width()
        y = start_y + (position.y() - drag.press.y()) / area.height()
        # Half size of the picture (fraction of the output), for the snapping of its edges
        _, _, width, height = layer_geometry(project.get_media(drag.clip.media_id), drag.clip,
                                             project.width, project.height)
        cos, sin = abs(math.cos(math.radians(rotation))), abs(math.sin(math.radians(rotation)))
        half_width = (width * cos + height * sin) / project.width / 2
        half_height = (width * sin + height * cos) / project.height / 2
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
        _, _, start_scale, _ = drag.start
        centre = self._frame_of(drag.clip, drag.preview.get_media(drag.clip.media_id)).center()
        pressed = math.dist((drag.press.x(), drag.press.y()), (centre.x(), centre.y()))
        current = math.dist((position.x(), position.y()), (centre.x(), centre.y()))
        if pressed > 1:
            drag.clip.scale = min(max(start_scale * current / pressed, MIN_SCALE), MAX_SCALE)

    def _rotate_to(self, position: QPointF) -> None:
        drag = self._drag
        centre = self._frame_of(drag.clip, drag.preview.get_media(drag.clip.media_id)).center()
        pressed, current = drag.press - centre, position - centre
        turned = math.degrees(math.atan2(current.y(), current.x()) - math.atan2(pressed.y(), pressed.x()))
        angle = drag.start[3] + turned
        nearest = round(angle / 45) * 45
        angle = nearest if abs(angle - nearest) <= SNAP_ANGLE else round(angle)
        drag.clip.rotation = float(normalized_angle(angle))

    # ================================================================ painting
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        target = self._target() if self._editable() and not self._player.playing else None
        if target is None:  # nothing hides the picture during the playback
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
        clip, frame = target[0], self._frame_of(*target)
        if self._drag is not None and self._drag.mode == "rotate":
            painter.setPen(QColor(theme.TEXT))
            label = QRectF(area.center().x() - 32, area.top() + 10, 64, 24)
            painter.fillRect(label, QColor(0, 0, 0, 170))
            painter.drawText(label, Qt.AlignmentFlag.AlignCenter, f"{clip.rotation:.0f}°")
        handle = self._rotation_handle(frame, clip.rotation)
        painter.translate(frame.center())
        painter.rotate(clip.rotation)
        painter.translate(-frame.center())
        painter.setPen(QPen(QColor(theme.ACCENT), 2))
        painter.drawLine(QPointF(handle.x(), frame.top()), handle)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(frame)
        painter.setBrush(QColor(theme.CREAM))
        for corner in self._corners(frame):
            painter.drawRect(QRectF(corner.x() - HANDLE_SIZE / 2, corner.y() - HANDLE_SIZE / 2,
                                    HANDLE_SIZE, HANDLE_SIZE))
        painter.drawEllipse(handle, HANDLE_SIZE * 0.6, HANDLE_SIZE * 0.6)
