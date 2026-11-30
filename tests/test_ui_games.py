"""P3-70 (ícono flotante al minimizar) y P3-71 (pestaña de juegos) en la ventana principal."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from gestia.games import GameState, ScoreStore, Speed  # noqa: E402
from gestia.ui_games import FLAPPY, TARGETS, FlappyCanvas, GamesPage, TargetCanvas  # noqa: E402
from tests.test_feedback_ui import window  # noqa: E402, F401  # fixture


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def click(widget, x, y):
    for kind in (QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseButtonRelease):
        event = QMouseEvent(
            kind,
            QPointF(x, y),
            widget.mapToGlobal(QPointF(x, y)),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(widget, event)


# --- P3-70: ícono flotante --------------------------------------------------------------------


def test_al_minimizar_aparece_el_icono_y_al_restaurar_desaparece(window):  # noqa: F811
    window.show()
    window.setWindowState(Qt.WindowState.WindowMinimized)
    window._window_state_changed()
    bubble = window.restore_bubble
    assert bubble.isVisible()
    area = (bubble.screen() or QApplication.primaryScreen()).availableGeometry()
    # Abajo a la izquierda y grande.
    assert bubble.x() <= area.x() + 20 and bubble.geometry().bottom() >= area.bottom() - 40
    assert bubble.width() >= 120
    click(bubble, bubble.width() / 2, bubble.height() / 2)
    assert not bubble.isVisible()
    assert not window.isMinimized()


def test_restaurar_por_otra_via_oculta_el_icono(window):  # noqa: F811
    window.show()
    window.setWindowState(Qt.WindowState.WindowMinimized)
    window._window_state_changed()
    window.setWindowState(Qt.WindowState.WindowNoState)
    window._window_state_changed()
    assert not window.restore_bubble.isVisible()


def test_cerrar_la_ventana_cierra_el_icono(window):  # noqa: F811
    window.setWindowState(Qt.WindowState.WindowMinimized)
    window._window_state_changed()
    window.close()
    assert not window.restore_bubble.isVisible()


# --- P3-71: juegos ----------------------------------------------------------------------------


def test_la_ventana_principal_tiene_la_pestana_juegos(window):  # noqa: F811
    tabs = [window.panel.tabText(i) for i in range(window.panel.count())]
    assert "Juegos" in tabs and tabs[-1] == "Eventos"


def test_jugar_abre_la_ventana_del_juego_con_el_ritmo_elegido(app, tmp_path):
    page = GamesPage(ScoreStore(tmp_path / "juegos.json"))
    page.speed.setCurrentIndex(page.speed.findData(str(Speed.FAST)))
    page.play_buttons[FLAPPY].click()
    assert page.window is not None and page.window.isVisible()
    assert isinstance(page.window.canvas, FlappyCanvas)
    assert page.window.canvas.game.speed is Speed.FAST
    page.play_buttons[TARGETS].click()  # abrir otro cierra el anterior
    assert isinstance(page.window.canvas, TargetCanvas)
    page.window.close()


def test_un_clic_hace_volar_al_pajaro(app):
    canvas = FlappyCanvas(Speed.SLOW)
    canvas.resize(800, 500)
    click(canvas, 400, 250)
    assert canvas.game.state is GameState.PLAYING and canvas.game.velocity < 0


def test_la_barra_espaciadora_tambien_sirve(app):
    from PySide6.QtGui import QKeyEvent

    canvas = FlappyCanvas(Speed.SLOW)
    canvas.resize(800, 500)
    QApplication.sendEvent(
        canvas,
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier),
    )
    assert canvas.game.state is GameState.PLAYING


def test_disparar_sobre_la_diana_es_acierto(app):
    canvas = TargetCanvas(Speed.SLOW)
    canvas.resize(800, 800)
    canvas.game.aspect = 1.0
    click(canvas, 400, 400)  # empieza la ronda
    target = canvas.game.targets[0]
    click(canvas, target.x * 800, target.y * 800)
    assert canvas.game.hits == 1


def test_el_record_se_guarda_al_terminar(app, tmp_path):
    store = ScoreStore(tmp_path / "juegos.json")
    page = GamesPage(store)
    game_window = page.open_game(FLAPPY)
    game_window.canvas.game.score = 4
    game_window.canvas.game.state = GameState.OVER
    game_window.canvas.advance(0.0, 0)
    assert store.best(FLAPPY, Speed.SLOW) == 4
    assert "4" in game_window.best_label.text()
    game_window.close()


def test_se_dibujan_sin_errores(app):
    for canvas in (FlappyCanvas(Speed.SLOW), TargetCanvas(Speed.SLOW)):
        canvas.resize(800, 500)
        canvas.grab()
        click(canvas, 400, 250)
        canvas.tick()
        canvas.grab()


# --- P3-77: jugar frunciendo los labios -------------------------------------------------------


def test_el_disparador_responde_al_instante_y_no_en_rafaga():
    from gestia.games import GameTrigger

    trigger = GameTrigger()
    assert trigger.update(0.2, 0.5, 0) is False
    assert trigger.update(0.6, 0.5, 33) is True  # sin esperar el «sostener»
    assert trigger.update(0.9, 0.5, 66) is False  # sostenido no repite
    assert trigger.update(0.1, 0.5, 99) is False  # relajado: se rearma
    assert trigger.update(0.7, 0.5, 132) is False  # demasiado pronto (intervalo mínimo)
    assert trigger.update(0.1, 0.5, 300) is False
    assert trigger.update(0.7, 0.5, 400) is True


def pucker_packet(window, value, events=()):  # noqa: F811
    from gestia.domain import DisplayPacket, FaceResult, PerformanceSnapshot, TrackingState
    from gestia.gestures import GestureFrame, GestureId
    from tests.test_feedback_ui import FRAME, NEUTRAL

    window.clock.now += 0.033
    ts = int(window.clock.now * 1000)
    window._show_packet(
        DisplayPacket(
            FRAME,
            FaceResult(ts, ((0.5, 0.5, 0.0),) * 478, 5.0),
            TrackingState.TRACKING,
            PerformanceSnapshot(30, 30, 5, 0, 0),
            NEUTRAL,
            GestureFrame({GestureId.PUCKER: value}, tuple(events)),
        )
    )


@pytest.fixture
def playing(window, monkeypatch):  # noqa: F811
    from gestia.control import ControlMode, ControlStatus
    from gestia.gestures import GestureId, SignalRange

    window.profile.calibration.gestures[GestureId.PUCKER] = SignalRange(0.4, 0.3)
    executed = []

    def update(pointer, events, timestamp_ms, hold_position=False):
        executed.extend(events)
        return ControlStatus(ControlMode.NORMAL)

    monkeypatch.setattr(window.controller, "update", update)
    window.executed = executed
    game = window.games.open_game(FLAPPY)
    yield window, game
    game.close()


def test_fruncir_los_labios_hace_saltar_al_pajaro(playing):
    main, game = playing
    pucker_packet(main, 0.0)
    pucker_packet(main, 1.0)
    assert game.canvas.game.state is GameState.PLAYING and game.canvas.game.velocity < 0


def test_mientras_se_juega_fruncir_no_desplaza(playing):
    from gestia.gestures import Action, GestureEvent, GestureId

    main, _ = playing
    scroll = GestureEvent(GestureId.PUCKER, Action.SCROLL, 0)
    wink = GestureEvent(GestureId.WINK_LEFT, Action.LEFT_CLICK, 0)
    pucker_packet(main, 1.0, [scroll, wink])
    assert main.executed == [wink]  # el guiño sigue haciendo clic


def test_dispara_en_el_tiro_al_blanco(playing, monkeypatch):
    main, flappy = playing
    flappy.close()
    game = main.games.open_game(TARGETS)
    game.canvas.resize(800, 800)
    game.canvas.game.aspect = 1.0
    pucker_packet(main, 0.0)
    pucker_packet(main, 1.0)  # empieza la ronda
    target = game.canvas.game.targets[0]
    monkeypatch.setattr(
        "PySide6.QtGui.QCursor.pos",
        lambda: game.canvas.mapToGlobal(game.canvas.rect().topLeft())
        + __import__("PySide6.QtCore", fromlist=["QPoint"]).QPoint(
            int(target.x * 800), int(target.y * 800)
        ),
    )
    pucker_packet(main, 0.0)
    for _ in range(8):
        pucker_packet(main, 0.0)
    pucker_packet(main, 1.0)
    assert game.canvas.game.hits == 1
    game.close()


def test_sin_juego_abierto_fruncir_hace_lo_de_siempre(window, monkeypatch):  # noqa: F811
    from gestia.control import ControlMode, ControlStatus
    from gestia.gestures import Action, GestureEvent, GestureId

    executed = []
    monkeypatch.setattr(
        window.controller,
        "update",
        lambda p, events, *a, **k: executed.extend(events) or ControlStatus(ControlMode.NORMAL),
    )
    scroll = GestureEvent(GestureId.PUCKER, Action.SCROLL, 0)
    pucker_packet(window, 1.0, [scroll])
    assert executed == [scroll]
