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
