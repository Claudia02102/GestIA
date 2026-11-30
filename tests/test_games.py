"""P3-71: lógica de los juegos (sin interfaz ni cámara)."""

import json

import pytest

from gestia.games import (
    BIRD_R,
    TARGET_ROUND_MS,
    TARGET_TUNING,
    WORLD_H,
    FlappyGame,
    GameState,
    Pipe,
    ScoreStore,
    Speed,
    TargetGame,
)

# --- Pájaro saltarín ------------------------------------------------------------------------


def test_empieza_quieto_y_el_primer_clic_lo_hace_subir():
    game = FlappyGame(seed=1)
    game.step(1.0)
    assert game.state is GameState.READY and game.bird_y == WORLD_H / 2
    game.click()
    assert game.state is GameState.PLAYING and game.velocity < 0
    y = game.bird_y
    game.step(0.1)
    assert game.bird_y < y


def test_sin_clics_cae_y_pierde_al_tocar_el_suelo():
    game = FlappyGame(seed=1)
    game.click()
    for _ in range(200):
        game.step(0.05)
    assert game.state is GameState.OVER
    assert game.bird_y + BIRD_R >= WORLD_H or game.bird_y - BIRD_R <= 0


def test_pasar_un_tubo_suma_un_punto():
    game = FlappyGame(seed=1)
    game.click()
    # Tubo con el hueco a la altura del pájaro, a punto de quedar atrás.
    game.pipes = [Pipe(x=40.0 - 3.4 - 14.0 + 0.2, gap_y=game.bird_y)]
    game.velocity = 0.0
    game.step(0.05)
    assert game.score == 1 and game.state is GameState.PLAYING


def test_chocar_con_un_tubo_termina_la_partida():
    game = FlappyGame(seed=1)
    game.click()
    game.velocity = 0.0
    # Tubo justo encima del pájaro, con el hueco lejos de él.
    game.pipes = [Pipe(x=38.0, gap_y=15.0)]
    game.step(0.02)
    assert game.state is GameState.OVER


def test_clic_tras_perder_vuelve_a_la_pantalla_inicial():
    game = FlappyGame(seed=1)
    game.state = GameState.OVER
    game.score = 7
    game.click()
    assert game.state is GameState.READY and game.score == 0 and game.pipes == []


def test_aparecen_tubos_con_el_hueco_dentro_de_la_pantalla():
    game = FlappyGame(Speed.FAST, seed=3)
    game.click()
    for _ in range(40):
        game.velocity = -1.0  # mantenerlo en el aire para ver aparecer tubos
        game.bird_y = WORLD_H / 2
        game.pipes = [p for p in game.pipes if p.x > 60]  # sin chocar
        game.step(0.1)
    half = game.tuning.gap / 2
    assert game.pipes
    assert all(half < p.gap_y < WORLD_H - half for p in game.pipes)


def test_el_ritmo_lento_es_mas_facil():
    slow, fast = FlappyGame(Speed.SLOW).tuning, FlappyGame(Speed.FAST).tuning
    assert slow.gap > fast.gap and slow.speed < fast.speed and slow.gravity < fast.gravity


def test_un_cuadro_largo_no_atraviesa_el_tubo():
    game = FlappyGame(seed=1)
    game.click()
    game.velocity = 0.0
    game.pipes = [Pipe(x=60.0, gap_y=10.0)]
    game.step(2.0)  # la ventana se congeló 2 s
    assert game.state is GameState.OVER


# --- Tiro al blanco ---------------------------------------------------------------------------


def started(speed=Speed.SLOW, now=1000):
    game = TargetGame(speed, aspect=1.0, seed=2)
    game.shoot(0.5, 0.5, now)
    return game


def test_el_primer_clic_empieza_y_aparece_una_diana():
    game = TargetGame(aspect=1.0, seed=2)
    assert game.shoot(0.5, 0.5, 0) is None
    assert game.state is GameState.PLAYING and len(game.targets) == 1


def test_acertar_suma_y_fallar_cuenta_como_fallo():
    game = started()
    target = game.targets[0]
    assert game.shoot(target.x, target.y, 1100) is True
    assert game.hits == 1 and len(game.targets) == 1  # aparece la siguiente
    other = game.targets[0]
    far = (0.02 if other.x > 0.5 else 0.98, 0.02 if other.y > 0.5 else 0.98)
    assert game.shoot(*far, 1200) is False
    assert game.misses == 1 and game.accuracy() == 0.5


def test_la_diana_se_escapa_si_no_se_dispara_a_tiempo():
    game = started()
    life = TARGET_TUNING[Speed.SLOW].life_ms
    game.update(1000 + life + 1)
    assert game.escaped == 1


def test_la_ronda_dura_un_minuto():
    game = started(now=0)
    assert game.time_left_ms(30_000) == 30_000
    game.update(TARGET_ROUND_MS)
    assert game.state is GameState.OVER and game.targets == []
    assert game.shoot(0.5, 0.5, TARGET_ROUND_MS + 10) is None
    assert game.state is GameState.READY


def test_mas_dianas_a_la_vez_en_ritmo_rapido():
    game = started(Speed.FAST)
    for t in range(1000, 3000, 100):
        game.update(t)
    assert 1 < len(game.targets) <= TARGET_TUNING[Speed.FAST].max_targets


@pytest.mark.parametrize("aspect", [16 / 9, 1.0, 0.6])
def test_la_diana_es_redonda_en_pantalla(aspect):
    rx, ry = TargetGame(aspect=aspect).radius_xy()
    assert rx * aspect == pytest.approx(ry)


# --- Récords ----------------------------------------------------------------------------------


def test_record_por_juego_y_ritmo(tmp_path):
    store = ScoreStore(tmp_path / "juegos.json")
    assert store.record("pajaro", Speed.SLOW, 5)
    assert not store.record("pajaro", Speed.SLOW, 3)
    assert store.best("pajaro", Speed.FAST) == 0
    assert ScoreStore(tmp_path / "juegos.json").best("pajaro", Speed.SLOW) == 5


@pytest.mark.parametrize("content", ["no es json", "[1, 2]", json.dumps({"x": "mucho", "y": -1})])
def test_archivo_de_records_danado(tmp_path, content):
    path = tmp_path / "juegos.json"
    path.write_text(content, encoding="utf-8")
    assert ScoreStore(path).best("pajaro", Speed.SLOW) == 0
