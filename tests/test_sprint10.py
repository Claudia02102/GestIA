"""Sprint 10: ícono (P3-72), cursor más natural (P3-73), guiños (P3-74), actualizaciones (P3-75)."""

import os
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from gestia import __version__  # noqa: E402
from gestia.app import app_icon_path  # noqa: E402
from gestia.control import (  # noqa: E402
    PointerController,
    PointerSettings,
    ScreenArea,
    apply_speed,
)
from gestia.features import FaceFeatures  # noqa: E402
from gestia.gestures import (  # noqa: E402
    DEFAULT_ACTIONS,
    GESTURES,
    GestureEngine,
    GestureId,
    SignalRange,
    default_gesture_settings,
)
from gestia.profiles import Profile  # noqa: E402
from gestia.updates import (  # noqa: E402
    CheckSchedule,
    UpdateError,
    UpdateInfo,
    check_latest,
    parse_version,
)
from tests.test_control import FakeMouse  # noqa: E402
from tests.test_feedback_ui import window  # noqa: E402, F401  # fixture

ROOT = Path(__file__).resolve().parents[1]
SCREEN = ScreenArea(0, 0, 1921, 1081)

# --- P3-72: ícono -----------------------------------------------------------------------------


def test_el_icono_esta_en_el_paquete_y_se_carga():
    from PySide6.QtGui import QIcon

    QApplication.instance() or QApplication([])
    assert app_icon_path().is_file()
    assert not QIcon(str(app_icon_path())).isNull()


def test_el_icono_se_incluye_al_instalar_y_en_el_ejecutable():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "assets/*.ico" in project["tool"]["setuptools"]["package-data"]["gestia"]
    assert '"gestia/assets"' in (ROOT / "packaging" / "gestia.spec").read_text(encoding="utf-8")


def test_la_version_del_paquete_coincide_con_pyproject():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert __version__ == project["project"]["version"]


# --- P3-73: cursor ----------------------------------------------------------------------------


def test_menos_giro_para_llegar_al_borde():
    settings = PointerSettings()
    # Con los valores nuevos basta ~75 % del rango útil (antes hacía falta el 100 %).
    x, _ = apply_speed((0.5 + 0.5 * 0.75, 0.5), settings.speed)
    assert x == pytest.approx(1.0)


def test_cerca_del_centro_va_mas_lento_para_apuntar():
    near, _ = apply_speed((0.52, 0.5), 1.0)
    far, _ = apply_speed((0.9, 0.5), 1.0)
    assert near - 0.5 < 0.02  # más lento que lineal cerca del centro
    assert far - 0.5 == pytest.approx(0.5 * 0.8**1.15)
    assert apply_speed((0.5, 0.5), 2.0) == (0.5, 0.5)
    # Simétrico a ambos lados.
    left, _ = apply_speed((0.3, 0.5), 1.4)
    right, _ = apply_speed((0.7, 0.5), 1.4)
    assert left == pytest.approx(1 - right)


def test_el_eje_vertical_rinde_mas():
    settings = PointerSettings()
    x, y = apply_speed((0.6, 0.6), settings.speed, settings.vertical_speed)
    assert y - 0.5 > x - 0.5 > 0


def controller(**values) -> tuple[PointerController, FakeMouse]:
    mouse = FakeMouse()
    return PointerController(mouse, SCREEN, PointerSettings(**values)), mouse


def test_quieto_no_tiembla_aunque_la_deteccion_vibre():
    ctrl, mouse = controller()
    for ts in range(0, 500, 33):
        ctrl.update((0.5, 0.5), (), ts)
    moves = len(mouse.of("move"))
    # Ruido típico de la detección con la cabeza quieta (± 0,4 % del rango).
    for i, ts in enumerate(range(500, 4000, 33)):
        noise = 0.004 if i % 2 else -0.004
        ctrl.update((0.5 + noise, 0.5 - noise), (), ts)
    assert len(mouse.of("move")) == moves


