"""Pose de la cabeza (P3-76): giro (yaw) e inclinación arriba/abajo (pitch) en radianes.

Se ajusta, por mínimos cuadrados ponderados (Kabsch/Procrustes), el modelo canónico de cara de
MediaPipe a los puntos rígidos detectados. Al promediar 33 puntos, la medida tiene mucho menos
ruido que las razones entre dos o tres puntos que se usaban antes (en una simulación con el
modelo 3D: ~6 veces menos en el eje vertical) y es lineal en grados en ambos ejes: mirar abajo
cuesta lo mismo que mirar a un lado.

Solo usa puntos rígidos (frente, nariz, ojos, pómulos): abrir la boca, guiñar o levantar las
cejas no mueven la pose ni, por tanto, el cursor.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from gestia.face_model import PROCRUSTES_BASIS

Point = tuple[float, float, float]

_INDICES = np.array([item[0] for item in PROCRUSTES_BASIS])
_MODEL = np.array([item[1:4] for item in PROCRUSTES_BASIS], dtype=float)
_WEIGHTS = np.array([item[4] for item in PROCRUSTES_BASIS], dtype=float)
_WEIGHTS = _WEIGHTS / _WEIGHTS.sum()
_MODEL_CENTERED = _MODEL - _WEIGHTS @ _MODEL


def head_pose(landmarks: Sequence[Point], aspect: float) -> tuple[float, float, float] | None:
    """(yaw, pitch, roll) en radianes; None si los puntos no permiten un ajuste fiable.

    ``aspect`` es ancho/alto del fotograma. MediaPipe da x e y normalizados por el ancho y el
    alto, y z en la escala de x: se pasa todo a la misma escala, con y hacia arriba y z hacia la
    cámara, como el modelo canónico.
    """
    if len(landmarks) <= int(_INDICES.max()) or aspect <= 0:
        return None
    raw = np.asarray([landmarks[i] for i in _INDICES], dtype=float)
    observed = np.column_stack((raw[:, 0] * aspect, -raw[:, 1], -raw[:, 2] * aspect))
    observed -= _WEIGHTS @ observed
    covariance = (_MODEL_CENTERED * _WEIGHTS[:, None]).T @ observed
    u, singular, vt = np.linalg.svd(covariance)
    if singular[1] < 1e-12:
        return None
    sign = 1.0 if np.linalg.det(vt.T @ u.T) >= 0 else -1.0
    rotation = vt.T @ np.diag([1.0, 1.0, sign]) @ u.T  # modelo → observado
    # Ángulos ZYX: R = Rz(roll) · Ry(yaw) · Rx(pitch).
    yaw = math.asin(max(-1.0, min(1.0, -rotation[2, 0])))
    pitch = math.atan2(rotation[2, 1], rotation[2, 2])
    roll = math.atan2(rotation[1, 0], rotation[0, 0])
    return yaw, pitch, roll
