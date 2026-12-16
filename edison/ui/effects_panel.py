"""Effects panel: list of effects, generated settings, keyframes and live preview."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from edison.effects import VIDEO, Param, effects_of, get_effect
from edison.model.project import value_at
from edison.ui import icons, theme
from edison.ui.painting import rounded
from edison.ui.tool_panel import ToolPanel
from edison.ui.widgets import ComboBox, Slider
from edison.utils import format_time


class ParamEditor(QWidget):
    """Control generated from a :class:`Param` declaration: a slider or a list of choices."""

    changed = Signal()

    def __init__(self, param: Param, value, parent=None):
        super().__init__(parent)
        self._param = param
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if param.choices:
            self._combo = ComboBox()
            for choice, label in param.choices:
                self._combo.addItem(label, choice)
            self._combo.setCurrentIndex(max(0, self._combo.findData(value)))
            self._combo.currentIndexChanged.connect(self.changed)
            layout.addWidget(self._combo)
            return
        self._decimals = 0 if param.step >= 1 else len(f"{param.step:g}".split(".")[1])
        self._slider = Slider()
        self._slider.setRange(0, round((param.maximum - param.minimum) / param.step))
        self._slider.setValue(round((float(value) - param.minimum) / param.step))
        self._label = QLabel()
        self._label.setMinimumWidth(64)
        self._label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._slider.valueChanged.connect(self._on_slider)
        layout.addWidget(self._slider, 1)
        layout.addWidget(self._label)
        self._on_slider()

    def value(self):
        """Current value of the parameter."""
        if self._param.choices:
            return self._combo.currentData()
        value = self._param.minimum + self._slider.value() * self._param.step
        return round(value, self._decimals)

    def set_value(self, value: float) -> None:
        """Show a value without emitting ``changed`` (slider following an animation)."""
        self.blockSignals(True)
        self._slider.setValue(round((value - self._param.minimum) / self._param.step))
        self.blockSignals(False)

    def _on_slider(self) -> None:
        text = f"{self.value():.{self._decimals}f}".replace(".", ",")
        self._label.setText(f"{text}{self._param.suffix}")
        self.changed.emit()


class _KeyframeBar(QWidget):
    """Short timeline of the clip: the cursor and the keyframes of the effect. Click or drag to move."""

    seek_requested = Signal(float)  # seconds since the beginning of the clip

    def __init__(self, duration: float, parent=None):
        super().__init__(parent)
        self._duration = max(duration, 1e-3)
        self._position = 0.0
        self._times: list[float] = []
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Cliquez pour vous déplacer dans le clip")

    def set_state(self, position: float, times: list[float]) -> None:
        self._position, self._times = position, times
        self.update()

    def _x(self, time: float) -> float:
        return 8 + time / self._duration * (self.width() - 16)

    def _seek(self, event) -> None:
        time = (event.position().x() - 8) / max(1, self.width() - 16) * self._duration
        near = [t for t in self._times if abs(self._x(t) - event.position().x()) <= 6]  # easy to go on a keyframe
        self.seek_requested.emit(near[0] if near else time)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._seek(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._seek(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = self.height() / 2
        painter.fillPath(rounded(QRectF(8, middle - 2, self.width() - 16, 4), 2), QColor(theme.SURFACE_HOVER))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawRect(QRectF(self._x(self._position) - 1, 2, 2, self.height() - 4))
        painter.setBrush(QColor(theme.CREAM))
        for time in self._times:
            if 0 <= time <= self._duration:
                x = self._x(time)
                painter.drawPolygon(QPolygonF([QPointF(x, middle - 6), QPointF(x + 6, middle), QPointF(x, middle + 6),
                                               QPointF(x - 6, middle)]))


class EffectsPanel(ToolPanel):
    """Choose an effect and its settings; the render area shows the result while choosing.

    The diamond next to a setting of a video effect adds a keyframe at the cursor. From
    then on, moving the slider records its value at the cursor: the setting is animated.

    Parameters
    ----------
    player, project, played
        See :class:`ToolPanel`.
    kind : str
        ``VIDEO`` or ``AUDIO``: effects offered.
    subject : str
        What the effect will apply to (shown under the title).
    preview : callable
        ``preview(project_copy, effect_type, values, keyframes)`` applies the effect to a copy of the project.
    commit : callable
        ``commit(effect_type, values, keyframes)`` applies the effect for real (undoable).
    span : tuple of float
        ``(start, duration)`` of the clip on the timeline. The times of the keyframes are
        counted from its start.
    effect_type : str, optional
        Effect selected when the panel opens.
    applied : dict, optional
        Effects already applied, ``{effect_type: (values, keyframes)}``: choosing one of them
        shows its settings to modify them, it is not added twice.
    edit_mode : bool
        Change the settings of an applied effect: the list of effects is hidden.
    """

    def __init__(self, player, project, played, kind, subject, preview, commit, span,
                 effect_type=None, applied=None, edit_mode=False, parent=None):
        title = "Modifier l'effet" if edit_mode else "Effets vidéo" if kind == VIDEO else "Effets audio"
        super().__init__(player, project, played, title, "Appliquer", parent)
        self._preview_function = preview
        self._commit = commit
        self._applied = dict(applied or {})
        self._edit_mode = edit_mode
        self._effect_type = None  # no effect chosen yet
        self._start, self._duration = span
        self._editors: dict[str, ParamEditor] = {}
        self._diamonds: dict[str, QToolButton] = {}  # keyframe buttons of the parameters that can be animated
        self._static: dict = {}  # values of the settings without keyframe
        self._keyframes: dict[str, list[tuple[float, float]]] = {}

        subtitle = QLabel(subject)
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)

        self._list = QListWidget()
        self._list.setObjectName("EffectList")
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setIconSize(QSize(16, 16))
        for effect in effects_of(kind):
            if effect.type_id in self._applied:
                item = QListWidgetItem(icons.icon("sparkles", theme.ACCENT, 16), f"{effect.label}  (déjà appliqué)")
            else:
                item = QListWidgetItem(icons.icon("sparkles", size=16), effect.label)
            item.setToolTip(effect.description)
            item.setData(Qt.ItemDataRole.UserRole, effect.type_id)
            self._list.addItem(item)
        self._list.itemClicked.connect(self._on_effect_selected)
        self._list.itemActivated.connect(self._on_effect_selected)  # Enter key

        self._settings = QWidget()
        settings_layout = QVBoxLayout(self._settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        self._back_button = QPushButton("Tous les effets")
        self._back_button.setObjectName("Link")
        self._back_button.setIcon(icons.icon("chevron-left", theme.TEXT_MUTED, 16))
        self._back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_button.clicked.connect(self._show_list)
        self._back_button.setVisible(not edit_mode)
        self._effect_name = QLabel()
        self._effect_name.setObjectName("DialogTitle")
        self._description = QLabel()
        self._description.setObjectName("Muted")
        self._description.setWordWrap(True)
        self._form = QFormLayout()
        self._form.setSpacing(10)
        self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        settings_layout.addWidget(self._back_button, 0, Qt.AlignmentFlag.AlignLeft)
        settings_layout.addWidget(self._effect_name)
        settings_layout.addWidget(self._description)
        settings_layout.addLayout(self._form)
        settings_layout.addWidget(self._create_keyframe_panel())
        settings_layout.addStretch()

        self._pages = QStackedWidget()
        self._pages.addWidget(self._list)
        self._pages.addWidget(self._settings)
        self.content.addWidget(subtitle)
        self.content.addWidget(self._pages, 1)
        player.position_changed.connect(self._update_animation)

        if effect_type is not None:
            self._show_effect(effect_type)
        else:
            self._show_list()

    # ---------------------------------------------------------------- effect
    def _on_effect_selected(self, item) -> None:
        self._show_effect(item.data(Qt.ItemDataRole.UserRole))

    def _show_list(self) -> None:
        """Choose an effect; the render area shows the project without it."""
        self._effect_type = None
        self._diamonds = {}
        self._pages.setCurrentIndex(0)
        self.confirm_button.setVisible(False)
        self.update_preview()

    def _show_effect(self, effect_type: str) -> None:
        effect = get_effect(effect_type)
        self._effect_type = effect_type
        self._effect_name.setText(effect.label)
        already = effect_type in self._applied and not self._edit_mode
        self._description.setText(effect.description + ("\nDéjà appliqué : vous modifiez ses réglages." if already else ""))
        while self._form.rowCount():
            self._form.removeRow(0)
        self._editors, self._diamonds = {}, {}
        values, keyframes = self._applied.get(effect_type, ({}, {}))
        values = effect.values(values)
        self._keyframes = {name: list(points) for name, points in keyframes.items()}
        for param in effect.params:
            editor = ParamEditor(param, values[param.name])
            editor.changed.connect(lambda name=param.name: self._on_setting_changed(name))
            self._editors[param.name] = editor
            if effect.kind == VIDEO and param.can_animate:
                self._form.addRow(param.label, self._with_diamond(param.name, editor))
            else:
                self._form.addRow(param.label, editor)
        self._static = {name: editor.value() for name, editor in self._editors.items()}
        self._keyframe_panel.setVisible(bool(self._diamonds))
        self._update_animation()
        if not effect.params:
            note = QLabel("Cet effet n'a pas de réglage.")
            note.setObjectName("Muted")
            self._form.addRow(note)
        self._pages.setCurrentIndex(1)
        self.confirm_button.setVisible(True)
        self.update_preview()

    # ------------------------------------------------------------- keyframes
    def _create_keyframe_panel(self) -> QWidget:
        """Bar of the clip with the buttons going from one keyframe to the next."""
        self._keyframe_panel = QWidget()
        self._bar = _KeyframeBar(self._duration)
        self._bar.seek_requested.connect(self._go_to)
        self._time_label = QLabel()
        self._time_label.setObjectName("Muted")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        for icon, tooltip, direction in (("back", "Keyframe précédente", -1), ("forward", "Keyframe suivante", 1)):
            button = QToolButton()
            button.setIcon(icons.icon(icon, size=14))
            button.setToolTip(tooltip)
            button.clicked.connect(lambda _checked=False, d=direction: self._go_to_next(d))
            row.addWidget(button)
        row.addWidget(self._bar, 1)
        row.addWidget(self._time_label)
        hint = QLabel("Losange : ajoute ou retire une keyframe au curseur. Placez-en plusieurs avec des valeurs "
                      "différentes pour animer un réglage.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout = QVBoxLayout(self._keyframe_panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(hint)
        return self._keyframe_panel

    def _with_diamond(self, name: str, editor: ParamEditor) -> QWidget:
        button = QToolButton()
        button.setIconSize(QSize(16, 16))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self._toggle_keyframe(name))
        self._diamonds[name] = button
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(editor, 1)
        layout.addWidget(button)
        return row

    def _frame(self) -> float:
        return 1 / max(self._player.fps, 1)

    def _time(self) -> float:
        """Cursor, in seconds since the beginning of the clip."""
        return min(max(self._player.position - self._start, 0.0), self._duration)

    def _keyframe_here(self, name: str) -> tuple[float, float] | None:
        """Keyframe of a setting at the cursor (within half a frame)."""
        time = self._time()
        return next((point for point in self._keyframes.get(name, ()) if abs(point[0] - time) <= self._frame() / 2), None)

    def _set_keyframe(self, name: str, value: float) -> None:
        here = self._keyframe_here(name)
        points = [point for point in self._keyframes.get(name, ()) if point != here]
        self._keyframes[name] = sorted(points + [(here[0] if here else self._time(), value)])

    def _toggle_keyframe(self, name: str) -> None:
        self._player.pause()
        here = self._keyframe_here(name)
        if here is None:
            self._set_keyframe(name, self._editors[name].value())
        else:
            self._keyframes[name].remove(here)
            if not self._keyframes[name]:  # the last one: the setting is fixed again
                del self._keyframes[name]
                self._static[name] = self._editors[name].value()
        self._update_animation()
        self.schedule_preview()

    def _on_setting_changed(self, name: str) -> None:
        value = self._editors[name].value()
        if name in self._keyframes:
            self._player.pause()
            self._set_keyframe(name, value)
        else:
            self._static[name] = value
        self._update_animation()
        self.schedule_preview()

    def _keyframe_times(self) -> list[float]:
        return sorted({time for points in self._keyframes.values() for time, _ in points})

    def _go_to(self, time: float) -> None:
        """Move the cursor inside the clip (its last picture is just before its end)."""
        self._player.seek(self._start + min(max(time, 0.0), max(0.0, self._duration - self._frame() / 2)))

    def _go_to_next(self, direction: int) -> None:
        now, margin = self._time(), self._frame() / 2
        times = [time for time in self._keyframe_times()
                 if 0 <= time <= self._duration and (time - now) * direction > margin]
        if times:
            self._go_to(times[0] if direction > 0 else times[-1])

    def _update_animation(self, *_args) -> None:
        """Show the state at the cursor: value of the animated settings, diamonds and bar."""
        if not self._diamonds:
            return
        time = self._time()
        for name, button in self._diamonds.items():
            points, here = self._keyframes.get(name), self._keyframe_here(name)
            if points:
                self._editors[name].set_value(value_at(points, time))
            button.setIcon(icons.icon("keyframe-on" if here else "keyframe",
                                      theme.ACCENT if points else theme.TEXT_MUTED, 16))
            button.setToolTip("Retirer la keyframe" if here else "Ajouter une keyframe au curseur")
        self._bar.set_state(time, self._keyframe_times())
        self._time_label.setText(f"{format_time(time)} / {format_time(self._duration)}")

    # --------------------------------------------------------------- preview
    def build_preview(self, project) -> bool:
        if self._effect_type is None:
            return False
        self._preview_function(project, self._effect_type, self._static, self._keyframes)
        return True

    def commit(self) -> None:
        self._commit(self._effect_type, self._static, self._keyframes)

    def _close(self) -> None:
        super()._close()
        self._player.position_changed.disconnect(self._update_animation)
