"""Juegos para practicar el control con gestos (P3-71). Solo la lógica; la ventana está en
``ui_games.py``.

Los dos juegos se juegan con lo mismo que el resto del equipo: el cursor (la cabeza) y el clic
(el gesto que cada perfil tenga asignado al clic, por defecto el guiño). No leen la cámara: así
respetan el mapeo, la pausa y el filtro de gestos involuntarios de GestIA.

- **Pájaro saltarín**: cada clic hace subir al pájaro; hay que pasar entre los tubos.
- **Tiro al blanco**: aparecen dianas; se apunta con el cursor y se dispara con un clic.

El ritmo es lento por defecto: un clic con gesto llega con algo de retraso (el gesto debe
sostenerse un momento), así que los tiempos dejan margen para ello.
"""

from __future__ import annotations

import json
import logging
import math
import random
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

LOGGER = logging.getLogger(__name__)


class Speed(StrEnum):
    SLOW = "lento"
    NORMAL = "normal"
    FAST = "rapido"


SPEED_TEXT = {Speed.SLOW: "Lento", Speed.NORMAL: "Normal", Speed.FAST: "Rápido"}


class GameState(StrEnum):
    READY = "ready"  # esperando el primer clic
    PLAYING = "playing"
    OVER = "over"


# --- Pájaro saltarín -----------------------------------------------------------------------

# Mundo en unidades abstractas (la ventana lo escala): 160 de ancho por 100 de alto.
WORLD_W, WORLD_H = 160.0, 100.0
BIRD_X, BIRD_R = 40.0, 3.4
PIPE_W = 14.0
PIPE_SPACING = 72.0
GAP_MARGIN = 10.0  # el hueco nunca queda pegado al techo ni al suelo


@dataclass(frozen=True, slots=True)
class FlappyTuning:
    gravity: float  # unidades/s² hacia abajo
    flap: float  # velocidad hacia arriba tras un clic
    speed: float  # avance de los tubos, unidades/s
    gap: float  # alto del hueco entre tubos


FLAPPY_TUNING = {
    Speed.SLOW: FlappyTuning(gravity=55.0, flap=30.0, speed=16.0, gap=46.0),
    Speed.NORMAL: FlappyTuning(gravity=70.0, flap=34.0, speed=22.0, gap=40.0),
    Speed.FAST: FlappyTuning(gravity=85.0, flap=38.0, speed=30.0, gap=34.0),
}


@dataclass(slots=True)
class Pipe:
    x: float  # borde izquierdo
    gap_y: float  # centro del hueco
    passed: bool = False


