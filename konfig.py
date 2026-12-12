"""Konfiguration aus Umgebungsvariablen (optional ergänzt durch eine .env im Projektordner).

Variablen:
  NITRADO_TOKEN          Pflicht. Long-Life-Token aus dem Nitrado-Webinterface.
  NITRADO_SERVICE_ID     Optional. Welcher Server; ohne Angabe wird der einzige
                         Gameserver des Tokens genommen.
  NITRADO_RCON_PASSWORT  Optional. RCON-Passwort als Fallback für Konsolenbefehle.
                         Ohne Angabe wird rcon.password aus server.properties gelesen.
  NITRADO_NUR_LESEN      Optional. "1" sperrt alle ändernden Tools.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJEKTORDNER = Path(__file__).resolve().parent


def _env_datei_laden() -> None:
    """Liest KEY=VALUE-Zeilen aus .env, ohne bereits gesetzte Variablen zu überschreiben."""
    datei = PROJEKTORDNER / ".env"
    if not datei.is_file():
        return
    for zeile in datei.read_text(encoding="utf-8").splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#") or "=" not in zeile:
            continue
        schluessel, wert = zeile.split("=", 1)
        os.environ.setdefault(schluessel.strip(), wert.strip().strip('"').strip("'"))


@dataclass
class Konfig:
    token: str
    service_id: int | None
    rcon_passwort: str | None
    nur_lesen: bool

    @classmethod
    def laden(cls) -> "Konfig":
        _env_datei_laden()
        sid = os.environ.get("NITRADO_SERVICE_ID", "").strip()
        return cls(
            token=os.environ.get("NITRADO_TOKEN", "").strip(),
            service_id=int(sid) if sid.isdigit() else None,
            rcon_passwort=os.environ.get("NITRADO_RCON_PASSWORT", "").strip() or None,
            nur_lesen=os.environ.get("NITRADO_NUR_LESEN", "").strip().lower() in ("1", "true", "ja", "yes"),
        )
