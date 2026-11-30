from __future__ import annotations

import logging
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QCloseEvent, QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gestia import theme
from gestia.app_context import foreground_app
from gestia.autostart import Autostart
from gestia.calibration import Calibration, Recenterer, RecenterStatus
from gestia.config import AppConfig, resolve_from_project
from gestia.control import (
    ControlMode,
    ControlStatus,
    PointerController,
    PynputBackend,
    ScreenArea,
    apply_speed,
)
from gestia.domain import DisplayPacket, TrackingState
from gestia.emergency import (
    ConfirmOutcome,
    EmergencyConfirmation,
    EmergencyTrigger,
    MessengerBackend,
    SendResult,
    WindowsMessenger,
    normalize_phone,
    open_chat,
    press_send,
)
from gestia.feedback import (
    BreakTimer,
    Feedback,
    Sound,
    SystemSound,
    break_message,
    status_for,
)
from gestia.games import GameTrigger, ScoreStore
from gestia.gestures import (
    ACTION_TEXT,
    GESTURES,
    Action,
    GestureEvent,
    GestureId,
    acts_while_paused,
    positional_gesture_forming,
    resume_hint,
)
from gestia.head_tilt import HeadTiltDetector
from gestia.keyboard import PynputKeyboardBackend
from gestia.persistence import MetricsWriter
from gestia.profiles import Profile, ProfileStore
from gestia.quick_actions import PynputSystemBackend
from gestia.tutorial import TutorialSession, build_lessons, practice_lessons
from gestia.ui_calibration import CalibrationDialog
from gestia.ui_emergency import EmergencyWindow
from gestia.ui_games import GamesPage
from gestia.ui_keyboard import KeyboardWindow
from gestia.ui_profile import GesturePanel
from gestia.ui_quick_menu import QuickMenuWindow
from gestia.ui_tutorial import TutorialDialog
from gestia.ui_widgets import (
    BreakReminder,
    LogoMark,
    PauseIndicator,
    PointerPreview,
    RestoreBubble,
    StatusIndicator,
    ToggleSwitch,
)
from gestia.updates import (
    STATE_FILE,
    CheckSchedule,
    UpdateError,
    UpdateInfo,
    check_latest,
    fetch_json,
    utcnow,
)
from gestia.worker import PipelineWorker

LOGGER = logging.getLogger(__name__)
BREAK_TICK_MS = 1000
PAUSE_HOTKEY = "<ctrl>+<alt>+p"
ACTIVE_APP_POLL_MS = 1000
# P3-77: gesto con el que se juega (más fácil y menos cansado que el guiño).
GAME_GESTURE = GestureId.PUCKER
# P3-66: tras abrir el chat, espera a que WhatsApp esté en primer plano para pulsar Enter.
EMERGENCY_TICK_MS = 250
SEND_DELAY_MS = 4000
SEND_RETRY_MS = 1500
SEND_ATTEMPTS = 4
RESULT_VISIBLE_MS = 8000


def _now_ms() -> int:
    return int(time.monotonic() * 1000)


# Cada modo usa un color de la paleta (``theme.Palette``), válido en modo claro y oscuro.
MODE_TEXT = {
    ControlMode.DISABLED: ("Cursor: control desactivado", "text_muted"),
    ControlMode.NO_FACE: ("Cursor: detenido (sin rostro)", "danger"),
    ControlMode.NORMAL: ("Cursor: controlado por la cabeza", "success"),
    ControlMode.DRAGGING: ("Cursor: arrastrando", "info"),
    ControlMode.SCROLLING: ("Cursor: modo desplazamiento", "special"),
    ControlMode.PAUSED: ("Cursor: EN PAUSA", "warning"),
}
STATE_COLOR = {
    TrackingState.STOPPED: "text_muted",
    TrackingState.SEARCHING: "warning",
    TrackingState.TRACKING: "success",
    TrackingState.LOST: "danger",
    TrackingState.ERROR: "danger",
}


class HotkeyBridge(QObject):
    """Atajo global de pausa; pynput llama desde su hilo y la señal llega al de la interfaz."""

    triggered = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._listener = None
        try:
            from pynput import keyboard

            self._listener = keyboard.GlobalHotKeys({PAUSE_HOTKEY: self.triggered.emit})
            self._listener.start()
        except Exception:  # noqa: BLE001 - sin servidor gráfico o sin permisos
            LOGGER.warning("No se pudo registrar el atajo global de pausa", exc_info=True)
            self._listener = None

    @property
    def active(self) -> bool:
        return self._listener is not None

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None


STATE_TEXT = {
    TrackingState.STOPPED: "Detenido",
    TrackingState.SEARCHING: "Buscando rostro",
    TrackingState.TRACKING: "Rostro detectado",
    TrackingState.LOST: "Seguimiento perdido — buscando nuevamente",
    TrackingState.ERROR: "Error",
}