class FlappyGame:
    """Física simple con paso de tiempo variable (``step(dt)``) y azar con semilla."""

    MAX_STEP = 0.05  # un cuadro lento no hace atravesar un tubo

    def __init__(self, speed: Speed = Speed.SLOW, seed: int | None = None) -> None:
        self.speed = speed
        self.tuning = FLAPPY_TUNING[speed]
        self._random = random.Random(seed)  # noqa: S311  # posiciones de un juego, no criptografía
        self.reset()

    def reset(self) -> None:
        self.state = GameState.READY
        self.bird_y = WORLD_H / 2
        self.velocity = 0.0
        self.score = 0
        self.pipes: list[Pipe] = []
        self._next_pipe_x = WORLD_W + 10

    def _new_gap(self) -> float:
        half = self.tuning.gap / 2
        return self._random.uniform(GAP_MARGIN + half, WORLD_H - GAP_MARGIN - half)

    def click(self) -> None:
        """Un clic: empieza, aletea o, tras perder, vuelve a la pantalla inicial."""
        if self.state is GameState.OVER:
            self.reset()
            return
        self.state = GameState.PLAYING
        self.velocity = -self.tuning.flap

    def step(self, dt: float) -> None:
        if self.state is not GameState.PLAYING:
            return
        remaining = max(0.0, dt)
        while remaining > 0 and self.state is GameState.PLAYING:
            delta = min(remaining, self.MAX_STEP)
            remaining -= delta
            self._advance(delta)

    def _advance(self, dt: float) -> None:
        t = self.tuning
        self.velocity += t.gravity * dt
        self.bird_y += self.velocity * dt
        for pipe in self.pipes:
            pipe.x -= t.speed * dt
            if not pipe.passed and pipe.x + PIPE_W < BIRD_X - BIRD_R:
                pipe.passed = True
                self.score += 1
        self.pipes = [pipe for pipe in self.pipes if pipe.x + PIPE_W > -1]
        self._next_pipe_x -= t.speed * dt
        if self._next_pipe_x <= WORLD_W:
            self.pipes.append(Pipe(self._next_pipe_x, self._new_gap()))
            self._next_pipe_x += PIPE_SPACING
        if self.bird_y - BIRD_R <= 0 or self.bird_y + BIRD_R >= WORLD_H or self._hits_pipe():
            self.state = GameState.OVER

    def _hits_pipe(self) -> bool:
        half = self.tuning.gap / 2
        for pipe in self.pipes:
            # El pájaro es un círculo; los tubos, dos rectángulos (arriba y abajo del hueco).
            if pipe.x - BIRD_R < BIRD_X < pipe.x + PIPE_W + BIRD_R and (
                self.bird_y - BIRD_R < pipe.gap_y - half or self.bird_y + BIRD_R > pipe.gap_y + half
            ):
                return True
        return False


# --- Tiro al blanco ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TargetTuning:
    radius: float  # fracción del lado corto del área
    life_ms: int  # cuánto dura cada diana
    max_targets: int  # dianas a la vez


TARGET_TUNING = {
    Speed.SLOW: TargetTuning(radius=0.09, life_ms=4500, max_targets=1),
    Speed.NORMAL: TargetTuning(radius=0.075, life_ms=3200, max_targets=2),
    Speed.FAST: TargetTuning(radius=0.06, life_ms=2200, max_targets=3),
}
TARGET_ROUND_MS = 60_000
SPAWN_GAP_MS = 350  # pausa entre una diana y la siguiente


@dataclass(slots=True)
class Target:
    x: float  # centro, en fracción del ancho (0–1)
    y: float  # centro, en fracción del alto (0–1)
    born_ms: int


