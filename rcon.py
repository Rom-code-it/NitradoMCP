"""Minimaler RCON-Client (Source-RCON-Protokoll, wie Minecraft es spricht).

Wird nur als Fallback benutzt, wenn der Konsolen-Endpunkt der Nitrado-API
einen Befehl nicht annimmt. Keine externen Abhängigkeiten.
"""

from __future__ import annotations

import socket
import struct

TYP_LOGIN = 3
TYP_BEFEHL = 2


class RconFehler(Exception):
    pass


def _paket(anfrage_id: int, typ: int, text: str) -> bytes:
    nutzlast = struct.pack("<ii", anfrage_id, typ) + text.encode("utf-8") + b"\x00\x00"
    return struct.pack("<i", len(nutzlast)) + nutzlast


def _lesen(sock: socket.socket) -> tuple[int, int, str]:
    def genau(n: int) -> bytes:
        daten = b""
        while len(daten) < n:
            teil = sock.recv(n - len(daten))
            if not teil:
                raise RconFehler("Verbindung vom Server geschlossen.")
            daten += teil
        return daten

    (laenge,) = struct.unpack("<i", genau(4))
    rest = genau(laenge)
    anfrage_id, typ = struct.unpack("<ii", rest[:8])
    return anfrage_id, typ, rest[8:-2].decode("utf-8", errors="replace")


def befehl(host: str, port: int, passwort: str, kommando: str, timeout: float = 10) -> str:
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall(_paket(1, TYP_LOGIN, passwort))
        anfrage_id, _, _ = _lesen(sock)
        if anfrage_id == -1:
            raise RconFehler("RCON-Login abgelehnt (falsches Passwort).")
        sock.sendall(_paket(2, TYP_BEFEHL, kommando))
        _, _, antwort = _lesen(sock)
        return antwort
