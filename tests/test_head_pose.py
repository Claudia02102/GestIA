"""P3-76: pose 3D de la cabeza a partir de los puntos rígidos (sin cámara)."""

import math
import random

import pytest

from gestia.calibration import HEAD_VERSION, AxisRange, Calibration, HeadCalibration
from gestia.face_model import PROCRUSTES_BASIS
from gestia.features import extract_features
from gestia.head_pose import head_pose
from gestia.profiles import Profile

WIDTH, HEIGHT = 640, 480
ASPECT = WIDTH / HEIGHT
FOCAL = 0.9 * WIDTH


def face(yaw_deg=0.0, pitch_deg=0.0, roll_deg=0.0, noise=0.0, mouth_open=0.0, seed=0):
    """Proyecta el modelo canónico girado, como lo vería una cámara a 55 cm."""
    rnd = random.Random(seed)  # noqa: S311  # ruido simulado, no criptografía
    yaw, pitch, roll = (math.radians(a) for a in (yaw_deg, pitch_deg, roll_deg))
    points = [(0.5, 0.5, 0.0)] * 478
    for index, x, y, z, _ in PROCRUSTES_BASIS:
        y1, z1 = (
            y * math.cos(pitch) - z * math.sin(pitch),
            y * math.sin(pitch) + z * math.cos(pitch),
        )
        x2, z2 = x * math.cos(yaw) + z1 * math.sin(yaw), -x * math.sin(yaw) + z1 * math.cos(yaw)
        x3, y3 = (
            x2 * math.cos(roll) - y1 * math.sin(roll),
            x2 * math.sin(roll) + y1 * math.cos(roll),
        )
        depth = 55.0 - z2
        u, v = WIDTH / 2 + FOCAL * x3 / depth, HEIGHT / 2 - FOCAL * y3 / depth
        points[index] = (
            u / WIDTH + rnd.gauss(0, noise),
            v / HEIGHT + rnd.gauss(0, noise),
            -z2 / WIDTH * FOCAL / depth + rnd.gauss(0, noise * 2),
        )
    # La mandíbula y los labios (no rígidos) se mueven al abrir la boca: no deben afectar.
    for lip in (13, 14, 152, 61, 291):
        points[lip] = (0.5, 0.75 + mouth_open, 0.0)
    return points


@pytest.mark.parametrize(
    ("yaw", "pitch"), [(0, 0), (15, 0), (-15, 0), (0, 15), (0, -15), (20, 10), (-10, -20)]
)
def test_mide_el_angulo_real_de_la_cabeza(yaw, pitch):
    measured_yaw, measured_pitch, _ = head_pose(face(yaw, pitch), ASPECT)
    assert math.degrees(measured_yaw) == pytest.approx(yaw, abs=1.5)
    assert math.degrees(measured_pitch) == pytest.approx(pitch, abs=2.0)


def test_mirar_abajo_cuesta_lo_mismo_que_mirar_a_un_lado():
    base = extract_features(face(), ASPECT)
    side = extract_features(face(yaw_deg=10), ASPECT)
    down = extract_features(face(pitch_deg=-10), ASPECT)
    assert abs(down.pitch - base.pitch) == pytest.approx(abs(side.yaw - base.yaw), rel=0.15)


def test_un_eje_no_se_cuela_en_el_otro():
    base = extract_features(face(), ASPECT)
    side = extract_features(face(yaw_deg=20), ASPECT)
    assert abs(side.pitch - base.pitch) < math.radians(1.5)


def test_abrir_la_boca_no_mueve_la_pose():
    closed = extract_features(face(), ASPECT)
    opened = extract_features(face(mouth_open=0.08), ASPECT)
    assert opened.yaw == pytest.approx(closed.yaw, abs=1e-9)
    assert opened.pitch == pytest.approx(closed.pitch, abs=1e-9)


def test_inclinar_la_cabeza_no_cambia_giro_ni_altura():
    tilted = head_pose(face(roll_deg=15), ASPECT)
    assert math.degrees(tilted[2]) == pytest.approx(15, abs=2)
    assert math.degrees(tilted[0]) == pytest.approx(0, abs=1.5)


def test_el_ruido_vertical_es_tan_bajo_como_el_horizontal():
    pitches = [extract_features(face(noise=0.0012, seed=s), ASPECT).pitch for s in range(200)]
    yaws = [extract_features(face(noise=0.0012, seed=s), ASPECT).yaw for s in range(200)]
    spread = lambda values: max(values) - min(values)  # noqa: E731
    assert spread(pitches) < spread(yaws) * 1.6
    assert spread(pitches) < math.radians(4)