@dataclass(slots=True)
class TargetGame:
    """Las coordenadas van de 0 a 1 en ambos ejes; la ventana las escala a píxeles."""

    speed: Speed = Speed.SLOW
    aspect: float = 16 / 9  # ancho / alto del área de juego
    seed: int | None = None
    state: GameState = GameState.READY
    hits: int = 0
    misses: int = 0
    escaped: int = 0
    targets: list[Target] = field(default_factory=list)
    started_ms: int = 0
    _last_spawn_ms: int = 0
    _random: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._random = random.Random(self.seed)  # noqa: S311  # ídem

    @property
    def tuning(self) -> TargetTuning:
        return TARGET_TUNING[self.speed]

    @property
    def score(self) -> int:
        return self.hits

    def radius_xy(self) -> tuple[float, float]:
        """Radio de la diana en fracción del ancho y del alto (es un círculo en pantalla)."""
        r = self.tuning.radius
        return (r / self.aspect, r) if self.aspect >= 1 else (r, r * self.aspect)

    def start(self, now_ms: int) -> None:
        self.state = GameState.PLAYING
        self.hits = self.misses = self.escaped = 0
        self.targets = []
        self.started_ms = now_ms
        self._last_spawn_ms = now_ms - SPAWN_GAP_MS
        self.update(now_ms)

    def time_left_ms(self, now_ms: int) -> int:
        if self.state is not GameState.PLAYING:
            return 0
        return max(0, TARGET_ROUND_MS - (now_ms - self.started_ms))

    def accuracy(self) -> float:
        shots = self.hits + self.misses
        return self.hits / shots if shots else 0.0

    def _spawn(self, now_ms: int) -> None:
        rx, ry = self.radius_xy()
        for _ in range(20):  # que no se monte sobre otra diana
            x = self._random.uniform(rx, 1 - rx)
            y = self._random.uniform(ry, 1 - ry)
            if all(math.hypot((x - t.x) / rx, (y - t.y) / ry) > 2.5 for t in self.targets):
                break
        self.targets.append(Target(x, y, now_ms))
        self._last_spawn_ms = now_ms

    def update(self, now_ms: int) -> None:
        if self.state is not GameState.PLAYING:
            return
        if self.time_left_ms(now_ms) <= 0:
            self.state = GameState.OVER
            self.targets = []
            return
        alive = [t for t in self.targets if now_ms - t.born_ms < self.tuning.life_ms]
        self.escaped += len(self.targets) - len(alive)
        self.targets = alive
        if (
            len(self.targets) < self.tuning.max_targets
            and now_ms - self._last_spawn_ms >= SPAWN_GAP_MS
        ):
            self._spawn(now_ms)

    def shoot(self, x: float, y: float, now_ms: int) -> bool | None:
        """Clic en (x, y) en fracción del área. None si no se está jugando."""
        if self.state is GameState.READY:
            self.start(now_ms)
            return None
        if self.state is GameState.OVER:
            self.state = GameState.READY
            return None
        self.update(now_ms)
        if self.state is not GameState.PLAYING:
            return None
        rx, ry = self.radius_xy()
        for target in self.targets:
            if math.hypot((x - target.x) / rx, (y - target.y) / ry) <= 1.0:
                self.targets.remove(target)
                self.hits += 1
                # La siguiente aparece enseguida: el ritmo lo marca quien juega.
                self._last_spawn_ms = now_ms - SPAWN_GAP_MS
                self.update(now_ms)
                return True
        self.misses += 1
        return False


# --- Gesto de juego (fruncir los labios) -----------------------------------------------------


class GameTrigger:
    """Dispara en cuanto el gesto supera su umbral, sin esperar el «sostener» del mapeo.

    En los juegos importa la rapidez: el pájaro debe subir al fruncir los labios, no 400 ms
    después. Para volver a disparar hay que relajar el gesto (histéresis) y respetar un intervalo
    mínimo, así un gesto sostenido no dispara en ráfaga.
    """

    RELEASE_RATIO = 0.6
    MIN_INTERVAL_MS = 220

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._armed = True
        self._last_ms: int | None = None

    def update(self, value: float | None, threshold: float, timestamp_ms: int) -> bool:
        if value is None:
            self._armed = True
            return False
        if value < threshold * self.RELEASE_RATIO:
            self._armed = True
            return False
        if value < threshold or not self._armed:
            return False
        if self._last_ms is not None and timestamp_ms - self._last_ms < self.MIN_INTERVAL_MS:
            return False
        self._armed = False
        self._last_ms = timestamp_ms
        return True


# --- Mejores puntajes ----------------------------------------------------------------------


class ScoreStore:
    """Mejor puntaje por juego y ritmo, en un JSON local (``juegos.json``)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._scores = self._load()

    def _load(self) -> dict[str, int]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            LOGGER.warning("Puntajes no válidos, se empieza de cero: %s", exc)
            return {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(k): v
            for k, v in raw.items()
            if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 1_000_000
        }

    @staticmethod
    def key(game: str, speed: Speed) -> str:
        return f"{game}:{speed}"

    def best(self, game: str, speed: Speed) -> int:
        return self._scores.get(self.key(game, speed), 0)

    def record(self, game: str, speed: Speed, score: int) -> bool:
        """Guarda el puntaje si es récord. Verdadero si lo es."""
        if score <= self.best(game, speed):
            return False
        self._scores[self.key(game, speed)] = int(score)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._scores, indent=2), encoding="utf-8")
        except OSError as exc:
            LOGGER.warning("No se pudo guardar el puntaje: %s", exc)
        return True