def test_al_moverse_sigue_a_la_cabeza_sin_saltos():
    ctrl, mouse = controller()
    for ts in range(0, 300, 33):
        ctrl.update((0.5, 0.5), (), ts)
    xs = []
    for i, ts in enumerate(range(300, 2400, 33)):
        ctrl.update((0.5 + 0.002 * i, 0.5), (), ts)  # movimiento lento y continuo
        xs.append(mouse.position[0])
    assert xs[-1] > 960 + 100  # llegó lejos
    steps = [b - a for a, b in zip(xs, xs[1:], strict=False)]
    assert min(steps) >= 0  # siempre en la misma dirección
    # Una vez en marcha no espera a superar la zona de reposo en cada cuadro.
    zone = PointerSettings().dead_zone_px
    assert sum(1 for step in steps[10:] if 0 < step < zone) > 5


def test_vuelve_al_reposo_tras_detenerse():
    ctrl, mouse = controller()
    for ts in range(0, 300, 33):
        ctrl.update((0.5, 0.5), (), ts)
    for i, ts in enumerate(range(300, 900, 33)):
        ctrl.update((0.5 + 0.005 * i, 0.5), (), ts)
    stop = (0.5 + 0.005 * 18, 0.5)
    for ts in range(900, 2500, 33):
        ctrl.update(stop, (), ts)
    moves = len(mouse.of("move"))
    for i, ts in enumerate(range(2500, 4000, 33)):
        noise = 0.003 if i % 2 else -0.003
        ctrl.update((stop[0] + noise, 0.5), (), ts)
    assert len(mouse.of("move")) == moves


def test_velocidad_vertical_se_valida():
    with pytest.raises(ValueError):
        PointerSettings(vertical_speed=5.0).validate()


# --- P3-74: guiños -----------------------------------------------------------------------------

NEUTRAL = FaceFeatures(0.5, 0.55, 0.3, 0.3, 0.05, 0.2, 0.4)
RANGES = {
    # Guiño izquierdo: el ojo izquierdo se cierra y eye_left - eye_right baja.
    GestureId.WINK_LEFT: SignalRange(0.0, -0.25),
    GestureId.WINK_RIGHT: SignalRange(0.0, -0.25),
    GestureId.BLINK: SignalRange(0.3, 0.05),
}


def engine() -> GestureEngine:
    eng = GestureEngine()
    settings = default_gesture_settings()
    eng.configure(settings, RANGES, DEFAULT_ACTIONS)
    return eng


def run(eng, features, start, duration, step=33):
    events = []
    for ts in range(start, start + duration, step):
        events += list(eng.update(features, ts).events)
    return events


def test_un_guino_natural_y_corto_hace_clic():
    eng = engine()
    run(eng, NEUTRAL, 0, 300)
    # Guiño de ~300 ms que no cierra el ojo del todo (el 55 % de lo calibrado).
    wink = FaceFeatures(0.5, 0.55, 0.3 - 0.25 * 0.55, 0.3, 0.05, 0.2, 0.4)
    events = run(eng, wink, 300, 400)
    assert [e.gesture for e in events] == [GestureId.WINK_LEFT]


def test_el_parpadeo_ya_no_le_quita_el_turno_al_guino():
    wink = FaceFeatures(0.5, 0.55, 0.02, 0.3, 0.05, 0.2, 0.4)  # ojo izquierdo cerrado del todo
    blink = GESTURES[GestureId.BLINK]
    assert RANGES[GestureId.BLINK].normalize(blink.signal(wink)) == 0.0
    eng = engine()
    run(eng, NEUTRAL, 0, 300)
    assert any(e.gesture is GestureId.WINK_LEFT for e in run(eng, wink, 300, 400))


def test_cerrar_los_dos_ojos_sigue_siendo_parpadeo_y_no_guino():
    eng = engine()
    run(eng, NEUTRAL, 0, 300)
    closed = FaceFeatures(0.5, 0.55, 0.04, 0.05, 0.05, 0.2, 0.4)
    events = run(eng, closed, 300, 1000)
    assert [e.gesture for e in events] == [GestureId.BLINK]