def test_puntos_insuficientes():
    assert head_pose([(0.5, 0.5, 0.0)] * 10, ASPECT) is None
    assert head_pose([(0.5, 0.5, 0.0)] * 478, ASPECT) is None


# --- Calibraciones con la medida anterior ------------------------------------------------------


def calibration_dict(version):
    data = Calibration(
        HeadCalibration(AxisRange(0.5, 0.6, 0.4), AxisRange(0.55, 0.48, 0.62))
    ).to_dict()
    if version is None:
        data.pop("head_version")
    else:
        data["head_version"] = version
    return data


def test_una_calibracion_anterior_obliga_a_recalibrar():
    raw = Profile("p", "P").to_dict()
    raw["calibration"] = calibration_dict(None)
    assert Profile.from_dict(raw).calibration is None


def test_una_calibracion_actual_se_conserva():
    raw = Profile("p", "P").to_dict()
    raw["calibration"] = calibration_dict(HEAD_VERSION)
    assert Profile.from_dict(raw).calibration is not None


# --- De la cara al cursor ----------------------------------------------------------------------


def calibrated_head():
    """Calibración como la del asistente: reposo y extremos cómodos a ±20°."""
    neutral = extract_features(face(), ASPECT)
    left, right = (extract_features(face(yaw_deg=a), ASPECT).yaw for a in (-20, 20))
    up, down = (extract_features(face(pitch_deg=a), ASPECT).pitch for a in (20, -20))
    return HeadCalibration(AxisRange(neutral.yaw, left, right), AxisRange(neutral.pitch, up, down))


def cursor_after(head, yaw=0.0, pitch=0.0, frames=40, noise=0.0):
    from gestia.control import PointerController, PointerSettings, ScreenArea
    from tests.test_control import FakeMouse

    mouse = FakeMouse()
    ctrl = PointerController(mouse, ScreenArea(0, 0, 1921, 1081), PointerSettings())
    for i in range(frames):
        features = extract_features(face(yaw, pitch, noise=noise, seed=i), ASPECT)
        ctrl.update(head.to_pointer(features, 0.8), (), i * 33)
    return mouse


def test_mirar_abajo_mueve_el_cursor_tanto_como_mirar_a_un_lado():
    head = calibrated_head()
    side = cursor_after(head, yaw=8).position
    down = cursor_after(head, pitch=-8).position
    dx, dy = abs(side[0] - 960) / 960, abs(down[1] - 540) / 540
    assert dx > 0.2 and dy > 0.2  # ambos ejes responden con 8°
    assert dy == pytest.approx(dx, rel=0.35)


def test_con_unos_15_grados_se_llega_al_borde_de_abajo():
    head = calibrated_head()
    assert cursor_after(head, pitch=-15).position[1] >= 1075


def test_cabeza_quieta_con_ruido_real_no_mueve_el_cursor():
    head = calibrated_head()
    mouse = cursor_after(head, frames=90, noise=0.0012)
    first = mouse.of("move")[0]
    assert all(abs(m[1] - first[1]) < 30 and abs(m[2] - first[2]) < 30 for m in mouse.of("move"))
    assert len(mouse.of("move")) < 10  # casi siempre en reposo


def test_aunque_se_exagere_al_calibrar_el_borde_queda_a_un_giro_comodo():
    """P3-79: calibrar girando 40° no obliga a girar 20°: con ~8° se llega al borde."""
    neutral = extract_features(face(), ASPECT)
    left, right = (extract_features(face(yaw_deg=a), ASPECT).yaw for a in (-40, 40))
    up, down = (extract_features(face(pitch_deg=a), ASPECT).pitch for a in (30, -30))
    head = HeadCalibration(AxisRange(neutral.yaw, left, right), AxisRange(neutral.pitch, up, down))
    assert cursor_after(head, yaw=8).position[0] >= 1919
    assert cursor_after(head, pitch=-6).position[1] >= 1079


def test_con_poca_movilidad_se_conserva_su_propio_rango():
    from gestia.calibration import MAX_YAW_SPAN

    small = AxisRange(0.0, -0.1, 0.1)
    assert small.to_unit(0.08, 0.8, MAX_YAW_SPAN) == 1.0  # su extremo de 0,1 rad sigue valiendo
    wide = AxisRange(0.0, -0.7, 0.7)
    assert wide.to_unit(MAX_YAW_SPAN * 0.8, 0.8, MAX_YAW_SPAN) == 1.0  # el tope acorta el rango
