"""Effects pop-up: list of effects, generated settings and live preview."""

import copy

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPixmap, QPolygonF, QShortcut
from PySide6.QtWidgets import (QDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from edison.config import ASSETS_DIR
from edison.effects import VIDEO, Param, effects_of, get_effect
from edison.model.project import value_at
from edison.ui import icons, theme
from edison.ui.painting import rounded
from edison.ui.widgets import ComboBox, Slider
from edison.utils import format_time

PREVIEW_DELAY_MS = 40  # groups the changes made while a slider is dragged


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


class EffectsDialog(QDialog):
    """Choose an effect and its settings; the render area shows the result while choosing.

    The diamond next to a setting of a video effect adds a keyframe at the cursor. From
    then on, moving the slider records its value at the cursor: the setting is animated.

    Parameters
    ----------
    parent : QWidget
        Parent window.
    player : Player
        Player showing the preview.
    project : Project
        Current project (never modified by the dialog).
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
        Effect selected when the dialog opens.
    values : dict, optional
        Initial settings of ``effect_type``.
    keyframes : dict, optional
        Initial keyframes of ``effect_type``.
    edit_mode : bool
        Change the settings of an applied effect: the list of effects is hidden.
    """

    def __init__(self, parent, player, project, kind, subject, preview, commit, span,
                 effect_type=None, values=None, keyframes=None, edit_mode=False):
        super().__init__(parent)
        self._player = player
        self._project = project
        self._preview_function = preview
        self._commit = commit
        self._initial_values = dict(values or {})
        self._initial_keyframes = dict(keyframes or {})
        self._initial_type = effect_type
        self._start, self._duration = span
        self._editors: dict[str, ParamEditor] = {}
        self._diamonds: dict[str, QToolButton] = {}  # keyframe buttons of the parameters that can be animated
        self._static: dict = {}  # values of the settings without keyframe
        self._keyframes: dict[str, list[tuple[float, float]]] = {}
        self._was_playing = player.playing
        self._preview_timer = QTimer(self, singleShot=True, interval=PREVIEW_DELAY_MS)
        self._preview_timer.timeout.connect(self._update_preview)
        self.setWindowTitle("Effets")
        self.setMinimumSize(640, 520)

        title = QLabel(("Effets vidéo" if kind == VIDEO else "Effets audio") if not edit_mode else "Modifier l'effet")
        title.setObjectName("DialogTitle")
        subtitle = QLabel(subject)
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)

        self._list = QListWidget()
        self._list.setObjectName("EffectList")
        self._list.setFixedWidth(200)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setIconSize(QSize(16, 16))
        for effect in effects_of(kind):
            item = QListWidgetItem(icons.icon("sparkles", size=16), effect.label)
            item.setData(Qt.ItemDataRole.UserRole, effect.type_id)
            self._list.addItem(item)
        self._list.currentItemChanged.connect(self._on_effect_selected)
        self._list.setVisible(not edit_mode)

        placeholder = QWidget()
        placeholder_layout = QVBoxLayout(placeholder)
        mascot = QLabel()
        mascot.setPixmap(QPixmap(str(ASSETS_DIR / "mascot_laptop.png")).scaledToHeight(
            90, Qt.TransformationMode.SmoothTransformation))
        mascot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel("Choisissez un effet dans la liste :\nl'aperçu s'affiche dans la zone de rendu.")
        hint.setObjectName("Muted")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addStretch()
        placeholder_layout.addWidget(mascot)
        placeholder_layout.addWidget(hint)
        placeholder_layout.addStretch()

        self._settings = QWidget()
        self._settings_layout = QVBoxLayout(self._settings)
        self._settings_layout.setContentsMargins(8, 0, 0, 0)
        self._effect_name = QLabel()
        self._effect_name.setObjectName("SectionTitle")
        self._description = QLabel()
        self._description.setObjectName("Muted")
        self._description.setWordWrap(True)
        self._form = QFormLayout()
        self._form.setSpacing(12)
        self._settings_layout.addWidget(self._effect_name)
        self._settings_layout.addWidget(self._description)
        self._settings_layout.addSpacing(8)
        self._settings_layout.addLayout(self._form)
        self._settings_layout.addStretch()
        self._settings_layout.addWidget(self._create_keyframe_panel())

        self._pages = QStackedWidget()
        self._pages.addWidget(placeholder)
        self._pages.addWidget(self._settings)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self._list)
        body.addWidget(self._pages, 1)

        self._play_button = QPushButton()
        self._play_button.clicked.connect(player.toggle)
        player.playing_changed.connect(self._update_play_button)
        player.position_changed.connect(self._update_animation)
        self._update_play_button(player.playing)
        self._close_button = QPushButton("Fermer")
        self._close_button.clicked.connect(self.reject)
        self._cancel_button = QPushButton("Annuler")
        self._cancel_button.clicked.connect(self.reject)
        self._apply_button = QPushButton("Appliquer")
        self._apply_button.setObjectName("Primary")
        self._apply_button.clicked.connect(self._apply)
        footer = QHBoxLayout()
        footer.addWidget(self._play_button)
        footer.addStretch()
        for button in (self._close_button, self._cancel_button, self._apply_button):
            footer.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addLayout(body, 1)
        layout.addLayout(footer)
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, player.toggle)

        self._show_buttons(selected=False)
        if effect_type is not None:
            match = [self._list.item(i) for i in range(self._list.count())
                     if self._list.item(i).data(Qt.ItemDataRole.UserRole) == effect_type]
            if match:
                self._list.setCurrentItem(match[0])
            else:  # edit mode: the effect is not in the list
                self._show_effect(effect_type)

    # ---------------------------------------------------------------- effect
    def _on_effect_selected(self, item, _previous=None) -> None:
        if item is not None:
            self._show_effect(item.data(Qt.ItemDataRole.UserRole))

    def _show_effect(self, effect_type: str) -> None:
        effect = get_effect(effect_type)
        self._effect_type = effect_type
        self._effect_name.setText(effect.label)
        self._description.setText(effect.description)
        while self._form.rowCount():
            self._form.removeRow(0)
        self._editors, self._diamonds = {}, {}
        initial = effect_type == self._initial_type
        values = effect.values(self._initial_values if initial else {})
        self._keyframes = {name: list(points) for name, points in self._initial_keyframes.items()} if initial else {}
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
        self._show_buttons(selected=True)
        self._update_preview()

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
        self._preview_timer.start()

    def _on_setting_changed(self, name: str) -> None:
        value = self._editors[name].value()
        if name in self._keyframes:
            self._player.pause()
            self._set_keyframe(name, value)
        else:
            self._static[name] = value
        self._update_animation()
        self._preview_timer.start()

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

    def _show_buttons(self, selected: bool) -> None:
        self._close_button.setVisible(not selected)
        self._cancel_button.setVisible(selected)
        self._apply_button.setVisible(selected)

    def _update_preview(self) -> None:
        preview = copy.deepcopy(self._project)
        self._preview_function(preview, self._effect_type, self._static, self._keyframes)
        self._player.set_preview(preview)

    def _update_play_button(self, playing: bool) -> None:
        self._play_button.setIcon(icons.icon("pause" if playing else "play", size=16))
        self._play_button.setText("Pause" if playing else "Lire l'aperçu")

    # --------------------------------------------------------------- closing
    def _apply(self) -> None:
        self._close_preview()
        self._commit(self._effect_type, self._static, self._keyframes)
        self.accept()

    def reject(self) -> None:
        self._close_preview()
        super().reject()

    def _close_preview(self) -> None:
        self._preview_timer.stop()
        if self._player.playing and not self._was_playing:
            self._player.pause()
        self._player.set_preview(None)
        self._player.playing_changed.disconnect(self._update_play_button)
        self._player.position_changed.disconnect(self._update_animation)

    @classmethod
    def run(cls, parent, *args, **kwargs) -> None:
        """Open the dialog over the Import/Export area, so that the render area stays visible."""
        dialog = cls(parent, *args, **kwargs)
        dialog.adjustSize()
        dialog.move(parent.window().mapToGlobal(QPoint(24, 90)))
        dialog.exec()