class UpdateBridge(QObject):
    """Lleva al hilo de la interfaz el resultado de la comprobación en segundo plano (P3-75)."""

    finished = Signal(object, bool)  # UpdateInfo o UpdateError, ¿la pidió la persona?


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig, project_root: Path, autostart: bool = False) -> None:
        super().__init__()
        self.config, self.project_root = config, project_root
        # P3-25: arranque con Windows (clave Run del usuario, la misma que usa el instalador).
        self.autostart = Autostart.for_system(project_root)
        self.autostart.refresh()
        self.tutorial: TutorialDialog | None = None
        self.worker: PipelineWorker | None = None
        self.thread: QThread | None = None
        self.metrics = MetricsWriter(resolve_from_project(config.metrics.path, project_root))
        self.store = ProfileStore(resolve_from_project(config.profiles.directory, project_root))
        self.profile: Profile = self.store.load_active()
        self.wizard: CalibrationDialog | None = None
        self.wizard_offered = False
        self.recenterer: Recenterer | None = None
        self.controller: PointerController | None = None
        self.keyboard: KeyboardWindow | None = None
        self.quick_menu: QuickMenuWindow | None = None
        self.pause_indicator = PauseIndicator()
        # P3-44 y P3-45: indicador de estado, sonido y recordatorios de descanso.
        self.tracking_state = TrackingState.STOPPED
        self.control_mode: ControlMode | None = None
        self.status_indicator = StatusIndicator()
        # P3-75: buscar actualizaciones (a mano, o sola una vez al día en la versión instalada).
        self.update_fetch = fetch_json
        self.update_schedule = CheckSchedule(project_root / STATE_FILE)
        self.update_bridge = UpdateBridge()
        self.update_bridge.finished.connect(self._update_checked)
        self.update_info: UpdateInfo | None = None
        self._update_running = False
        # P3-70: al minimizar, un ícono grande abajo a la izquierda vuelve a abrir la ventana.
        self.restore_bubble = RestoreBubble()
        self.restore_bubble.clicked.connect(self.restore_from_bubble)
        self.break_reminder = BreakReminder()
        self.feedback = Feedback(SystemSound(), self.profile.feedback)
        self.break_timer = BreakTimer(self.profile.feedback)
        self.speaking = False
        self.action_app: str | None = None
        # P3-64: inclinar la cabeza abre y cierra las acciones rápidas.
        self.tilt = HeadTiltDetector(self.profile.tilt)
        # P3-66: gesto de auxilio con confirmación.
        self.emergency_trigger = EmergencyTrigger()
        self.emergency: EmergencyConfirmation | None = None
        self.emergency_test = False
        self.emergency_window: EmergencyWindow | None = None
        self.messenger: MessengerBackend | None = None
        self.emergency_timer = QTimer(self)
        self.emergency_timer.setInterval(EMERGENCY_TICK_MS)
        self.emergency_timer.timeout.connect(self._tick_emergency)
        self.emergency_close_timer = QTimer(self)
        self.emergency_close_timer.setSingleShot(True)
        self.emergency_close_timer.timeout.connect(self._hide_emergency)
        self.hotkeys = HotkeyBridge()
        self.hotkeys.triggered.connect(self.toggle_pause)
        self.setWindowTitle("GestIA — seguimiento facial")
        self.resize(1360, 860)
        self._build_ui()
        self._load_profiles()
        self._set_state(TrackingState.STOPPED)
        self.break_timer_tick = QTimer(self)
        self.break_timer_tick.setInterval(BREAK_TICK_MS)
        self.break_timer_tick.timeout.connect(self._tick_breaks)
        self.break_timer_tick.start()
        self.active_app_timer = QTimer(self)
        self.active_app_timer.setInterval(ACTIVE_APP_POLL_MS)
        self.active_app_timer.timeout.connect(self._show_active_app)
        self.active_app_timer.start()
        self._show_active_app()
        from gestia.paths import is_installed

        if is_installed():
            QTimer.singleShot(4000, lambda: self.check_updates(manual=False))
        if autostart:
            # Arranque con Windows: la cámara se abre sola para usar el equipo sin ayuda.
            QTimer.singleShot(800, self.start_tracking)

    def _build_ui(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_header())
        content = QVBoxLayout()
        content.setContentsMargins(20, 16, 20, 20)
        content.setSpacing(16)
        outer.addLayout(content, 1)
        session = self._card()
        layout = QVBoxLayout(session)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)
        content.addWidget(session)
        controls = QHBoxLayout()
        self.camera_selector = QComboBox()
        candidates = list(dict.fromkeys(self.config.camera.candidate_indices))
        if self.config.camera.index not in candidates:
            candidates.insert(0, self.config.camera.index)
        for index in candidates:
            self.camera_selector.addItem(f"Cámara {index}", index)
        self.camera_selector.setCurrentIndex(
            max(0, self.camera_selector.findData(self.config.camera.index))
        )
        self.start_button = QPushButton("Iniciar")
        self.start_button.setProperty("primary", True)
        self.stop_button = QPushButton("Detener")
        self.stop_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_tracking)
        self.stop_button.clicked.connect(self.stop_tracking)
        controls.addWidget(QLabel("Cámara:"))
        controls.addWidget(self.camera_selector)
        controls.addWidget(self.start_button)
        controls.addWidget(self.stop_button)
        controls.addStretch()
        layout.addLayout(controls)

        profile_bar = QHBoxLayout()
        self.profile_selector = QComboBox()
        self.profile_selector.setMinimumWidth(180)
        self.profile_selector.activated.connect(self._profile_selected)
        new_profile = QPushButton("Nuevo perfil")
        new_profile.clicked.connect(self.create_profile)
        self.delete_button = QPushButton("Eliminar perfil")
        self.delete_button.clicked.connect(self.delete_profile)
        export_profile = QPushButton("Exportar")
        export_profile.clicked.connect(self.export_profile)
        import_profile = QPushButton("Importar")
        import_profile.clicked.connect(self.import_profile)
        restore = QPushButton("Restaurar valores")
        restore.setToolTip("Vuelve a los valores por defecto de gestos, mapeo, puntero y teclado")
        restore.clicked.connect(self.restore_defaults)
        self.calibrate_button = QPushButton("Calibrar")
        self.calibrate_button.setEnabled(False)
        self.calibrate_button.clicked.connect(self.open_calibration)
        self.recenter_button = QPushButton("Recentrar")
        self.recenter_button.setEnabled(False)
        self.recenter_button.clicked.connect(self.start_recenter)
        # P3-26: tutorial guiado y modo de práctica (los gestos no actúan sobre el equipo).
        self.tutorial_button = QPushButton("Tutorial")
        self.tutorial_button.setToolTip("Aprende tus gestos paso a paso sin tocar el equipo")
        self.tutorial_button.setEnabled(False)
        self.tutorial_button.clicked.connect(lambda: self.open_tutorial(practice=False))
        self.practice_button = QPushButton("Practicar")
        self.practice_button.setToolTip("Ensaya los gestos libremente sin tocar el equipo")
        self.practice_button.setEnabled(False)
        self.practice_button.clicked.connect(lambda: self.open_tutorial(practice=True))
        self.profile_status = QLabel()
        for widget in (
            QLabel("Perfil:"),
            self.profile_selector,
            new_profile,
            self.delete_button,
            export_profile,
            import_profile,
            restore,
            self.calibrate_button,
            self.recenter_button,
            self.tutorial_button,
            self.practice_button,
            self.profile_status,
        ):
            profile_bar.addWidget(widget)
        profile_bar.addStretch()
        layout.addLayout(profile_bar)

        control_bar = QHBoxLayout()
        self.control_check = QCheckBox("Controlar el cursor del sistema")
        self.control_check.toggled.connect(self._control_toggled)
        self.pause_button = QPushButton("Pausar control")
        self.pause_button.setEnabled(False)
        self.pause_button.setMinimumWidth(150)
        self.pause_button.clicked.connect(self.toggle_pause)
        self.keyboard_button = QPushButton("Mostrar teclado")
        self.keyboard_button.setCheckable(True)
        self.keyboard_button.setMinimumWidth(150)
        self.keyboard_button.toggled.connect(self._keyboard_toggled)
        self.quick_menu_button = QPushButton("Acciones rápidas")
        self.quick_menu_button.setCheckable(True)
        self.quick_menu_button.setMinimumWidth(150)
        self.quick_menu_button.toggled.connect(self._quick_menu_toggled)
        self.mode_label = QLabel()
        hotkey = "Ctrl+Alt+P pausa o reanuda desde cualquier aplicación."
        hotkey_label = QLabel(hotkey if self.hotkeys.active else "")
        hotkey_label.setObjectName("muted")
        for widget in (
            self.control_check,
            self.pause_button,
            self.keyboard_button,
            self.quick_menu_button,
            self.mode_label,
            hotkey_label,
        ):
            control_bar.addWidget(widget)
        control_bar.addStretch()
        layout.addLayout(control_bar)

        body = QHBoxLayout()
        body.setSpacing(16)
        left_card, right_card = self._card(), self._card()
        left, right = QVBoxLayout(left_card), QVBoxLayout(right_card)
        for box, title in ((left, "CÁMARA"), (right, "PUNTERO Y AJUSTES")):
            box.setContentsMargins(18, 16, 18, 18)
            box.setSpacing(10)
            eyebrow = QLabel(title)
            eyebrow.setObjectName("eyebrow")
            box.addWidget(eyebrow)
        body.addWidget(left_card, 3)
        body.addWidget(right_card, 2)
        content.addLayout(body, 1)

        self.preview = QLabel("Presione Iniciar para abrir la cámara")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(480, 360)
        self.preview.setObjectName("preview")
        left.addWidget(self.preview, 1)
        self.state_label = QLabel()
        left.addWidget(self.state_label)

        metrics = QFormLayout()
        self.capture_fps = QLabel("—")
        self.result_fps = QLabel("—")
        self.inference = QLabel("—")
        self.dropped = QLabel("—")
        metrics.addRow("FPS de captura:", self.capture_fps)
        metrics.addRow("FPS de resultados:", self.result_fps)
        metrics.addRow("Duración de inferencia:", self.inference)
        metrics.addRow("Frames reemplazados / resultados obsoletos:", self.dropped)
        left.addLayout(metrics)
        guidance = QLabel(
            "Mantenga el rostro visible y con iluminación frontal. Las imágenes se "
            "procesan localmente y no se guardan."
        )
        guidance.setWordWrap(True)
        guidance.setObjectName("guidance")
        left.addWidget(guidance)

        pointer_title = QLabel("Vista previa de la pantalla")
        pointer_title.setObjectName("muted")
        right.addWidget(pointer_title)
        self.pointer = PointerPreview()
        self.pointer.setMinimumHeight(170)
        right.addWidget(self.pointer)
        self.panel = GesturePanel()
        self.panel.changed.connect(self._profile_changed)
        self.panel.reminder_test_requested.connect(self.show_break_reminder)
        self.panel.emergency_test_requested.connect(lambda: self.start_emergency(test=True))
        # P3-71: juegos para practicar con el cursor y el clic de siempre.
        self.games = GamesPage(ScoreStore(self.project_root / "juegos.json"))
        self.game_trigger = GameTrigger()
        self.panel.insertTab(self.panel.count() - 1, self.games, "Juegos")
        right.addWidget(self.panel, 1)
        self.setCentralWidget(central)

    @staticmethod
    def _card() -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        return card

    def _build_header(self) -> QFrame:
        """Cabecera como la de la landing: marca a la izquierda y modo oscuro a la derecha."""
        header = QFrame()
        header.setObjectName("header")
        bar = QHBoxLayout(header)
        bar.setContentsMargins(20, 10, 20, 10)
        bar.setSpacing(10)
        brand = QLabel()
        brand.setObjectName("brand")
        self.brand_label = brand
        tagline = QLabel("ACCESIBILIDAD · GESTOS FACIALES · IA")
        tagline.setObjectName("pill")
        self.dark_switch = ToggleSwitch("Modo oscuro")
        self.dark_switch.toggled.connect(self._dark_toggled)
        dark_label = QLabel("Modo oscuro")
        dark_label.setObjectName("muted")
        dark_label.setBuddy(self.dark_switch)
        bar.addWidget(LogoMark())
        bar.addWidget(brand)
        bar.addSpacing(8)
        bar.addWidget(tagline)
        bar.addStretch()
        self.update_button = QPushButton("Buscar actualizaciones")
        self.update_button.setToolTip("Comprueba si hay una versión nueva de GestIA")
        self.update_button.clicked.connect(lambda: self.check_updates(manual=True))
        bar.addWidget(self.update_button)
        bar.addSpacing(16)
        self.autostart_switch = ToggleSwitch("Iniciar con Windows")
        self.autostart_switch.setChecked(self.autostart.is_enabled())
        self.autostart_switch.setEnabled(self.autostart.available)
        self.autostart_switch.setToolTip(
            "Abre GestIA y la cámara al iniciar sesión en Windows, sin ayuda"
            if self.autostart.available
            else "Solo disponible en Windows"
        )
        self.autostart_switch.toggled.connect(self._autostart_toggled)
        autostart_label = QLabel("Iniciar con Windows")
        autostart_label.setObjectName("muted")
        autostart_label.setBuddy(self.autostart_switch)
        bar.addWidget(autostart_label)
        bar.addWidget(self.autostart_switch)
        bar.addSpacing(16)
        bar.addWidget(dark_label)
        bar.addWidget(self.dark_switch)
        return header

    @Slot(bool)
    def _autostart_toggled(self, enabled: bool) -> None:
        """P3-25: activar o quitar el arranque automático con Windows."""
        try:
            self.autostart.set_enabled(enabled)
        except OSError as exc:
            QMessageBox.warning(
                self, "Iniciar con Windows", f"No se pudo cambiar el inicio automático: {exc}"
            )
            self.autostart_switch.blockSignals(True)
            self.autostart_switch.setChecked(self.autostart.is_enabled())
            self.autostart_switch.blockSignals(False)
            return
        self.panel.log_message(
            "GestIA se abrirá al iniciar Windows."
            if enabled
            else "GestIA ya no se abrirá al iniciar Windows."
        )

    # --- Estilo visual y modo oscuro --------------------------------------------------------

    def _apply_theme(self) -> None:
        dark = self.profile.appearance.dark_mode
        palette = theme.apply(dark)
        self.dark_switch.blockSignals(True)
        self.dark_switch.setChecked(dark)
        self.dark_switch.blockSignals(False)
        self.brand_label.setText(f'Gest<span style="color: {palette.accent_text};">IA</span>')
        for window in (self.keyboard, self.quick_menu):
            if window is not None:
                window.setStyleSheet(theme.keyboard_stylesheet(palette))
        # Los textos con color de estado se repintan con la paleta nueva.
        self._set_state(self.tracking_state)
        self._update_profile_status()
        if self.controller is not None and self.control_mode is not None:
            text, token = MODE_TEXT[self.control_mode]
            self.mode_label.setStyleSheet(f"font-weight: 600; color: {getattr(palette, token)};")
        self.pointer.update()

    @Slot(bool)
    def _dark_toggled(self, dark: bool) -> None:
        self.profile.appearance.dark_mode = dark
        self._save_profile()
        self._apply_theme()
        self.panel.log_message("Modo oscuro activado." if dark else "Modo claro activado.")

    # --- Perfiles -------------------------------------------------------------------------

    def _load_profiles(self) -> None:
        self.profile_selector.clear()
        for profile in self.store.list():
            self.profile_selector.addItem(profile.name, profile.id)
        if self.profile_selector.findData(self.profile.id) < 0:
            self.profile_selector.addItem(self.profile.name, self.profile.id)
        self.profile_selector.setCurrentIndex(self.profile_selector.findData(self.profile.id))
        self._activate_profile(self.profile)

    def _activate_profile(self, profile: Profile) -> None:
        self.profile = profile
        self.recenterer = None
        self.panel.set_profile(profile)
        self.pointer.set_pointer(None)
        self._update_profile_status()
        self._apply_pointer_settings()
        self._apply_feedback_settings()
        self._apply_theme()
        if self.keyboard is not None:
            self.keyboard.set_settings(profile.keyboard)
        if self.worker is not None:
            self.worker.apply_profile(profile)

    def _update_profile_status(self) -> None:
        if self.profile.calibration is None:
            text, token = "Sin calibrar", "warning"
        else:
            text, token = "Calibrado", "success"
        self.profile_status.setText(text)
        color = getattr(theme.current(), token)
        self.profile_status.setStyleSheet(f"font-weight: 700; color: {color};")

    def _save_profile(self) -> None:
        try:
            self.store.save(self.profile)
        except OSError as exc:
            QMessageBox.warning(self, "Perfil", f"No se pudo guardar el perfil: {exc}")
        if self.worker is not None:
            self.worker.apply_profile(self.profile)
        self._update_profile_status()
        self._apply_pointer_settings()
        self._apply_feedback_settings()

    def _apply_pointer_settings(self) -> None:
        self.control_check.blockSignals(True)
        self.control_check.setChecked(self.profile.pointer.enabled)
        self.control_check.blockSignals(False)
        if self.controller is not None:
            self.controller.configure(self.profile.pointer)

    @Slot(bool)
    def _control_toggled(self, enabled: bool) -> None:
        self.profile.pointer.enabled = enabled
        self._save_profile()

    @Slot()
    def toggle_pause(self) -> None:
        if self.controller is None:
            return
        self.controller.toggle_pause()
        self._pause_changed()

    def _pause_changed(self) -> None:
        """P3-19: el estado de pausa se ve y se oye, aunque GestIA esté detrás de otra ventana."""
        paused = self.controller is not None and self.controller.paused
        self.pause_button.setText("Reanudar control" if paused else "Pausar control")
        self.panel.log_message("Control en pausa." if paused else "Control reanudado.")
        self.feedback.play(Sound.PAUSE)
        self._refresh_status()
        if paused:
            self.pause_indicator.show_paused(
                resume_hint(self.profile.gestures, self.profile.actions)
            )
        else:
            self.pause_indicator.hide()

    def _create_controller(self) -> None:
        screen = QGuiApplication.primaryScreen()
        geometry, ratio = screen.geometry(), screen.devicePixelRatio()
        # Qt trabaja en píxeles lógicos; SendInput, en físicos (escalado de Windows).
        area = ScreenArea(
            round(geometry.x() * ratio),
            round(geometry.y() * ratio),
            round(geometry.width() * ratio),
            round(geometry.height() * ratio),
        )
        try:
            backend = PynputBackend()
        except Exception as exc:  # noqa: BLE001 - p. ej. sin servidor gráfico
            QMessageBox.warning(
                self, "Control del cursor", f"No se puede controlar el cursor: {exc}"
            )
            return
        self.controller = PointerController(backend, area, self.profile.pointer)
        self.pause_button.setEnabled(True)
        self.pause_button.setText("Pausar control")

    # --- Retroalimentación e indicador de estado (P3-44) ------------------------------------

    def _apply_feedback_settings(self) -> None:
        self.feedback.settings = self.profile.feedback
        self.break_timer.configure(self.profile.feedback)
        self._refresh_status()

    def _refresh_status(self) -> None:
        if not self.profile.feedback.indicator:
            self.status_indicator.hide()
            return
        paused = self.controller is not None and self.controller.paused
        self.status_indicator.set_status(
            status_for(self.thread is not None, self.tracking_state, self.control_mode, paused)
        )
        self.status_indicator.show()

    def _gesture_feedback(self, event: GestureEvent) -> None:
        """Gesto reconocido: destello (siempre) y sonido (si está activado)."""
        self.status_indicator.flash(ACTION_TEXT[event.action])
        self.feedback.play(Sound.GESTURE)

    # --- Recordatorios de descanso (P3-45) --------------------------------------------------

    @Slot()
    def _tick_breaks(self) -> None:
        paused = self.controller is not None and self.controller.paused
        active = (
            self.thread is not None and self.tracking_state is TrackingState.TRACKING and not paused
        )
        if self.break_timer.tick(time.monotonic(), active):
            self.show_break_reminder()

    @Slot()
    def show_break_reminder(self) -> None:
        """El aviso no pausa el control ni quita el foco a la aplicación en uso."""
        self.break_reminder.show_reminder(break_message(self.profile.feedback.break_minutes))
        self.feedback.play(Sound.REMINDER)
        self.panel.log_message("Recordatorio de descanso.")

    def _show_control(self, status: ControlStatus) -> None:
        if status.mode is not self.control_mode:
            self.control_mode = status.mode
            self._refresh_status()
        text, token = MODE_TEXT[status.mode]
        color = getattr(theme.current(), token)
        if status.dwell_progress > 0:
            text += f" · permanencia {status.dwell_progress:.0%}"
        self.mode_label.setText(text)
        self.mode_label.setStyleSheet(f"font-weight: 600; color: {color};")

    @Slot()
    def _profile_changed(self) -> None:
        self._save_profile()
        if self.keyboard is not None:
            self.keyboard.set_settings(self.profile.keyboard)

    # --- Teclado virtual (Épica E4) -------------------------------------------------------

    @Slot(bool)
    def _keyboard_toggled(self, show: bool) -> None:
        if not show:
            if self.keyboard is not None:
                self.keyboard.hide()
            self.keyboard_button.setText("Mostrar teclado")
            return
        if self.keyboard is None:
            try:
                backend = PynputKeyboardBackend()
            except Exception as exc:  # noqa: BLE001 - p. ej. sin servidor gráfico
                QMessageBox.warning(self, "Teclado", f"No se puede escribir en el sistema: {exc}")
                self.keyboard_button.setChecked(False)
                return
            self.keyboard = KeyboardWindow(self.profile.keyboard, backend)
            self.keyboard.learned.connect(self._word_learned)
            self.keyboard.closed.connect(lambda: self.keyboard_button.setChecked(False))
        self.keyboard.show()
        self.keyboard_button.setText("Ocultar teclado")

    @Slot(str)
    def _word_learned(self, _word: str) -> None:
        try:
            self.store.save(self.profile)
        except OSError as exc:
            LOGGER.warning("No se pudo guardar el vocabulario: %s", exc)
        self.panel.refresh_keyboard()

    @Slot(int)
    def _profile_selected(self, row: int) -> None:
        profile_id = self.profile_selector.itemData(row)
        if profile_id is None or profile_id == self.profile.id:
            return
        try:
            profile = self.store.load(profile_id)
            self.store.set_active(profile_id)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Perfil", f"No se pudo cargar el perfil: {exc}")
            self.profile_selector.setCurrentIndex(self.profile_selector.findData(self.profile.id))
            return
        self.wizard_offered = False
        self._activate_profile(profile)
        self.panel.log_message(f"Perfil activo: {profile.name}")

    @Slot()
    def create_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Nuevo perfil", "Nombre de la persona usuaria:")
        if not ok:
            return
        try:
            profile = self.store.create(name)
            self.store.set_active(profile.id)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Perfil", str(exc))
            return
        self.profile = profile
        self.wizard_offered = False
        self._load_profiles()

    @Slot()
    def delete_profile(self) -> None:
        answer = QMessageBox.question(
            self,
            "Eliminar perfil",
            f"¿Eliminar el perfil «{self.profile.name}»? Se perderán su calibración y sus "
            "ajustes. Esta acción no se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete(self.profile.id)
            self.profile = self.store.load_active()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Perfil", f"No se pudo eliminar el perfil: {exc}")
            return
        self.wizard_offered = False
        self._load_profiles()

    # --- Exportar e importar (P3-17) ---------------------------------------------------------

    @Slot()
    def export_profile(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar perfil", f"{self.profile.id}.json", "Perfil de GestIA (*.json)"
        )
        if not path:
            return
        try:
            self.store.export_profile(self.profile, Path(path))
        except OSError as exc:
            QMessageBox.warning(self, "Exportar perfil", f"No se pudo exportar: {exc}")
            return
        self.panel.log_message(f"Perfil «{self.profile.name}» exportado.")

    @Slot()
    def import_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Importar perfil", "", "Perfil de GestIA (*.json)"
        )
        if not path:
            return
        try:
            profile = self.store.import_profile(Path(path))
            self.store.set_active(profile.id)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                "Importar perfil",
                f"No se importó el archivo y la configuración actual no cambió.\n\n{exc}",
            )
            return
        self.profile = profile
        self.wizard_offered = False
        self._load_profiles()
        self.panel.log_message(f"Perfil «{profile.name}» importado.")

    # --- Restaurar valores por defecto (P3-18) ----------------------------------------------

    @Slot()
    def restore_defaults(self) -> None:
        answer = QMessageBox.question(
            self,
            "Restaurar valores por defecto",
            f"¿Restaurar los valores por defecto del perfil «{self.profile.name}»?\n\n"
            "Vuelven a su valor inicial: gestos activos, sensibilidad y tiempo de cada gesto, "
            "mapeo de acciones (se borran los mapeos por aplicación), ajustes del puntero "
            "(incluido el control del cursor) y distribución y tamaño del teclado.\n\n"
            "Se conservan la calibración, las frases frecuentes y las palabras aprendidas.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.controller is not None:
            # Un arrastre o desplazamiento en curso usaba el mapeo que se va a reemplazar.
            self.controller.release_all(cancel=True)
        self.profile.restore_defaults()
        self._save_profile()
        self.panel.set_profile(self.profile)
        if self.keyboard is not None:
            self.keyboard.set_settings(self.profile.keyboard)
        self.panel.log_message("Valores por defecto restaurados.")
        missing = self.profile.uncalibrated_gestures() if self.profile.calibrated else []
        if missing:
            names = ", ".join(GESTURES[gesture].name for gesture in missing)
            QMessageBox.information(
                self,
                "Restaurar valores por defecto",
                f"Estos gestos quedaron activos pero no están calibrados: {names}. No se "
                "reconocerán hasta que pulse «Calibrar».",
            )

    # --- Mapeo por aplicación (P3-16) --------------------------------------------------------

    @Slot()
    def _show_active_app(self) -> None:
        self.panel.set_active_app(foreground_app())

    def _event_for_active_app(self, event: GestureEvent) -> GestureEvent:
        """Traduce el gesto con el mapeo de la ventana activa.

        Durante un arrastre o un desplazamiento se conserva el mapeo con el que empezaron, para
        poder terminarlos aunque el cursor pase sobre otra aplicación.
        """
        controller = self.controller
        locked = controller is not None and controller.mode in (
            ControlMode.DRAGGING,
            ControlMode.SCROLLING,
        )
        if not locked:
            self.action_app = foreground_app()
        paused = controller is not None and controller.paused
        action = self.profile.action_for(event.gesture, self.action_app, paused)
        return event if action is None else replace(event, action=action)

    # --- Menú de acciones rápidas (P3-11) ------------------------------------------------

    @Slot(bool)
    def _quick_menu_toggled(self, show: bool) -> None:
        if not show:
            if self.quick_menu is not None:
                self.quick_menu.hide()
            return
        if self.quick_menu is None:
            try:
                backend = PynputSystemBackend()
            except Exception as exc:  # noqa: BLE001 - p. ej. sin servidor gráfico
                QMessageBox.warning(
                    self, "Acciones rápidas", f"No se puede controlar el sistema: {exc}"
                )
                self.quick_menu_button.setChecked(False)
                return
            self.quick_menu = QuickMenuWindow(backend)
            self.quick_menu.closed.connect(lambda: self.quick_menu_button.setChecked(False))
        self.quick_menu.show()

    # --- Calibración y recentrado ---------------------------------------------------------

    @Slot()
    def open_calibration(self) -> None:
        if self.wizard is not None or self.worker is None:
            return
        self.wizard_offered = True
        self.recenterer = None
        # El teclado queda siempre encima: se oculta para no tapar el asistente.
        self.keyboard_button.setChecked(False)
        self.quick_menu_button.setChecked(False)
        gestures = [g for g in GESTURES if self.profile.gestures[g].enabled]
        self.wizard = CalibrationDialog(gestures, self.config.calibration, self)
        self.wizard.completed.connect(self._calibration_completed)
        self.wizard.finished.connect(self._wizard_closed)
        self.wizard.setModal(True)
        self.wizard.showFullScreen()

    @Slot(object, list)
    def _calibration_completed(self, calibration: Calibration, skipped: list) -> None:
        self.profile.calibration = calibration
        for gesture in skipped:
            self.profile.gestures[gesture].enabled = False
        if not self.profile.selection_gestures():
            for gesture in skipped:
                self.profile.gestures[gesture].enabled = True
            QMessageBox.warning(
                self,
                "Calibración",
                "Ningún gesto de selección pudo calibrarse. Ajuste los gestos activos y "
                "repita la calibración.",
            )
        elif skipped:
            names = ", ".join(GESTURES[gesture].name for gesture in skipped)
            self.panel.log_message(f"Gestos omitidos y desactivados: {names}")
        self._save_profile()
        self.panel.set_profile(self.profile)
        self.panel.log_message("Calibración guardada en el perfil.")
        if not self.profile.tutorial_done and self.profile.selection_gestures():
            # P3-26: la primera vez, el tutorial empieza solo al cerrar el asistente.
            QTimer.singleShot(600, lambda: self.open_tutorial(practice=False))

    @Slot()
    def _wizard_closed(self) -> None:
        if self.wizard is not None:
            self.wizard.deleteLater()
        self.wizard = None

    # --- Tutorial y modo de práctica (P3-26) -------------------------------------------------

    def open_tutorial(self, practice: bool) -> None:
        if self.tutorial is not None or self.wizard is not None or self.worker is None:
            return
        if self.profile.calibration is None:
            self.panel.log_message("Calibre el perfil antes del tutorial.")
            return
        if self.controller is not None:
            # Durante el tutorial el cursor real no se mueve ni hace clic.
            self.controller.release_all(cancel=True)
        self.keyboard_button.setChecked(False)
        self.quick_menu_button.setChecked(False)
        if practice:
            lessons = practice_lessons()
        else:
            lessons = build_lessons(
                self.profile.gestures, self.profile.actions, self.profile.is_gesture_calibrated
            )
        self.tutorial = TutorialDialog(
            TutorialSession(lessons), lambda: self.feedback.play(Sound.GESTURE), self
        )
        self.tutorial.completed.connect(self._tutorial_completed)
        self.tutorial.finished.connect(self._tutorial_closed)
        self.tutorial.setModal(True)
        self.tutorial.showFullScreen()
        self.panel.log_message("Modo de práctica abierto." if practice else "Tutorial abierto.")

    @Slot(bool)
    def _tutorial_completed(self, completed: bool) -> None:
        if completed:
            self.panel.log_message("Tutorial completado.")

    @Slot()
    def _tutorial_closed(self) -> None:
        if self.tutorial is None:
            return
        practice = self.tutorial.session.practice
        self.tutorial.deleteLater()
        self.tutorial = None
        if not practice and not self.profile.tutorial_done:
            # Se ofrece una sola vez; después queda en el botón «Tutorial».
            self.profile.tutorial_done = True
            self._save_profile()

    def _feed_tutorial(self, packet: DisplayPacket) -> None:
        """Los gestos se traducen con el mapeo general y solo actúan en el tutorial."""
        if self.tutorial is None:
            return
        events = []
        for event in packet.gestures.events:
            action = self.profile.action_for(event.gesture, None)
            if action is not None:
                events.append(replace(event, action=action))
        self.tutorial.feed(self._pointer_for(packet), events, packet.result.timestamp_ms)

    @Slot()
    def start_recenter(self) -> None:
        if self.profile.calibration is None:
            self.panel.log_message("Calibre el perfil antes de recentrar.")
            return
        if self.recenterer is None:
            self.recenterer = Recenterer(self.config.calibration)
            self.panel.log_message("Recentrando: mantenga la cabeza quieta en su nueva postura…")

    def _feed_recenter(self, packet: DisplayPacket) -> None:
        if self.recenterer is None or self.profile.calibration is None:
            return
        features = packet.features if packet.state is TrackingState.TRACKING else None
        status = self.recenterer.feed(features, packet.result.timestamp_ms)
        if status is RecenterStatus.COLLECTING:
            return
        if status is RecenterStatus.DONE:
            started = self.recenterer.started_ms or packet.result.timestamp_ms
            self.profile.calibration = self.recenterer.apply(self.profile.calibration)
            self._save_profile()
            seconds = (packet.result.timestamp_ms - started) / 1000
            self.panel.log_message(f"Puntero recentrado en {seconds:.1f} s.")
        else:
            self.panel.log_message("No se pudo recentrar: mantenga la cabeza quieta.")
        self.recenterer = None

    @Slot()
    def start_tracking(self) -> None:
        if self.thread is not None:
            return
        self.config.camera.index = int(self.camera_selector.currentData())
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.camera_selector.setEnabled(False)
        self.calibrate_button.setEnabled(True)
        self.recenter_button.setEnabled(True)
        self.tutorial_button.setEnabled(True)
        self.practice_button.setEnabled(True)
        self.worker = PipelineWorker(self.config, self.project_root)
        self.worker.apply_profile(self.profile)
        self._create_controller()
        self.thread = QThread(self)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.packet_ready.connect(self._show_packet)
        self.worker.state_changed.connect(self._set_state)
        self.worker.error_occurred.connect(self._show_error)
        self.worker.finished.connect(self._session_finished)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(self._thread_finished)
        self.thread.start()

    @Slot()
    def stop_tracking(self) -> None:
        if self.worker is not None:
            self.stop_button.setEnabled(False)
            self.worker.request_stop()

    @Slot(object)
    def _show_packet(self, packet: DisplayPacket) -> None:
        self._render_frame(packet)
        if self.wizard is not None:
            self.wizard.feed(packet)
            return
        self.panel.show_activations(packet.gestures)
        if self.tutorial is not None:
            self._feed_tutorial(packet)
            return
        tracking = packet.state is TrackingState.TRACKING
        calibration = self.profile.calibration
        pointer = self._raw_pointer(packet)
        self.pointer.set_pointer(
            None
            if pointer is None
            else apply_speed(
                pointer, self.profile.pointer.speed, self.profile.pointer.vertical_speed
            )
        )
        if tracking and calibration is None and not self.wizard_offered:
            self.open_calibration()
            return
        if packet.gestures.speaking != self.speaking:
            # P3-22: mientras la persona habla, abrir la boca o sonreír no ejecuta acciones.
            self.speaking = packet.gestures.speaking
            self.panel.log_message(
                "Hablando: los gestos de la boca esperan."
                if self.speaking
                else "Gestos de la boca disponibles otra vez."
            )
        os_events = []
        paused = self.controller is not None and self.controller.paused
        events = self._special_gestures(packet, tracking, paused)
        for event in events:
            event = self._event_for_active_app(event)
            self.panel.log_event(event)
            if paused and not acts_while_paused(event.action):
                # P3-19: en pausa ningún gesto actúa, salvo el de reanudar.
                self.panel.log_message("Ignorado: el control está en pausa.")
                continue
            if event.action is not Action.PAUSE:
                # La pausa ya tiene su propio aviso visual y sonoro (P3-19).
                self._gesture_feedback(event)
            if event.action is Action.RECALIBRATE:
                self.start_recenter()
            elif event.action is Action.QUICK_MENU:
                self.quick_menu_button.toggle()
            else:
                os_events.append(event)
        if self.controller is not None:
            hold = self.tilt.forming or positional_gesture_forming(
                packet.gestures.activations,
                self.profile.gestures,
                self.profile.actions_for(self.action_app),
            )
            status = self.controller.update(
                pointer, os_events, packet.result.timestamp_ms, hold_position=hold
            )
            for item in status.executed:
                self.panel.log_message(f"Ejecutado: {item}")
            if self.controller.paused != paused:
                self._pause_changed()
            self._show_control(status)
        self._feed_recenter(packet)

    # --- Inclinar la cabeza (P3-64) y gesto de auxilio (P3-66) --------------------------------

    def _special_gestures(
        self, packet: DisplayPacket, tracking: bool, paused: bool
    ) -> list[GestureEvent]:
        """Gestos que actúan antes que el mapeo; devuelve los eventos que siguen su curso."""
        events = list(packet.gestures.events)
        if self.emergency is not None:
            # Confirmando el auxilio: los gestos solo sirven para confirmar, no hacen clic.
            outcome = self.emergency.feed(events, _now_ms())
            if outcome is not ConfirmOutcome.WAITING:
                self._finish_emergency(outcome)
            self.tilt.reset()
            return []
        # El auxilio funciona incluso en pausa: es una emergencia.
        events, fired = self.emergency_trigger.update(
            packet.gestures.activations,
            events,
            self.profile.gestures,
            self.profile.emergency,
            packet.result.timestamp_ms,
        )
        if fired:
            self.start_emergency()
            return []
        if not tracking or packet.features is None or paused:
            self.tilt.reset()
            self.game_trigger.reset()
            return events
        events = self._game_gesture(packet, events)
        self.tilt.settings = self.profile.tilt
        if self.tilt.update(packet.features.roll, packet.result.timestamp_ms):
            self.quick_menu_button.toggle()
            self.status_indicator.flash("Acciones rápidas")
            self.feedback.play(Sound.GESTURE)
            self.panel.log_message("Cabeza inclinada: acciones rápidas.")
        # Mientras la cabeza está inclinada, un ojo parece cerrado: los gestos esperan.
        return [] if self.tilt.forming else events

    def _game_gesture(
        self, packet: DisplayPacket, events: list[GestureEvent]
    ) -> list[GestureEvent]:
        """P3-77: con un juego abierto, fruncir los labios pulsa en el juego.

        Se dispara al superar el umbral (sin esperar el «sostener»), y su acción de siempre
        (desplazamiento, por defecto) no se ejecuta mientras se juega.
        """
        window = self.games.playing
        if window is None:
            self.game_trigger.reset()
            return events
        settings = self.profile.gestures.get(GAME_GESTURE)
        value = packet.gestures.activations.get(GAME_GESTURE)
        if (
            settings is not None
            and settings.enabled
            and self.game_trigger.update(value, settings.threshold, packet.result.timestamp_ms)
        ):
            window.gesture_press()
            self.status_indicator.flash("Juego")
        return [event for event in events if event.gesture is not GAME_GESTURE]

    def _emergency_contact(self) -> str:
        settings = self.profile.emergency
        phone = normalize_phone(settings.phone)
        if settings.contact_name:
            return settings.contact_name
        return f"+{phone}" if phone else "su contacto de emergencia"

    def _ensure_emergency_window(self) -> EmergencyWindow:
        if self.emergency_window is None:
            self.emergency_window = EmergencyWindow()
            self.emergency_window.confirm_clicked.connect(self._emergency_confirm_clicked)
            self.emergency_window.cancel_clicked.connect(self._emergency_cancel_clicked)
        return self.emergency_window

    def start_emergency(self, test: bool = False) -> None:
        if self.emergency is not None:
            return
        self.emergency = EmergencyConfirmation(_now_ms())
        self.emergency_test = test
        self.emergency_close_timer.stop()
        window = self._ensure_emergency_window()
        window.ask(self._emergency_contact(), test)
        window.set_seconds(self.emergency.seconds_left(_now_ms()))
        self.emergency_timer.start()
        self.feedback.play(Sound.REMINDER)
        self.panel.log_message("Gesto de auxilio: esperando confirmación." + (" (prueba)" * test))

    @Slot()
    def _tick_emergency(self) -> None:
        if self.emergency is None:
            self.emergency_timer.stop()
            return
        now = _now_ms()
        outcome = self.emergency.feed([], now)
        if outcome is ConfirmOutcome.WAITING:
            self._ensure_emergency_window().set_seconds(self.emergency.seconds_left(now))
        else:
            self._finish_emergency(outcome)

    @Slot()
    def _emergency_confirm_clicked(self) -> None:
        if self.emergency is not None:
            self.emergency.confirm()
            self._finish_emergency(ConfirmOutcome.CONFIRMED)

    @Slot()
    def _emergency_cancel_clicked(self) -> None:
        if self.emergency is None:
            self._hide_emergency()
            return
        self.emergency.cancel()
        self._finish_emergency(ConfirmOutcome.CANCELLED)

    def _finish_emergency(self, outcome: ConfirmOutcome) -> None:
        self.emergency = None
        self.emergency_timer.stop()
        self.emergency_trigger.reset()
        window = self._ensure_emergency_window()
        if outcome is ConfirmOutcome.CONFIRMED and self.emergency_test:
            window.inform(
                "Prueba correcta",
                "Así se confirma. En una emergencia se abriría WhatsApp y se enviaría el mensaje.",
            )
            self.panel.log_message("Auxilio (prueba): confirmado, no se envió nada.")
        elif outcome is ConfirmOutcome.CONFIRMED:
            self._send_emergency()
            return
        else:
            reason = "se acabó el tiempo" if outcome is ConfirmOutcome.TIMED_OUT else "cancelado"
            window.inform("Auxilio cancelado", f"No se envió nada ({reason}).")
            self.panel.log_message(f"Auxilio cancelado: {reason}.")
        self.emergency_close_timer.start(RESULT_VISIBLE_MS // 2)

    def _send_emergency(self) -> None:
        window = self._ensure_emergency_window()
        if self.messenger is None and sys.platform == "win32":
            self.messenger = WindowsMessenger()
        result = (
            SendResult.FAILED
            if self.messenger is None
            else open_chat(self.messenger, self.profile.emergency)
        )
        contact = self._emergency_contact()
        if result is SendResult.OPENED_APP:
            window.inform("Abriendo WhatsApp…", f"Se enviará el mensaje de auxilio a {contact}.")
            self.panel.log_message(f"Auxilio: chat de WhatsApp abierto con {contact}.")
            QTimer.singleShot(SEND_DELAY_MS, lambda: self._press_send(1))
            return
        if result is SendResult.OPENED_WEB:
            window.inform(
                "WhatsApp Web abierto",
                f"El mensaje para {contact} está escrito: pulse «Enviar» en el navegador.",
            )
            self.panel.log_message("Auxilio: sin WhatsApp Desktop, se abrió WhatsApp Web.")
        else:
            window.inform(
                "No se pudo abrir WhatsApp",
                "Revise el número en Ajustes → Atajos y auxilio e instale WhatsApp Desktop.",
            )
            self.panel.log_message("Auxilio: no se pudo abrir WhatsApp.")
        self.emergency_close_timer.start(RESULT_VISIBLE_MS * 2)

    def _press_send(self, attempt: int) -> None:
        window = self._ensure_emergency_window()
        if self.messenger is not None and press_send(self.messenger):
            window.inform(
                "Mensaje enviado", f"Se envió el mensaje de auxilio a {self._emergency_contact()}."
            )
            self.panel.log_message("Auxilio: mensaje enviado.")
            self.feedback.play(Sound.GESTURE)
            self.emergency_close_timer.start(RESULT_VISIBLE_MS)
        elif attempt < SEND_ATTEMPTS:
            QTimer.singleShot(SEND_RETRY_MS, lambda: self._press_send(attempt + 1))
        else:
            window.inform(
                "Falta pulsar Enter",
                "El chat de WhatsApp está abierto con el mensaje escrito: pulse Enter para "
                "enviarlo.",
            )
            self.panel.log_message("Auxilio: WhatsApp no quedó en primer plano para enviar.")
            self.emergency_close_timer.start(RESULT_VISIBLE_MS * 2)

    @Slot()
    def _hide_emergency(self) -> None:
        if self.emergency is None and self.emergency_window is not None:
            self.emergency_window.hide()

    def _raw_pointer(self, packet: DisplayPacket) -> tuple[float, float] | None:
        calibration = self.profile.calibration
        if (
            packet.state is not TrackingState.TRACKING
            or packet.features is None
            or calibration is None
        ):
            return None
        return calibration.head.to_pointer(packet.features, self.config.calibration.reach)

    def _pointer_for(self, packet: DisplayPacket) -> tuple[float, float] | None:
        """Puntero normalizado con la velocidad del perfil, como el cursor real."""
        pointer = self._raw_pointer(packet)
        return (
            None
            if pointer is None
            else apply_speed(
                pointer, self.profile.pointer.speed, self.profile.pointer.vertical_speed
            )
        )

    def _render_frame(self, packet: DisplayPacket) -> None:
        import cv2

        frame = packet.frame_bgr.copy()
        height, width = frame.shape[:2]
        if packet.result.detected and packet.state is TrackingState.TRACKING:
            xs: list[int] = []
            ys: list[int] = []
            for x_norm, y_norm, _ in packet.result.landmarks:
                x = max(0, min(width - 1, round(x_norm * width)))
                y = max(0, min(height - 1, round(y_norm * height)))
                xs.append(x)
                ys.append(y)
                cv2.circle(frame, (x, y), 1, (74, 222, 128), -1)
            if xs and ys:
                cv2.rectangle(frame, (min(xs), min(ys)), (max(xs), max(ys)), (34, 197, 94), 2)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = QImage(
            rgb.data, width, height, int(rgb.strides[0]), QImage.Format.Format_RGB888
        ).copy()
        self.preview.setPixmap(
            QPixmap.fromImage(image).scaled(
                self.preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        perf = packet.performance
        self.capture_fps.setText(f"{perf.capture_fps:.1f}")
        self.result_fps.setText(f"{perf.result_fps:.1f}")
        self.inference.setText(f"{perf.inference_ms:.1f} ms")
        self.dropped.setText(f"{perf.dropped_frames} / {perf.stale_results}")

    @Slot(object)
    def _set_state(self, state: TrackingState) -> None:
        color = getattr(theme.current(), STATE_COLOR[state])
        self.state_label.setText(f"Estado: {STATE_TEXT[state]}")
        self.state_label.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {color};")
        self.tracking_state = state
        self._refresh_status()

    @Slot(str)
    def _show_error(self, message: str) -> None:
        QMessageBox.critical(self, "GestIA", message)

    @Slot(object)
    def _session_finished(self, summary: dict) -> None:
        try:
            self.metrics.append(summary)
        except OSError as exc:
            QMessageBox.warning(self, "Métricas", f"No se pudieron guardar: {exc}")

    @Slot()
    def _thread_finished(self) -> None:
        if self.thread is not None:
            self.thread.deleteLater()
        self.worker = None
        self.thread = None
        if self.wizard is not None:
            self.wizard.reject()
        if self.tutorial is not None:
            self.tutorial.reject()
        if self.controller is not None:
            self.controller.release_all(cancel=True)
            self.controller = None
        self.pause_indicator.hide()
        self.control_mode = None
        self._refresh_status()
        self.pause_button.setEnabled(False)
        self.mode_label.setText("")
        self.recenterer = None
        self.pointer.set_pointer(None)
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.camera_selector.setEnabled(True)
        self.calibrate_button.setEnabled(False)
        self.recenter_button.setEnabled(False)
        self.tutorial_button.setEnabled(False)
        self.practice_button.setEnabled(False)

    # --- Actualizaciones (P3-75) -------------------------------------------------------------

    def check_updates(self, manual: bool) -> None:
        if self.update_info is not None and self.update_info.available and manual:
            self._offer_update(self.update_info)
            return
        if self._update_running:
            return
        now = utcnow()
        if not manual and not self.update_schedule.due(now):
            return
        self._update_running = True
        if manual:
            self.update_button.setEnabled(False)
            self.update_button.setText("Buscando…")
        fetch = self.update_fetch

        def work() -> None:
            try:
                result: UpdateInfo | UpdateError = check_latest(fetch)
            except UpdateError as exc:
                result = exc
            self.update_bridge.finished.emit(result, manual)

        threading.Thread(target=work, name="gestia-updates", daemon=True).start()

    @Slot(object, bool)
    def _update_checked(self, result: object, manual: bool) -> None:
        self._update_running = False
        self.update_button.setEnabled(True)
        self.update_button.setText("Buscar actualizaciones")
        if isinstance(result, UpdateError):
            LOGGER.info("Actualizaciones: %s", result)
            if manual:
                QMessageBox.information(self, "Buscar actualizaciones", str(result))
            return
        if not isinstance(result, UpdateInfo):
            return
        self.update_schedule.mark(utcnow())
        self.update_info = result
        if result.available:
            self.update_button.setText(f"Actualizar a {result.latest}")
            self.update_button.setProperty("primary", True)
            self.update_button.style().unpolish(self.update_button)
            self.update_button.style().polish(self.update_button)
            self.panel.log_message(f"Hay una versión nueva de GestIA: {result.latest}.")
            if manual:
                self._offer_update(result)
        elif manual:
            QMessageBox.information(
                self,
                "Buscar actualizaciones",
                f"Ya tienes la última versión de GestIA ({result.current}).",
            )

    def _offer_update(self, info: UpdateInfo) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from gestia.license import LANDING_URL

        answer = QMessageBox.question(
            self,
            "Actualización disponible",
            f"Hay una versión nueva de GestIA: {info.latest} (tienes la {info.current}).\n\n"
            "¿Abrir la web para descargarla? Inicia sesión con tu cuenta y, al instalarla, se "
            "conservan tus perfiles y tu calibración.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            url = f"{LANDING_URL.rstrip('/')}/cuenta" if LANDING_URL else info.page_url
            if url:
                QDesktopServices.openUrl(QUrl(url))

    # --- Ícono flotante al minimizar (P3-70) ----------------------------------------------

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        if event.type() == QEvent.Type.WindowStateChange:
            self._window_state_changed()
        super().changeEvent(event)

    def _window_state_changed(self) -> None:
        if self.isMinimized():
            self.restore_bubble.show_bubble()
        else:
            self.restore_bubble.hide()

    @Slot()
    def restore_from_bubble(self) -> None:
        self.restore_bubble.hide()
        # Quitar solo «minimizada» conserva «maximizada» si lo estaba antes.
        self.setWindowState(
            (self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.controller is not None:
            self.controller.release_all(cancel=True)
        if self.worker is not None:
            self.worker.request_stop()
        if self.thread is not None and not self.thread.wait(3000):
            QMessageBox.warning(
                self,
                "Cierre en curso",
                "La cámara aún se está liberando. Intente cerrar nuevamente.",
            )
            event.ignore()
            return
        self.hotkeys.stop()
        if self.keyboard is not None:
            self.keyboard.close()
        if self.quick_menu is not None:
            self.quick_menu.close()
        if self.emergency_window is not None:
            self.emergency_window.close()
        self.pause_indicator.close()
        self.status_indicator.close()
        self.restore_bubble.close()
        if self.games.window is not None:
            self.games.window.close()
        self.break_reminder.close()
        self.break_timer_tick.stop()
        event.accept()
