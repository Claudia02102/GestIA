"""Buscar actualizaciones (P3-75).

Compara la versión instalada con la última Release publicada en GitHub (la misma que entrega la
landing). No descarga ni instala nada por su cuenta: si hay una versión nueva, ofrece abrir la
web, donde la descarga exige la cuenta con licencia (P3-63).

Al abrirse, la app lo comprueba en segundo plano como mucho una vez al día; sin internet no pasa
nada. También se puede comprobar a mano con el botón «Buscar actualizaciones».
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from gestia import __version__

LOGGER = logging.getLogger(__name__)

LATEST_RELEASE_API = "https://api.github.com/repos/Claudia02102/GestIA/releases/latest"
TIMEOUT_S = 6
CHECK_EVERY = timedelta(days=1)
STATE_FILE = "actualizaciones.json"
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION.match(text.strip())
    return None if match is None else (int(match[1]), int(match[2]), int(match[3]))


@dataclass(frozen=True, slots=True)
class UpdateInfo:
    current: str
    latest: str
    page_url: str

    @property
    def available(self) -> bool:
        current, latest = parse_version(self.current), parse_version(self.latest)
        return current is not None and latest is not None and latest > current


class UpdateError(Exception):
    """Sin conexión o respuesta inesperada: se informa con un mensaje claro."""


class Fetcher(Protocol):
    def __call__(self, url: str) -> Any: ...


def fetch_json(url: str) -> Any:
    if not url.startswith("https://"):
        raise ValueError("Solo se permiten conexiones HTTPS")
    request = urllib.request.Request(  # noqa: S310  # esquema validado arriba
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"GestIA/{__version__}"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
        return json.loads(response.read().decode("utf-8"))


def check_latest(fetch: Fetcher = fetch_json, current: str = __version__) -> UpdateInfo:
    try:
        data = fetch(LATEST_RELEASE_API)
    except (OSError, ValueError) as exc:  # sin red, DNS, tiempo agotado, JSON roto
        raise UpdateError("No se pudo comprobar: revisa tu conexión a internet.") from exc
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not isinstance(tag, str) or parse_version(tag) is None:
        raise UpdateError("La respuesta del servidor de versiones no es válida.")
    page = data.get("html_url")
    page_url = page if isinstance(page, str) and page.startswith("https://") else ""
    return UpdateInfo(current, tag.lstrip("v"), page_url)


class CheckSchedule:
    """Recuerda cuándo se comprobó por última vez, para no hacerlo en cada arranque."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def last_check(self) -> datetime | None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            value = datetime.fromisoformat(str(raw["last_check"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return value if value.tzinfo is not None else None

    def due(self, now: datetime) -> bool:
        last = self.last_check()
        return last is None or now - last >= CHECK_EVERY or now < last

    def mark(self, now: datetime) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"last_check": now.isoformat()}), encoding="utf-8")
        except OSError as exc:
            LOGGER.warning("No se pudo guardar la fecha de comprobación: %s", exc)


def utcnow() -> datetime:
    return datetime.now(UTC)
