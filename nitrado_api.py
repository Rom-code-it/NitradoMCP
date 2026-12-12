"""Schlanker Client für die Nitrado-REST-API (https://doc.nitrado.net).

Alles, was über HTTP mit Nitrado spricht, steht hier. Die MCP-Tools in
server.py rufen nur diese Funktionen auf und formatieren das Ergebnis.
"""

from __future__ import annotations

import posixpath
from typing import Any

import httpx

from konfig import Konfig

API_BASIS = "https://api.nitrado.net"


class NitradoFehler(Exception):
    """Fehler, den Nitrado meldet (oder der beim Gespräch mit Nitrado entsteht)."""


class Nitrado:
    def __init__(self, konfig: Konfig):
        self.konfig = konfig
        self._http = httpx.Client(
            base_url=API_BASIS,
            headers={
                "Authorization": f"Bearer {konfig.token}",
                "Accept": "application/json",
                "User-Agent": "nitrado-mcp",
            },
            timeout=60,
        )
        # Dateitransfers gehen an andere Hosts (Token-URLs), ohne Bearer-Header.
        self._transfer = httpx.Client(timeout=120, follow_redirects=True)
        self._details_cache: dict[int, dict] = {}

    # ------------------------------------------------------------ Grundlagen

    def _anfrage(self, methode: str, pfad: str, **kwargs: Any) -> dict:
        try:
            antwort = self._http.request(methode, pfad, **kwargs)
        except httpx.HTTPError as e:
            raise NitradoFehler(f"Keine Verbindung zu Nitrado: {e}") from e
        try:
            daten = antwort.json()
        except ValueError:
            daten = {"message": antwort.text[:500]}
        if antwort.status_code >= 400 or daten.get("status") == "error":
            meldung = daten.get("message") or antwort.reason_phrase
            hinweis = {
                401: " (Token ungültig oder abgelaufen)",
                403: " (dem Token fehlt die nötige Berechtigung)",
                429: " (Rate-Limit erreicht, kurz warten)",
                503: " (Nitrado ist in Wartung)",
            }.get(antwort.status_code, "")
            raise NitradoFehler(f"Nitrado {antwort.status_code}: {meldung}{hinweis}")
        return daten

    def get(self, pfad: str, **params: Any) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        return self._anfrage("GET", pfad, params=params)

    def post(self, pfad: str, **daten: Any) -> dict:
        daten = {k: v for k, v in daten.items() if v is not None}
        return self._anfrage("POST", pfad, data=daten)

    def delete(self, pfad: str, **params: Any) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        return self._anfrage("DELETE", pfad, params=params)

    # ------------------------------------------------------------ Services

    def services(self) -> list[dict]:
        return self.get("/services")["data"]["services"]

    def service_id(self, service_id: int | None = None) -> int:
        """Welcher Server gemeint ist: Parameter > Konfiguration > einziger Gameserver."""
        if service_id:
            return int(service_id)
        if self.konfig.service_id:
            return self.konfig.service_id
        gameserver = [s for s in self.services() if s.get("type") == "gameserver"]
        if len(gameserver) == 1:
            self.konfig.service_id = int(gameserver[0]["id"])
            return self.konfig.service_id
        if not gameserver:
            raise NitradoFehler("Mit diesem Token ist kein Gameserver erreichbar.")
        ids = ", ".join(f"{s['id']} ({s.get('details', {}).get('name', '?')})" for s in gameserver)
        raise NitradoFehler(
            f"Mehrere Gameserver gefunden: {ids}. "
            "service_id angeben oder NITRADO_SERVICE_ID setzen."
        )

    def gs(self, service_id: int | None, rest: str = "") -> str:
        """Pfad /services/<id>/gameservers<rest>."""
        return f"/services/{self.service_id(service_id)}/gameservers{rest}"

    def details(self, service_id: int | None = None, frisch: bool = True) -> dict:
        sid = self.service_id(service_id)
        if frisch or sid not in self._details_cache:
            self._details_cache[sid] = self.get(f"/services/{sid}/gameservers")["data"]["gameserver"]
        return self._details_cache[sid]

    # ------------------------------------------------------------ Pfade

    def spielpfad(self, service_id: int | None = None) -> str:
        return self.details(service_id, frisch=False).get("game_specific", {}).get("path") or "/"

    def absolut(self, pfad: str | None, service_id: int | None = None) -> str:
        """Relative Pfade beziehen sich auf den Spielordner (game_specific.path)."""
        if not pfad:
            return self.spielpfad(service_id).rstrip("/") or "/"
        if pfad.startswith("/"):
            return posixpath.normpath(pfad)
        return posixpath.normpath(posixpath.join(self.spielpfad(service_id), pfad))

    # ------------------------------------------------------------ Dateien

    def datei_herunterladen(self, pfad: str, service_id: int | None = None) -> bytes:
        token = self.get(self.gs(service_id, "/file_server/download"), file=pfad)["data"]["token"]
        try:
            antwort = self._transfer.get(token["url"], params={"token": token["token"]})
            antwort.raise_for_status()
        except httpx.HTTPError as e:
            raise NitradoFehler(f"Download von {pfad} fehlgeschlagen: {e}") from e
        return antwort.content

    def datei_hochladen(self, pfad: str, inhalt: bytes, service_id: int | None = None) -> None:
        ordner, name = posixpath.split(pfad)
        token = self.post(self.gs(service_id, "/file_server/upload"), path=ordner, file=name)["data"]["token"]
        try:
            antwort = self._transfer.post(
                token["url"],
                content=inhalt,
                headers={"content-type": "application/binary", "token": token["token"]},
            )
            antwort.raise_for_status()
        except httpx.HTTPError as e:
            raise NitradoFehler(f"Upload nach {pfad} fehlgeschlagen: {e}") from e

    def datei_ende(self, pfad: str, bytes_: int, service_id: int | None = None) -> bytes:
        """Die letzten `bytes_` Bytes einer Datei (für Logs), Fallback: ganze Datei."""
        try:
            token = self.get(
                self.gs(service_id, "/file_server/seek"),
                file=pfad, offset=-bytes_, length=bytes_, mode="raw",
            )["data"]["token"]
            antwort = self._transfer.get(token["url"], params={"token": token["token"]})
            antwort.raise_for_status()
            return antwort.content
        except (NitradoFehler, httpx.HTTPError, KeyError):
            return self.datei_herunterladen(pfad, service_id)[-bytes_:]