def test_valores_por_defecto_de_los_guinos():
    settings = default_gesture_settings()
    for wink in (GestureId.WINK_LEFT, GestureId.WINK_RIGHT):
        assert settings[wink].hold_ms == 300 and settings[wink].sensitivity == 6


# --- Migración de perfiles antiguos ----------------------------------------------------------


def old_profile(**pointer):
    raw = Profile("p", "P").to_dict()
    raw["schema_version"] = 8
    raw["pointer"].update({"speed": 1.0, "smoothing": 5, "dead_zone_px": 4, **pointer})
    raw["pointer"].pop("vertical_speed", None)
    for wink in ("wink_left", "wink_right"):
        raw["gestures"][wink].update({"hold_ms": 400, "sensitivity": 5})
    return raw


def test_un_perfil_con_los_valores_de_antes_recibe_los_nuevos():
    profile = Profile.from_dict(old_profile())
    assert profile.pointer.speed == 1.4 and profile.pointer.smoothing == 6
    assert profile.pointer.dead_zone_px == 20 and profile.pointer.vertical_speed == 1.1
    assert profile.gestures[GestureId.WINK_LEFT].hold_ms == 300
    assert profile.gestures[GestureId.WINK_RIGHT].sensitivity == 6


def test_lo_que_la_persona_ajusto_a_mano_se_respeta():
    raw = old_profile(speed=2.2, dead_zone_px=8)
    raw["gestures"]["wink_left"]["hold_ms"] = 600
    profile = Profile.from_dict(raw)
    assert profile.pointer.speed == 2.2 and profile.pointer.dead_zone_px == 8
    assert profile.gestures[GestureId.WINK_LEFT].hold_ms == 600


def test_la_migracion_no_toca_el_diccionario_original():
    raw = old_profile()
    Profile.from_dict(raw)
    assert raw["pointer"]["speed"] == 1.0


def test_un_perfil_del_sprint_10_sin_tocar_recibe_los_ajustes_finales():
    raw = Profile("p", "P").to_dict()
    raw["schema_version"] = 9
    raw["pointer"].update({"dead_zone_px": 10, "vertical_speed": 1.25})
    profile = Profile.from_dict(raw)
    assert profile.pointer.dead_zone_px == 20 and profile.pointer.vertical_speed == 1.1


def test_un_perfil_nuevo_no_se_migra():
    raw = Profile("p", "P").to_dict()
    raw["pointer"]["speed"] = 1.0  # elegido a mano en la versión nueva
    assert Profile.from_dict(raw).pointer.speed == 1.0


# --- P3-75: actualizaciones -------------------------------------------------------------------


def fake_release(tag="v0.9.1", url="https://github.com/Claudia02102/GestIA/releases/tag/v0.9.1"):
    def fetch(api):
        assert api.startswith("https://api.github.com/")
        return {"tag_name": tag, "html_url": url}

    return fetch


def test_detecta_una_version_nueva():
    info = check_latest(fake_release(), current="0.9.0")
    assert info.available and info.latest == "0.9.1"


@pytest.mark.parametrize("tag", ["v0.9.0", "v0.8.5", "0.9.0"])
def test_misma_version_o_anterior_no_es_actualizacion(tag):
    assert not check_latest(fake_release(tag), current="0.9.0").available


def test_compara_numeros_no_texto():
    assert parse_version("v0.10.0") > parse_version("0.9.9")
    assert UpdateInfo("0.9.0", "0.10.0", "").available


def test_sin_internet_da_un_mensaje_claro():
    def offline(url):
        raise OSError("sin red")

    with pytest.raises(UpdateError, match="conexión"):
        check_latest(offline, current="0.9.0")


@pytest.mark.parametrize("data", [{}, {"tag_name": "ultima"}, [], "texto"])
def test_respuesta_rara_del_servidor(data):
    with pytest.raises(UpdateError):
        check_latest(lambda url: data, current="0.9.0")


