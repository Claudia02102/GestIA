"""Genera el ícono de GestIA (la carita de la landing) para la ventana, el .exe y el instalador.

Uso, desde la raíz del repositorio:
    python tools/make_icon.py

Crea ``src/gestia/assets/gestia.png`` (ventana y barra de tareas) y ``packaging/gestia.ico``
(GestIA.exe, accesos directos e instalador). Cada tamaño se dibuja por separado para que se vea
nítido también a 16 px. Siempre usa la paleta oscura, como el ícono flotante.
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from gestia import theme  # noqa: E402
from gestia.ui_widgets import paint_face  # noqa: E402

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(size: int) -> Image.Image:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    paint_face(painter, QRectF(0, 0, size, size), theme.DARK)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")


def main() -> None:
    _app = QGuiApplication([])
    frames = {size: render(size) for size in ICO_SIZES}
    png = ROOT / "src" / "gestia" / "assets" / "gestia.png"
    frames[256].save(png)
    ico = ROOT / "packaging" / "gestia.ico"
    frames[256].save(
        ico,
        format="ICO",
        sizes=[(s, s) for s in ICO_SIZES],
        append_images=[frames[s] for s in ICO_SIZES[:-1]],
    )
    print(f"Ícono guardado en {png.relative_to(ROOT)} y {ico.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
