"""MCP-Server für Nitrado-Gameserver.

Start: uv run --project <ordner> server.py   (stdio-Transport)

Alle Tools haben einen optionalen Parameter service_id. Ohne ihn gilt
NITRADO_SERVICE_ID bzw. der einzige Gameserver, den das Token sieht.
Relative Dateipfade beziehen sich auf den Spielordner des Servers.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
import posixpath
import re
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

import rcon
from konfig import Konfig
from nitrado_api import Nitrado, NitradoFehler

logging.getLogger("httpx").setLevel(logging.WARNING)  # keine URLs mit Tokens im Log

konfig = Konfig.laden()
nitrado = Nitrado(konfig)

ANWEISUNGEN = """\
Verwaltet Nitrado-Gameserver über die offizielle Nitrado-API.
Ablauf: server_status zuerst (zeigt Spiel, Status, Spielordner). Relative Pfade
in den Datei-Tools beziehen sich auf diesen Spielordner (z. B. 'server.properties').
Änderungen an Konfigurationsdateien wirken bei den meisten Spielen erst nach
server_neustarten. datei_schreiben legt standardmäßig vorher eine .bak-Kopie an.
Vor Stoppen, Neustarten, Löschen oder Einstellungsänderungen kurz mit dem Nutzer
abstimmen, wenn er das nicht ausdrücklich verlangt hat — Spieler fliegen dabei raus.
"""

mcp = MCPServer("nitrado", instructions=ANWEISUNGEN)

LESEN = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
AENDERN = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
GEFAEHRLICH = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)


# ---------------------------------------------------------------- Hilfen

def _json(daten: Any) -> str:
    return json.dumps(daten, ensure_ascii=False, indent=2, default=str)


def _schreibschutz() -> None:
    if konfig.nur_lesen:
        raise ToolError("Der Server läuft im Nur-Lesen-Modus (NITRADO_NUR_LESEN=1).")


def _aufruf(funktion, *args, **kwargs):
    """Übersetzt Nitrado-Fehler in ToolErrors, die das Modell lesen kann."""
    if not konfig.token:
        raise ToolError("NITRADO_TOKEN ist nicht gesetzt. Siehe README, Abschnitt 'Token'.")
    try:
        return funktion(*args, **kwargs)
    except (NitradoFehler, rcon.RconFehler, OSError) as e:
        raise ToolError(str(e)) from e


def _zeit(wert: Any) -> Any:
    """Unix-Zeitstempel → lesbares Datum (lokale Zeit), sonst unverändert."""
    if isinstance(wert, (int, float)) and wert > 0:
        return datetime.fromtimestamp(wert).strftime("%Y-%m-%d %H:%M")
    return wert


GEHEIM = re.compile(r"pass|secret|token|_pw$", re.I)


def _maskieren(einst: dict) -> dict:
    """Werte, deren Schlüssel nach Passwort/Secret aussieht, nicht ausgeben."""
    return {
        k: _maskieren(v) if isinstance(v, dict) else ("***" if GEHEIM.search(k) and v else v)
        for k, v in einst.items()
    }


def _sichern(absolut: str, service_id: int | None) -> bool:
    """Kopiert eine vorhandene Serverdatei nach '<name>.bak'. False, wenn es sie nicht gibt."""
    ordner, name = posixpath.split(absolut)
    try:
        nitrado.post(nitrado.gs(service_id, "/file_server/copy"),
                     source_path=absolut, target_path=ordner, target_name=name + ".bak")
        return True
    except NitradoFehler:
        return False


def _groesse(n: int) -> str:
    for einheit in ("Bytes", "KB", "MB", "GB"):
        if n < 1024 or einheit == "GB":
            return f"{n:.0f} {einheit}" if einheit == "Bytes" else f"{n:.1f} {einheit}"
        n /= 1024
    return str(n)


def _server_ziel(ziel: str, dateiname: str, service_id: int | None) -> str:
    """Zielpfad auf dem Server. Endet ziel auf '/' oder hat die letzte Komponente keine
    Dateiendung (z. B. 'plugins'), gilt es als Ordner und der Dateiname wird angehängt."""
    letzte = posixpath.basename(ziel.rstrip("/"))
    if ziel.endswith("/") or not ziel.strip() or "." not in letzte:
        return nitrado.absolut(posixpath.join(ziel, dateiname) if ziel.strip() else dateiname, service_id)
    return nitrado.absolut(ziel, service_id)


def _dekodieren(inhalt: bytes) -> str:
    for kodierung in ("utf-8", "latin-1"):
        try:
            return inhalt.decode(kodierung)
        except UnicodeDecodeError:
            continue
    return inhalt.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- Server

@mcp.tool(annotations=LESEN)
def server_liste() -> str:
    """Alle Services, die das Token sieht (id, Typ, Name, Spiel, Status)."""
    def holen():
        return [
            {
                "service_id": s["id"],
                "typ": s.get("type"),
                "status": s.get("status"),
                "name": s.get("details", {}).get("name"),
                "spiel": s.get("details", {}).get("game"),
                "adresse": s.get("details", {}).get("address"),
                "slots": s.get("details", {}).get("slots"),
            }
            for s in nitrado.services()
        ]
    return _json(_aufruf(holen))


@mcp.tool(annotations=LESEN)
def server_status(service_id: int | None = None) -> str:
    """Status eines Gameservers: läuft/gestoppt, Spiel, Adresse, Spieler, Spielordner,
    verfügbare Funktionen. Passwörter werden nicht ausgegeben."""
    def holen():
        d = nitrado.details(service_id)
        gs = d.get("game_specific", {})
        query = d.get("query") or {}
        cred = d.get("credentials", {})
        return {
            "service_id": nitrado.service_id(service_id),
            "status": d.get("status"),
            "spiel": d.get("game_human") or d.get("game"),
            "adresse": f"{d.get('ip')}:{d.get('port')}",
            "rcon_port": d.get("rcon_port"),
            "query_port": d.get("query_port"),
            "slots": d.get("slots"),
            "arbeitsspeicher_mb": d.get("memory_mb"),
            "standort": d.get("location"),
            "spielordner": gs.get("path"),
            "log_dateien": gs.get("log_files"),
            "config_dateien": gs.get("config_files"),
            "funktionen": {k: v for k, v in (gs.get("features") or {}).items() if v},
            "spieler": {
                "online": query.get("player_current"),
                "max": query.get("player_max"),
                "namen": [p.get("name") for p in query.get("players") or []],
                "servername": query.get("server_name"),
                "version": query.get("version"),
            },
            "ftp": {k: v for k, v in (cred.get("ftp") or {}).items() if k != "password"},
            "mysql": {k: v for k, v in (cred.get("mysql") or {}).items() if k != "password"},
        }
    return _json(_aufruf(holen))


@mcp.tool(annotations=GEFAEHRLICH)
def server_neustarten(
    ingame_nachricht: str | None = None,
    grund: str | None = None,
    service_id: int | None = None,
) -> str:
    """Startet den Gameserver neu (startet ihn auch, wenn er gestoppt ist).
    ingame_nachricht: Text im Spielchat vor dem Neustart (falls das Spiel es kann).
    grund: Vermerk im restart.log."""
    _schreibschutz()
    antwort = _aufruf(nitrado.post, nitrado.gs(service_id, "/restart"),
                      message=grund or "Neustart über nitrado-mcp", restart_message=ingame_nachricht)
    return antwort.get("message", "Neustart ausgelöst.")


@mcp.tool(annotations=AENDERN)
def server_starten(service_id: int | None = None) -> str:
    """Startet einen gestoppten Gameserver (Nitrado nutzt dafür den Restart-Endpunkt)."""
    _schreibschutz()
    antwort = _aufruf(nitrado.post, nitrado.gs(service_id, "/restart"), message="Start über nitrado-mcp")
    return antwort.get("message", "Start ausgelöst.")


@mcp.tool(annotations=GEFAEHRLICH)
def server_stoppen(
    ingame_nachricht: str | None = None,
    grund: str | None = None,
    service_id: int | None = None,
) -> str:
    """Stoppt den Gameserver. ingame_nachricht erscheint vorher im Spielchat (falls möglich)."""
    _schreibschutz()
    antwort = _aufruf(nitrado.post, nitrado.gs(service_id, "/stop"),
                      message=grund or "Stopp über nitrado-mcp", stop_message=ingame_nachricht)
    return antwort.get("message", "Stopp ausgelöst.")


@mcp.tool(annotations=LESEN)
def statistik(stunden: int = 24, service_id: int | None = None) -> str:
    """Verlauf von Spielerzahl, CPU- und RAM-Auslastung der letzten Stunden."""
    return _json(_aufruf(nitrado.get, nitrado.gs(service_id, "/stats"), hours=stunden)["data"])


@mcp.tool(annotations=LESEN)
def aktivitaetslog(seite: int = 1, service_id: int | None = None) -> str:
    """Protokoll der Aktionen im Nitrado-Webinterface (wer hat wann was geändert)."""
    sid = _aufruf(nitrado.service_id, service_id)
    return _json(_aufruf(nitrado.get, f"/services/{sid}/logs", page=seite)["data"])


# ---------------------------------------------------------------- Einstellungen

@mcp.tool(annotations=LESEN)
def einstellungen_lesen(kategorie: str | None = None, service_id: int | None = None) -> str:
    """Die Einstellungen aus dem Nitrado-Webinterface (Reiter 'Einstellungen'),
    gruppiert nach Kategorie. Ohne kategorie: Übersicht aller Kategorien mit Werten.
    Passwörter werden als *** gezeigt. Achtung: bei vielen Spielen (z. B. Minecraft)
    stehen die eigentlichen Spieloptionen NICHT hier, sondern in Dateien wie
    server.properties — die mit datei_lesen/datei_schreiben bearbeiten."""
    def holen():
        try:
            einst = nitrado.get(nitrado.gs(service_id, "/settings"))["data"]["settings"]
        except (NitradoFehler, KeyError):
            einst = nitrado.details(service_id).get("settings", {})
        einst = einst.get("config", einst)
        if kategorie:
            if kategorie not in einst:
                raise NitradoFehler(f"Kategorie '{kategorie}' unbekannt. Vorhanden: {', '.join(einst)}")
            return _maskieren(einst[kategorie])
        return _maskieren(einst)
    return _json(_aufruf(holen))


@mcp.tool(annotations=AENDERN)
def einstellung_aendern(kategorie: str, schluessel: str, wert: str, service_id: int | None = None) -> str:
    """Setzt eine Einstellung im Nitrado-Webinterface (Kategorie/Schlüssel wie in
    einstellungen_lesen). Wirkt meist erst nach server_neustarten.
    Hinweis: Nitrado schreibt bei vielen Spielen Konfigurationsdateien aus diesen
    Einstellungen neu — dauerhafte Änderungen daher lieber hier als in der Datei."""
    _schreibschutz()
    _aufruf(nitrado.post, nitrado.gs(service_id, "/settings"), category=kategorie, key=schluessel, value=wert)
    return f"{kategorie}.{schluessel} = {wert!r} gesetzt. Für die Wirkung meist Neustart nötig."


# ---------------------------------------------------------------- Dateien

@mcp.tool(annotations=LESEN)
def dateien_liste(pfad: str | None = None, suche: str | None = None, service_id: int | None = None) -> str:
    """Inhalt eines Ordners auf dem Server. Ohne pfad: der Spielordner.
    Relative Pfade beziehen sich auf den Spielordner. suche filtert nach Namen."""
    def holen():
        ordner = nitrado.absolut(pfad, service_id)
        eintraege = nitrado.get(nitrado.gs(service_id, "/file_server/list"), dir=ordner, search=suche)["data"]["entries"]
        return {
            "ordner": ordner,
            "eintraege": [
                {"typ": e.get("type"), "name": e.get("name"), "pfad": e.get("path"),
                 "groesse": e.get("size"), "geaendert": _zeit(e.get("modified_at"))}
                for e in eintraege
            ],
        }
    return _json(_aufruf(holen))


@mcp.tool(annotations=LESEN)
def datei_lesen(pfad: str, max_zeichen: int = 100_000, service_id: int | None = None) -> str:
    """Liest eine Textdatei vom Server (z. B. 'server.properties', 'ops.json').
    Lange Dateien werden nach max_zeichen abgeschnitten; für Logs log_lesen nutzen."""
    def holen():
        absolut = nitrado.absolut(pfad, service_id)
        inhalt = nitrado.datei_herunterladen(absolut, service_id)
        if b"\x00" in inhalt[:4096]:
            return f"{absolut} ist eine Binärdatei ({len(inhalt)} Bytes) und wird nicht als Text gezeigt."
        text = _dekodieren(inhalt)
        if len(text) > max_zeichen:
            text = text[:max_zeichen] + f"\n… (abgeschnitten, insgesamt {len(text)} Zeichen)"
        return text
    return _aufruf(holen)


@mcp.tool(annotations=GEFAEHRLICH)
def datei_schreiben(pfad: str, inhalt: str, sicherung: bool = True, service_id: int | None = None) -> str:
    """Schreibt (überschreibt) eine Textdatei auf dem Server.
    sicherung=True legt vorher eine Kopie '<name>.bak' im selben Ordner an.
    Erst datei_lesen, dann den vollständigen neuen Inhalt schreiben."""
    _schreibschutz()
    def schreiben():
        absolut = nitrado.absolut(pfad, service_id)
        name = posixpath.basename(absolut)
        gesichert = sicherung and _sichern(absolut, service_id)
        nitrado.datei_hochladen(absolut, inhalt.encode("utf-8"), service_id)
        return f"{absolut} geschrieben ({len(inhalt.encode('utf-8'))} Bytes)" + (
            f", Sicherung: {name}.bak" if gesichert else "")
    return _aufruf(schreiben)


@mcp.tool(annotations=GEFAEHRLICH)
def datei_loeschen(pfad: str, service_id: int | None = None) -> str:
    """Löscht eine Datei oder einen Ordner (samt Inhalt) auf dem Server. Endgültig."""
    _schreibschutz()
    absolut = _aufruf(nitrado.absolut, pfad, service_id)
    if absolut.rstrip("/") == _aufruf(nitrado.spielpfad, service_id).rstrip("/"):
        raise ToolError("Der Spielordner selbst wird nicht gelöscht.")
    _aufruf(nitrado.delete, nitrado.gs(service_id, "/file_server/delete"), path=absolut)
    return f"{absolut} gelöscht."


@mcp.tool(annotations=AENDERN)
def ordner_anlegen(pfad: str, service_id: int | None = None) -> str:
    """Legt einen Ordner an (pfad = vollständiger Pfad des neuen Ordners)."""
    _schreibschutz()
    absolut = _aufruf(nitrado.absolut, pfad, service_id)
    eltern, name = posixpath.split(absolut)
    _aufruf(nitrado.post, nitrado.gs(service_id, "/file_server/mkdir"), path=eltern, name=name)
    return f"Ordner {absolut} angelegt."


@mcp.tool(annotations=AENDERN)
def datei_verschieben(quelle: str, ziel: str, service_id: int | None = None) -> str:
    """Verschiebt oder benennt eine Datei/einen Ordner um. ziel ist der vollständige neue Pfad."""
    _schreibschutz()
    q = _aufruf(nitrado.absolut, quelle, service_id)
    z = _aufruf(nitrado.absolut, ziel, service_id)
    ordner, name = posixpath.split(z)
    _aufruf(nitrado.post, nitrado.gs(service_id, "/file_server/move"),
            source_path=q, target_path=ordner, target_filename=name)
    return f"{q} → {z}"


@mcp.tool(annotations=AENDERN)
def datei_kopieren(quelle: str, ziel: str, service_id: int | None = None) -> str:
    """Kopiert eine Datei/einen Ordner. ziel ist der vollständige Pfad der Kopie."""
    _schreibschutz()
    q = _aufruf(nitrado.absolut, quelle, service_id)
    z = _aufruf(nitrado.absolut, ziel, service_id)
    ordner, name = posixpath.split(z)
    _aufruf(nitrado.post, nitrado.gs(service_id, "/file_server/copy"),
            source_path=q, target_path=ordner, target_name=name)
    return f"{q} kopiert nach {z}"


# ---------------------------------------------------------------- Binärdateien (Plugins, Welten …)

MAX_URL_BYTES = 512 * 1024 * 1024


def _hochladen_mit_sicherung(absolut: str, daten: bytes, sicherung: bool, service_id: int | None) -> str:
    gesichert = sicherung and _sichern(absolut, service_id)
    nitrado.datei_hochladen(absolut, daten, service_id)
    return f"{absolut} hochgeladen ({_groesse(len(daten))})" + (
        f", vorherige Version gesichert als {posixpath.basename(absolut)}.bak" if gesichert else "")


@mcp.tool(annotations=GEFAEHRLICH)
def datei_hochladen(lokaler_pfad: str, ziel: str = "", sicherung: bool = False,
                    service_id: int | None = None) -> str:
    """Lädt eine beliebige Datei (auch binär, z. B. ein Plugin-.jar) vom Rechner, auf dem
    dieser MCP läuft, auf den Server. ziel: Ordner (z. B. 'plugins') oder voller Zielpfad;
    leer = Spielordner. Gleichnamige Dateien werden überschrieben; sicherung=True legt
    vorher '<name>.bak' an. Plugins/Mods werden erst nach server_neustarten geladen."""
    _schreibschutz()

    def hochladen():
        from pathlib import Path

        quelle = Path(lokaler_pfad).expanduser()
        if not quelle.is_file():
            raise NitradoFehler(f"Lokale Datei nicht gefunden: {quelle}")
        absolut = _server_ziel(ziel, quelle.name, service_id)
        return _hochladen_mit_sicherung(absolut, quelle.read_bytes(), sicherung, service_id)
    return _aufruf(hochladen)


def _dateiname_aus_antwort(antwort, url: str) -> str:
    from urllib.parse import unquote, urlparse

    cd = antwort.headers.get("content-disposition", "")
    treffer = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    if treffer:
        return posixpath.basename(unquote(treffer.group(1).strip()))
    for kandidat in (str(antwort.url), url):
        name = posixpath.basename(unquote(urlparse(kandidat).path))
        if name:
            return name
    raise NitradoFehler("Dateiname nicht ermittelbar — bitte im ziel einen vollen Dateipfad angeben.")


@mcp.tool(annotations=GEFAEHRLICH)
def datei_von_url(url: str, ziel: str = "plugins", sicherung: bool = False,
                  service_id: int | None = None) -> str:
    """Lädt eine Datei aus dem Internet herunter und legt sie direkt auf den Server —
    z. B. ein Plugin von Modrinth, Hangar oder GitHub-Releases (direkter Download-Link
    auf die .jar, keine Webseite). ziel: Ordner (Standard 'plugins') oder voller Zielpfad.
    Nur Quellen nutzen, denen der Nutzer vertraut. Danach meist server_neustarten."""
    _schreibschutz()

    def holen():
        import httpx

        if not url.lower().startswith(("https://", "http://")):
            raise NitradoFehler("Nur http(s)-Links werden unterstützt.")
        try:
            with nitrado.transfer.stream("GET", url, headers={"User-Agent": "nitrado-mcp"}) as antwort:
                antwort.raise_for_status()
                if "text/html" in antwort.headers.get("content-type", ""):
                    raise NitradoFehler(
                        "Der Link liefert eine Webseite, keine Datei. Bitte den direkten Download-Link nehmen.")
                daten = bytearray()
                for teil in antwort.iter_bytes():
                    daten += teil
                    if len(daten) > MAX_URL_BYTES:
                        raise NitradoFehler(f"Datei größer als {_groesse(MAX_URL_BYTES)} — abgebrochen.")
                name = _dateiname_aus_antwort(antwort, url)
        except httpx.HTTPError as e:
            raise NitradoFehler(f"Download von {url} fehlgeschlagen: {e}") from e
        absolut = _server_ziel(ziel, name, service_id)
        return _hochladen_mit_sicherung(absolut, bytes(daten), sicherung, service_id)
    return _aufruf(holen)


@mcp.tool(annotations=AENDERN)
def datei_herunterladen(pfad: str, lokaler_pfad: str = "~/Downloads", ueberschreiben: bool = False,
                        service_id: int | None = None) -> str:
    """Lädt eine Datei vom Server auf den Rechner, auf dem dieser MCP läuft (auch binär).
    lokaler_pfad: Ordner (Standard ~/Downloads) oder voller Dateipfad. Vorhandene lokale
    Dateien werden nur mit ueberschreiben=True ersetzt. Ordner gehen nicht am Stück."""
    def holen():
        from pathlib import Path

        absolut = nitrado.absolut(pfad, service_id)
        ziel = Path(lokaler_pfad).expanduser()
        if ziel.is_dir() or lokaler_pfad.endswith(("/", "\\")):
            ziel = ziel / posixpath.basename(absolut)
        if ziel.exists() and not ueberschreiben:
            raise NitradoFehler(f"{ziel} existiert schon (ueberschreiben=True zum Ersetzen).")
        daten = nitrado.datei_herunterladen(absolut, service_id)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(daten)
        return f"{absolut} → {ziel} ({_groesse(len(daten))})"
    return _aufruf(holen)


# ---------------------------------------------------------------- Konsole & Logs

def _ftproot(service_id: int | None) -> str:
    """Wurzel, auf die sich game_specific.log_files/config_files beziehen.
    Beispiel: Spielordner /games/<id>/ftproot/minecraftbukkit/ → /games/<id>/ftproot"""
    spiel = nitrado.spielpfad(service_id).rstrip("/")
    if "/ftproot" in spiel:
        return spiel[: spiel.index("/ftproot") + len("/ftproot")]
    return posixpath.dirname(spiel)


def _log_kandidaten(service_id: int | None) -> list[str]:
    """Mögliche Server-Logs, das wahrscheinlichste zuerst (…/latest.log vor alten Logs)."""
    eintraege = nitrado.details(service_id, frisch=False).get("game_specific", {}).get("log_files") or []
    pfade = []
    for e in eintraege:
        p = e if isinstance(e, str) else (e.get("path") if isinstance(e, dict) else None)
        if p:
            pfade.append(p if p.startswith("/") else posixpath.join(_ftproot(service_id), p))
    pfade.append(nitrado.absolut("logs/latest.log", service_id))  # Minecraft-Standard
    pfade.sort(key=lambda p: (not p.endswith("latest.log"), "fml" in p.lower()))
    return list(dict.fromkeys(pfade))


@mcp.tool(annotations=LESEN)
def log_lesen(zeilen: int = 100, pfad: str | None = None, filter: str | None = None,
              service_id: int | None = None) -> str:
    """Die letzten Zeilen eines Logs. Ohne pfad: das Server-Log des Spiels
    (bei Minecraft logs/latest.log). filter: nur Zeilen, die diesen Text enthalten."""
    def holen():
        kandidaten = [nitrado.absolut(pfad, service_id)] if pfad else _log_kandidaten(service_id)
        letzter_fehler = None
        for datei in kandidaten:
            try:
                roh = nitrado.datei_ende(datei, max(4096, zeilen * 400), service_id)
                break
            except NitradoFehler as e:
                letzter_fehler = e
        else:
            raise NitradoFehler(f"Kein Log gefunden ({', '.join(kandidaten)}): {letzter_fehler}")
        text_zeilen = _dekodieren(roh).splitlines()
        if filter:
            text_zeilen = [z for z in text_zeilen if filter.lower() in z.lower()]
        return f"# {datei}\n" + "\n".join(text_zeilen[-zeilen:])
    return _aufruf(holen)


def _rcon_passwort(service_id: int | None) -> str | None:
    if konfig.rcon_passwort:
        return konfig.rcon_passwort
    try:
        props = _dekodieren(nitrado.datei_herunterladen(nitrado.absolut("server.properties", service_id), service_id))
    except NitradoFehler:
        return None
    werte = dict(re.findall(r"^\s*([\w.\-]+)\s*=\s*(.*?)\s*$", props, re.M))
    if werte.get("enable-rcon", "").lower() == "true":
        return werte.get("rcon.password") or None
    return None


@mcp.tool(annotations=GEFAEHRLICH)
def konsole_befehl(befehl: str, service_id: int | None = None) -> str:
    """Schickt einen Befehl an die Spielkonsole, z. B. 'say Hallo', 'whitelist add Name',
    'op Name', 'time set day' (bei Minecraft ohne führenden Schrägstrich).
    Weg 1: Nitrado-API (Antwort des Spiels erscheint dann im Log → danach log_lesen).
    Weg 2 (Fallback): RCON, wenn eingerichtet — dann kommt die Antwort direkt zurück."""
    _schreibschutz()
    befehl = befehl.strip().lstrip("/")
    fehler_api = None
    try:
        antwort = _aufruf(nitrado.post, nitrado.gs(service_id, "/app_server/command"), command=befehl)
        return f"Per Nitrado-API gesendet: {befehl}\n{antwort.get('message', '')}".strip()
    except ToolError as e:
        fehler_api = str(e)

    def ueber_rcon():
        passwort = _rcon_passwort(service_id)
        if not passwort:
            raise NitradoFehler(
                f"Nitrado-API lehnte ab ({fehler_api}) und RCON ist nicht eingerichtet. "
                "Für Minecraft: in server.properties enable-rcon=true und ein rcon.password "
                "setzen, Server neu starten (oder NITRADO_RCON_PASSWORT angeben).")
        d = nitrado.details(service_id, frisch=False)
        port = d.get("rcon_port") or 25575
        ausgabe = rcon.befehl(d["ip"], int(port), passwort, befehl)
        return f"Per RCON gesendet: {befehl}\nAntwort: {ausgabe or '(leer)'}"
    return _aufruf(ueber_rcon)


@mcp.tool(annotations=LESEN)
def konsole_ausgabe(service_id: int | None = None) -> str:
    """Die letzten Zeilen der Live-Konsole über die Nitrado-API. Bei vielen Servern
    (z. B. Minecraft) nicht verfügbar ('Application Server ist nicht erreichbar') —
    dann log_lesen benutzen; Antworten auf konsole_befehl stehen dort."""
    def holen():
        daten = nitrado.get(nitrado.gs(service_id, "/app_server"), command="")
        return _json(daten.get("data", daten))
    return _aufruf(holen)


# ---------------------------------------------------------------- MySQL

@mcp.tool(annotations=GEFAEHRLICH)
def mysql_abfrage(sql: str, max_zeilen: int = 200, service_id: int | None = None) -> str:
    """Führt eine SQL-Anweisung auf der MySQL-Datenbank aus, die Nitrado zum Server
    mitliefert (Zugangsdaten kommen automatisch aus der API).
    SELECT/SHOW liefern Zeilen; ändernde Anweisungen werden sofort committet."""
    erstes_wort = sql.strip().split(None, 1)[0].upper() if sql.strip() else ""
    if erstes_wort not in ("SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN"):
        _schreibschutz()

    def ausfuehren():
        import pymysql

        m = (nitrado.details(service_id).get("credentials") or {}).get("mysql") or {}
        if not m.get("hostname"):
            raise NitradoFehler("Dieser Server hat keine MySQL-Datenbank (credentials.mysql fehlt).")
        verbindung = pymysql.connect(
            host=m["hostname"], port=int(m.get("port") or 3306), user=m["username"],
            password=m["password"], database=m.get("database"), connect_timeout=10,
            cursorclass=pymysql.cursors.DictCursor, autocommit=True,
        )
        with verbindung, verbindung.cursor() as cur:
            anzahl = cur.execute(sql)
            if cur.description:
                zeilen = cur.fetchmany(max_zeilen)
                return {"zeilen": zeilen, "anzahl_gezeigt": len(zeilen), "gekuerzt": anzahl > len(zeilen)}
            return {"betroffene_zeilen": anzahl}

    try:
        return _json(_aufruf(ausfuehren))
    except ToolError:
        raise
    except Exception as e:  # pymysql-Fehler lesbar weitergeben
        raise ToolError(f"MySQL: {e}") from e


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
