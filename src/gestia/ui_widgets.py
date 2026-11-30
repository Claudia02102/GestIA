from __future__ import annotations

import sys

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QLabel, QVBoxLayout, QWidget

from gestia import theme
from gestia.calibration import CORNER_ZONE, CORNERS
from gestia.feedback import STATUS_COLOR, STATUS_TEXT, StatusKind


class PauseIndicator(QWidget):
    """Aviso flotante de pausa (P3-19): se ve sobre cualquier aplicación y no roba el foco."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet(
            "QWidget { background: #fde68a; border: 2px solid #ca8a04; border-radius: 10px; }"
            "QLabel { border: none; color: #713f12; }"
        )
        self.title = QLabel("⏸  Control en pausa")
        font = self.title.font()
        font.setPixelSize(20)
        font.setBold(True)
        self.title.setFont(font)
        self.hint = QLabel()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.addWidget(self.title, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.hint, alignment=Qt.AlignmentFlag.AlignCenter)

    def show_paused(self, hint: str) -> None:
        self.hint.setText(hint)
        self.adjustSize()
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(QPoint(area.x() + (area.width() - self.width()) // 2, area.y() + 12))
        self.show()


OVERLAY_FLAGS = (
    Qt.WindowType.Tool
    | Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.WindowDoesNotAcceptFocus
)


def _make_overlay(widget: QWidget) -> None:
    """Ventana que se ve sobre cualquier aplicación sin robar el foco ni los clics."""
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    # Sin esto una ventana de nivel superior ignora el borde de su hoja de estilo.
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)


class StatusIndicator(QWidget):
    """P3-44: estado siempre visible en una esquina y destello al reconocer un gesto."""

    FLASH_MS = 1200

    def __init__(self) -> None:
        super().__init__(None, OVERLAY_FLAGS)
        _make_overlay(self)
        self.status: StatusKind = StatusKind.STOPPED
        self.flashing = ""
        self.label = QLabel()
        font = self.label.font()
        font.setPixelSize(16)
        font.setBold(True)
        self.label.setFont(font)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.addWidget(self.label)
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._end_flash)
        self._render()

    def set_status(self, status: StatusKind) -> None:
        if status is not self.status:
            self.status = status
            self._render()

    def flash(self, text: str) -> None:
        """Señal visual de gesto reconocido; no depende de que el sonido esté activo."""
        self.flashing = text
        self._flash_timer.start(self.FLASH_MS)
        self._render()

    def _end_flash(self) -> None:
        self.flashing = ""
        self._render()

    def _render(self) -> None:
        color = STATUS_COLOR[self.status]
        if self.flashing:
            self.label.setText(f"✔  {self.flashing}")
            background, border, ink = color, color, "#ffffff"
        else:
            self.label.setText(f"●  {STATUS_TEXT[self.status]}")
            background, border, ink = "#ffffff", color, color
        self.setStyleSheet(
            f"QWidget {{ background: {background}; border: 2px solid {border}; "
            f"border-radius: 4px; }} QLabel {{ border: none; color: {ink}; }}"
        )
        self.adjustSize()
        self._place()

    def _place(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(QPoint(area.right() - self.width() - 16, area.bottom() - self.height() - 16))


class BreakReminder(QWidget):
    """P3-45: aviso de descanso que no interrumpe: no toma el foco y se cierra solo."""

    VISIBLE_MS = 20000

    def __init__(self) -> None:
        super().__init__(None, OVERLAY_FLAGS)
        _make_overlay(self)
        self.title = QLabel("Hora de descansar")
        font = self.title.font()
        font.setPixelSize(18)
        font.setBold(True)
        self.title.setFont(font)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setFixedWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addWidget(self.title)
        layout.addWidget(self.message)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_reminder(self, message: str) -> None:
        p = theme.current()
        self.setStyleSheet(
            f"QWidget {{ background: {p.surface}; border: 2px solid {p.accent}; "
            f"border-radius: 4px; }} QLabel {{ border: none; color: {p.text}; }}"
        )
        self.title.setStyleSheet(f"color: {p.accent_text};")
        self.message.setText(message)
        self.adjustSize()
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(QPoint(area.right() - self.width() - 16, area.y() + 16))
        self.show()
        self._hide_timer.start(self.VISIBLE_MS)


class ToggleSwitch(QAbstractButton):
    """Interruptor tipo píldora (modo oscuro); se usa con clic, Espacio o un gesto de clic."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self.setText(text)
        self.setFixedSize(46, 26)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(46, 26)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = self.isChecked()
        painter.setPen(QPen(QColor(p.accent if on else p.border), 1))
        painter.setBrush(QColor(p.accent if on else p.surface_alt))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        diameter = track.height() - 6
        x = track.right() - diameter - 3 if on else track.left() + 3
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.on_accent if on else p.text_muted))
        painter.drawEllipse(QRectF(x, track.top() + 3, diameter, diameter))
        if self.hasFocus():
            painter.setPen(QPen(QColor(p.accent), 1, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        painter.end()


def paint_face(painter: QPainter, box: QRectF, p: theme.Palette, glow: bool = False) -> None:
    """Dibuja la carita de GestIA como en la landing (logo de 256×256 escalado a ``box``).

    Círculo de superficie con anillo cian, marco de enfoque y cara en trazo cian.
    """
    painter.save()
    painter.translate(box.topLeft())
    k = box.width() / 256
    painter.scale(k, k)
    accent = QColor(p.accent)
    if glow:
        halo = QColor(accent)
        halo.setAlpha(70)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(128, 128), 128, 128)
    ring = QColor(accent)
    ring.setAlpha(110 if glow else 70)
    painter.setPen(QPen(ring, 3))
    painter.setBrush(QColor(p.surface))
    painter.drawEllipse(QPointF(128, 128), 124, 124)
    pen = QPen(accent, 11)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for points in (  # marco de enfoque de la cámara
        ((72, 100), (72, 84), (72, 72), (84, 72), (100, 72)),
        ((156, 72), (172, 72), (184, 72), (184, 84), (184, 100)),
        ((72, 156), (72, 172), (72, 184), (84, 184), (100, 184)),
        ((156, 184), (172, 184), (184, 184), (184, 172), (184, 156)),
    ):
        path = QPainterPath(QPointF(*points[0]))
        path.lineTo(QPointF(*points[1]))
        path.quadTo(QPointF(*points[2]), QPointF(*points[3]))
        path.lineTo(QPointF(*points[4]))
        painter.drawPath(path)
    smile = QPainterPath(QPointF(100, 136))
    smile.quadTo(QPointF(128, 166), QPointF(156, 136))
    painter.drawPath(smile)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(accent)
    painter.drawEllipse(QPointF(108, 106), 7.5, 7.5)
    painter.drawEllipse(QPointF(148, 106), 7.5, 7.5)
    painter.restore()


class LogoMark(QWidget):
    """Logo de GestIA como en la landing: la carita dentro del marco de enfoque."""

    def __init__(self, size: int = 34, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_face(painter, QRectF(self.rect()), theme.current())
        painter.end()


class PointerPreview(QWidget):
    """Pantalla en miniatura con el puntero virtual; no mueve el cursor del sistema."""

    def __init__(self, show_corners: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.show_corners = show_corners
        self.pointer: tuple[float, float] | None = None
        self.reached: frozenset[str] = frozenset()
        self.setMinimumSize(160, 100)

    def set_pointer(
        self, pointer: tuple[float, float] | None, reached: frozenset[str] = frozenset()
    ) -> None:
        self.pointer, self.reached = pointer, reached
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        width = min(area.width(), area.height() * 16 / 9)
        height = width * 9 / 16
        screen = QRectF(
            area.center().x() - width / 2, area.center().y() - height / 2, width, height
        )
        p = theme.current()
        painter.setPen(QPen(QColor(p.border), 2))
        painter.setBrush(QColor(p.preview))
        painter.drawRoundedRect(screen, 10, 10)
        if self.show_corners:
            size_x = max(screen.width() * CORNER_ZONE * 2, 18)
            size_y = max(screen.height() * CORNER_ZONE * 2, 18)
            origins = {
                "top_left": (screen.left(), screen.top()),
                "top_right": (screen.right() - size_x, screen.top()),
                "bottom_left": (screen.left(), screen.bottom() - size_y),
                "bottom_right": (screen.right() - size_x, screen.bottom() - size_y),
            }
            for name in CORNERS:
                x, y = origins[name]
                done = name in self.reached
                painter.setPen(QPen(QColor("#22c55e" if done else "#f59e0b"), 2))
                painter.setBrush(QColor("#166534" if done else "#78350f"))
                painter.drawRect(QRectF(x, y, size_x, size_y))
        if self.pointer is not None:
            x, y = self.pointer
            center = QPointF(screen.left() + x * screen.width(), screen.top() + y * screen.height())
            radius = max(min(screen.width(), screen.height()) * 0.03, 5)
            painter.setPen(QPen(QColor(theme.WHITE), 2))
            painter.setBrush(QColor(p.accent))
            painter.drawEllipse(center, radius, radius)
        else:
            painter.setPen(QColor("#9aa1a9"))
            painter.drawText(screen, Qt.AlignmentFlag.AlignCenter, "Sin puntero")
        painter.end()


class RestoreBubble(QWidget):
    """P3-70: ícono grande abajo a la izquierda mientras la ventana está minimizada.

    Se alcanza fácil con el puntero de la cabeza (esquina de la pantalla y tamaño grande) y un
    clic vuelve a abrir GestIA. Flota sobre todo y no quita el foco a la aplicación en uso.
    """

    SIZE = 132
    MARGIN = 16

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__(None, OVERLAY_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Abrir GestIA")
        self.setToolTip("Abrir GestIA")
        self.setAccessibleName("Abrir GestIA")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.SIZE, self.SIZE + 30)
        self.hovered = False
        self._native_done = False

    def show_bubble(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(QPoint(area.x() + self.MARGIN, area.bottom() - self.height() - self.MARGIN))
        self.show()
        self.raise_()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._native_done and sys.platform == "win32":
            self._native_done = True
            from gestia.ui_keyboard import _no_activate

            _no_activate(int(self.winId()))

    def enterEvent(self, event) -> None:  # noqa: N802
        self.hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = float(self.SIZE)
        # Siempre con la paleta oscura: se lee igual sobre cualquier escritorio.
        p = theme.DARK
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 70))
        painter.drawEllipse(QRectF(5, 8, side - 8, side - 8))
        # Halo al pasar el cursor: confirma que el clic caerá aquí.
        paint_face(painter, QRectF(2, 2, side - 4, side - 4), p, glow=self.hovered)
        # Rótulo bajo el ícono, con fondo para que se lea sobre cualquier escritorio.
        label = QRectF(0, side + 2, side, 26)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(6, 9, 19, 215))
        painter.drawRoundedRect(label, 8, 8)
        painter.setPen(QColor(theme.WHITE))
        font = painter.font()
        font.setPixelSize(15)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, "Abrir GestIA")
        painter.end()