def test_comprueba_como_mucho_una_vez_al_dia(tmp_path):
    schedule = CheckSchedule(tmp_path / "actualizaciones.json")
    now = datetime(2026, 12, 1, 10, tzinfo=UTC)
    assert schedule.due(now)
    schedule.mark(now)
    assert not schedule.due(now + timedelta(hours=5))
    assert schedule.due(now + timedelta(days=1, minutes=1))
    assert schedule.due(now - timedelta(days=2))  # reloj atrasado: vuelve a comprobar


def wait_for(window, attempts=200):  # noqa: F811
    import time

    for _ in range(attempts):
        QApplication.processEvents()
        if not window._update_running:
            return
        time.sleep(0.01)
    raise AssertionError("la comprobación no terminó")


def test_boton_buscar_actualizaciones_avisa_si_hay_version_nueva(window, monkeypatch):  # noqa: F811
    window.update_fetch = fake_release("v99.0.0")
    asked = []
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: asked.append(a) or QMessageBox.StandardButton.No
    )
    window.update_button.click()
    wait_for(window)
    assert window.update_button.text() == "Actualizar a 99.0.0"
    assert asked  # ofreció abrir la web


def test_boton_sin_novedades_lo_dice(window, monkeypatch):  # noqa: F811
    window.update_fetch = fake_release(f"v{__version__}")
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    window.update_button.click()
    wait_for(window)
    assert shown and "última versión" in shown[0]


def test_en_desarrollo_no_comprueba_sola(window):  # noqa: F811
    assert window.update_info is None and not window._update_running


# --- P3-78: llegar a los bordes ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("head", "edge"),
    [
        ((1.0, 0.5), (1920, None)),
        ((0.0, 0.5), (0, None)),
        ((0.5, 0.0), (None, 0)),
        ((0.5, 1.0), (None, 1080)),
        ((0.0, 1.0), (0, 1080)),
        ((1.0, 0.0), (1920, 0)),
    ],
)
def test_el_cursor_llega_exacto_a_bordes_y_esquinas(head, edge):
    ctrl, mouse = controller()
    for ts in range(0, 300, 33):
        ctrl.update((0.5, 0.5), (), ts)
    for i, ts in enumerate(range(300, 1500, 33)):
        step = min(1.0, i / 15)
        ctrl.update((0.5 + (head[0] - 0.5) * step, 0.5 + (head[1] - 0.5) * step), (), ts)
    x, y = mouse.position
    if edge[0] is not None:
        assert x == edge[0]
    if edge[1] is not None:
        assert y == edge[1]


def test_no_hace_falta_girar_al_maximo_para_llegar_al_borde():
    ctrl, mouse = controller()
    for i, ts in enumerate(range(0, 1500, 33)):
        ctrl.update((0.5 + 0.375 * min(1.0, i / 15), 0.5), (), ts)  # 75 % del rango útil
    assert mouse.position[0] == 1920


def test_el_iman_solo_actua_muy_cerca_del_borde():
    from gestia.control import snap_to_edges

    assert snap_to_edges((0.01, 0.995)) == (0.0, 1.0)
    assert snap_to_edges((0.05, 0.9)) == (0.05, 0.9)


def test_girar_la_cabeza_no_hace_clic_aunque_un_ojo_parezca_cerrado():
    """P3-79: al girar, un ojo parece más cerrado; mientras la cabeza se mueve no hay guiño."""
    from dataclasses import replace

    eng = engine()
    run(eng, NEUTRAL, 0, 300)
    events = []
    for i, ts in enumerate(range(300, 900, 33)):
        turning = replace(NEUTRAL, yaw=0.02 * i, eye_left=0.3 - 0.25 * 0.6)  # 0,6 rad/s
        events += list(eng.update(turning, ts).events)
    assert events == []


def test_con_la_cabeza_quieta_el_guino_si_hace_clic_despues_de_moverse():
    from dataclasses import replace

    eng = engine()
    for i, ts in enumerate(range(0, 300, 33)):
        eng.update(replace(NEUTRAL, yaw=0.02 * i), ts)  # se movía
    still = replace(NEUTRAL, yaw=0.18, eye_left=0.3 - 0.25 * 0.6)
    events = run(eng, still, 300, 800)
    assert [e.gesture for e in events] == [GestureId.WINK_LEFT]
