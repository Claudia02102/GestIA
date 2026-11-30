"""Pestaña «Juegos» y ventana de juego (P3-71). La lógica está en ``games.py``.

Los juegos responden a clics normales del ratón (y a la barra espaciadora, para quien asiste):
con el control de GestIA activo, el clic lo hace el gesto asignado al clic en el perfil.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gestia import theme
from gestia.games import (
    BIRD_R,
    BIRD_X,
    PIPE_W,
    SPEED_TEXT,
    WORLD_H,
    WORLD_W,
    FlappyGame,
    GameState,
    ScoreStore,
    Speed,
    TargetGame,
)

FRAME_MS = 16
FLAPPY, TARGETS = "pajaro", "tiro"
GAME_TITLES = {FLAPPY: "Pájaro saltarín", TARGETS: "Tiro al blanco"}
GAME_HELP = {
    FLAPPY: "Frunce los labios (o haz clic) para que el pájaro suba y pase entre los tubos.",
    TARGETS: "Apunta a las dianas con la cabeza y dispara frunciendo los labios (o con un clic). "
    "Tienes 60 s.",
}
SKY, GROUND, PIPE, PIPE_EDGE = "#bfe3f5", "#e8d9b0", "#4caf50", "#2e7d32"
BIRD = "#ff6a2b"  # naranja: se distingue bien sobre el cielo celeste del juego


def _now_ms() -> int:
    return int(time.monotonic() * 1000)


def _big_font(size: int, bold: bool = True) -> QFont:
    font = QFont()
    font.setPixelSize(size)
    font.setBold(bold)
    return font


class GameCanvas(QWidget):
    """Base: temporizador de cuadros, clic con el ratón o la barra espaciadora."""

    finished = Signal(int)  # puntaje final de una partida

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(640, 400)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.timer = QTimer(self)
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self.tick)
        self._last_ms = _now_ms()

    def start(self) -> None:
        self._last_ms = _now_ms()
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()

    def tick(self) -> None:
        now = _now_ms()
        dt, self._last_ms = (now - self._last_ms) / 1000.0, now
        self.advance(dt, now)
        self.update()

    def advance(self, dt: float, now_ms: int) -> None:
        raise NotImplementedError

    def press(self, x: float, y: float) -> None:
        raise NotImplementedError

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            pos = event.position()
            self.press(pos.x() / max(1, self.width()), pos.y() / max(1, self.height()))
            self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        # Un doble clic (abrir la boca) cuenta como dos pulsaciones.
        self.mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            pos = self.mapFromGlobal(self.cursor().pos())
            self.press(pos.x() / max(1, self.width()), pos.y() / max(1, self.height()))
            self.update()
        else:
            super().keyPressEvent(event)

    def _banner(self, painter: QPainter, title: str, subtitle: str) -> None:
        box = QRectF(self.width() * 0.15, self.height() * 0.3, self.width() * 0.7, 150)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 225))
        painter.drawRoundedRect(box, 18, 18)
        painter.setPen(QColor("#13171c"))
        painter.setFont(_big_font(30))
        painter.drawText(box.adjusted(0, 18, 0, -70), Qt.AlignmentFlag.AlignCenter, title)
        painter.setFont(_big_font(18, bold=False))
        painter.drawText(box.adjusted(20, 80, -20, -10), Qt.AlignmentFlag.AlignCenter, subtitle)


class FlappyCanvas(GameCanvas):
    def __init__(self, speed: Speed, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.game = FlappyGame(speed)
        self._reported = False

    def advance(self, dt: float, now_ms: int) -> None:
        self.game.step(dt)
        if self.game.state is GameState.OVER and not self._reported:
            self._reported = True
            self.finished.emit(self.game.score)

    def press(self, x: float, y: float) -> None:
        was_over = self.game.state is GameState.OVER
        self.game.click()
        if was_over:
            self._reported = False

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        sx, sy = self.width() / WORLD_W, self.height() / WORLD_H
        painter.fillRect(self.rect(), QColor(SKY))
        half = self.game.tuning.gap / 2
        painter.setPen(QPen(QColor(PIPE_EDGE), 3))
        painter.setBrush(QColor(PIPE))
        for pipe in self.game.pipes:
            x, w = pipe.x * sx, PIPE_W * sx
            painter.drawRect(QRectF(x, -4, w, (pipe.gap_y - half) * sy + 4))
            bottom = (pipe.gap_y + half) * sy
            painter.drawRect(QRectF(x, bottom, w, self.height() - bottom + 4))
        # Pájaro: círculo naranja de GestIA con ojo y pico.
        cx, cy, r = BIRD_X * sx, self.game.bird_y * sy, BIRD_R * min(sx, sy) * 1.15
        tilt = max(-25.0, min(60.0, self.game.velocity * 1.2))
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(tilt)
        painter.setPen(QPen(QColor("#9a3412"), 2))
        painter.setBrush(QColor(BIRD))
        painter.drawEllipse(QPointF(0, 0), r, r)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QPointF(r * 0.35, -r * 0.3), r * 0.32, r * 0.32)
        painter.setBrush(QColor("#13171c"))
        painter.drawEllipse(QPointF(r * 0.45, -r * 0.3), r * 0.13, r * 0.13)
        painter.setBrush(QColor("#facc15"))
        painter.drawPolygon(
            [QPointF(r * 0.8, 0), QPointF(r * 1.45, r * 0.15), QPointF(r * 0.8, r * 0.35)]
        )
        painter.restore()
        painter.setPen(QColor("#13171c"))
        painter.setFont(_big_font(44))
        painter.drawText(
            QRectF(0, 12, self.width(), 60), Qt.AlignmentFlag.AlignHCenter, str(self.game.score)
        )
        if self.game.state is GameState.READY:
            self._banner(painter, "Pájaro saltarín", "Frunce los labios para empezar")
        elif self.game.state is GameState.OVER:
            self._banner(
                painter,
                f"¡Chocaste! Puntaje: {self.game.score}",
                "Frunce los labios para volver a jugar",
            )
        painter.end()


class TargetCanvas(GameCanvas):
    def __init__(self, speed: Speed, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.game = TargetGame(speed)
        self._reported = False
        self.flash: tuple[float, float, bool, int] | None = None  # x, y, acierto, cuándo

    def resizeEvent(self, event) -> None:  # noqa: N802
        self.game.aspect = self.width() / max(1, self.height())
        super().resizeEvent(event)

    def advance(self, dt: float, now_ms: int) -> None:
        self.game.update(now_ms)
        if self.game.state is GameState.OVER and not self._reported:
            self._reported = True
            self.finished.emit(self.game.score)

    def press(self, x: float, y: float) -> None:
        now = _now_ms()
        if self.game.state is GameState.OVER:
            self._reported = False
        result = self.game.shoot(x, y, now)
        if result is not None:
            self.flash = (x, y, result, now)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#1e293b"))
        now = _now_ms()
        rx, ry = self.game.radius_xy()
        life = self.game.tuning.life_ms
        for target in self.game.targets:
            center = QPointF(target.x * w, target.y * h)
            radius = rx * w
            # El anillo exterior se va cerrando: indica cuánto le queda a la diana.
            left = max(0.0, 1 - (now - target.born_ms) / life)
            for ring, color in (
                (1.0, "#ffffff"),
                (0.7, "#ef4444"),
                (0.4, "#ffffff"),
                (0.15, "#ef4444"),
            ):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                painter.drawEllipse(center, radius * ring, radius * ring)
            painter.setPen(QPen(QColor(theme.CYAN), 5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(
                QRectF(
                    center.x() - radius - 8,
                    center.y() - radius - 8,
                    2 * radius + 16,
                    2 * radius + 16,
                ),
                90 * 16,
                int(360 * 16 * left),
            )
        if self.flash and now - self.flash[3] < 350:
            x, y, hit, _ = self.flash
            painter.setPen(QPen(QColor("#22c55e" if hit else "#f87171"), 4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(x * w, y * h), 18, 18)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(_big_font(26))
        seconds = self.game.time_left_ms(now) // 1000
        painter.drawText(
            QRectF(20, 12, w - 40, 40),
            Qt.AlignmentFlag.AlignLeft,
            f"Aciertos: {self.game.hits}   Fallos: {self.game.misses}",
        )
        painter.drawText(QRectF(20, 12, w - 40, 40), Qt.AlignmentFlag.AlignRight, f"{seconds} s")
        if self.game.state is GameState.READY:
            self._banner(painter, "Tiro al blanco", "Frunce los labios para empezar")
        elif self.game.state is GameState.OVER:
            accuracy = round(self.game.accuracy() * 100)
            self._banner(
                painter,
                f"¡Tiempo! Aciertos: {self.game.hits}",
                f"Puntería: {accuracy} %. Frunce los labios para volver a jugar.",
            )
        painter.end()


class GameWindow(QDialog):
    """Ventana grande con el juego, el récord y un botón «Salir» fácil de alcanzar."""

    def __init__(self, game: str, speed: Speed, store: ScoreStore, parent=None) -> None:
        super().__init__(parent)
        self.game_id, self.speed, self.store = game, speed, store
        self.setWindowTitle(f"GestIA — {GAME_TITLES[game]}")
        self.setStyleSheet(theme.stylesheet(theme.current()))
        self.canvas: GameCanvas = FlappyCanvas(speed) if game == FLAPPY else TargetCanvas(speed)
        self.canvas.finished.connect(self._finished)
        self.best_label = QLabel()
        self.best_label.setFont(_big_font(18))
        help_label = QLabel(GAME_HELP[game])
        help_label.setWordWrap(True)
        exit_button = QPushButton("Salir del juego")
        exit_button.setMinimumSize(200, 56)
        exit_button.setFont(_big_font(18))
        exit_button.clicked.connect(self.close)
        top = QHBoxLayout()
        top.addWidget(help_label, 1)
        top.addWidget(self.best_label)
        top.addWidget(exit_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.addLayout(top)
        layout.addWidget(self.canvas, 1)
        self._show_best()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.resize(int(area.width() * 0.85), int(area.height() * 0.85))
            self.move(
                area.x() + (area.width() - self.width()) // 2,
                area.y() + (area.height() - self.height()) // 2,
            )

    def gesture_press(self) -> None:
        """P3-77: fruncir los labios = pulsar en el juego, donde esté el cursor."""
        from PySide6.QtGui import QCursor

        canvas = self.canvas
        pos = canvas.mapFromGlobal(QCursor.pos())
        x = min(max(pos.x() / max(1, canvas.width()), 0.0), 1.0)
        y = min(max(pos.y() / max(1, canvas.height()), 0.0), 1.0)
        canvas.press(x, y)
        canvas.update()

    def _show_best(self) -> None:
        best = self.store.best(self.game_id, self.speed)
        self.best_label.setText(f"Récord ({SPEED_TEXT[self.speed]}): {best}")

    def _finished(self, score: int) -> None:
        self.store.record(self.game_id, self.speed, score)
        self._show_best()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.canvas.start()
        self.canvas.setFocus()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.canvas.stop()
        super().closeEvent(event)


class GamesPage(QWidget):
    """Contenido de la pestaña «Juegos»: una tarjeta por juego con su botón «Jugar»."""

    def __init__(self, store: ScoreStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.window: GameWindow | None = None
        self.speed = QComboBox()
        for speed in Speed:
            self.speed.addItem(SPEED_TEXT[speed], str(speed))
        self.speed.setMinimumHeight(36)
        self.play_buttons: dict[str, QPushButton] = {}
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Ritmo:"))
        row.addWidget(self.speed)
        row.addStretch(1)
        layout.addLayout(row)
        for game in (FLAPPY, TARGETS):
            card = QFrame()
            card.setObjectName("card")
            box = QVBoxLayout(card)
            title = QLabel(f"<b>{GAME_TITLES[game]}</b>")
            title.setFont(_big_font(16))
            text = QLabel(GAME_HELP[game])
            text.setWordWrap(True)
            button = QPushButton(f"Jugar a {GAME_TITLES[game]}")
            button.setProperty("primary", True)
            button.setMinimumHeight(48)
            button.clicked.connect(lambda _=False, g=game: self.open_game(g))
            box.addWidget(title)
            box.addWidget(text)
            box.addWidget(button)
            layout.addWidget(card)
            self.play_buttons[game] = button
        note = QLabel(
            "Se juega frunciendo los labios: el pájaro sube y en el tiro al blanco disparas donde "
            "esté el cursor. Mientras juegas, fruncir los labios no hace su acción de siempre. "
            "También funciona el clic (guiño). Activa «Controlar el cursor del sistema» y calibra "
            "«Fruncir los labios» para jugar con gestos."
        )
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)
        layout.addStretch(1)

    @property
    def playing(self) -> GameWindow | None:
        """La ventana de juego abierta, si la hay."""
        return self.window if self.window is not None and self.window.isVisible() else None

    def open_game(self, game: str) -> GameWindow:
        if self.window is not None:
            self.window.close()
        speed = Speed(self.speed.currentData())
        self.window = GameWindow(game, speed, self.store, self)
        self.window.show()
        self.window.raise_()
        return self.window
