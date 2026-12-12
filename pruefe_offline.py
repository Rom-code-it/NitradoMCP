"""Offline-Test ohne echten Server: ersetzt Nitrado durch einen Fake (httpx.MockTransport)
und ruft die Tools über den MCP-Server auf.

    uv run pruefe_offline.py
"""

from __future__ import annotations

import asyncio
import json
import os
from urllib.parse import parse_qsl

os.environ["NITRADO_TOKEN"] = "test-token"
os.environ.pop("NITRADO_SERVICE_ID", None)
os.environ.pop("NITRADO_NUR_LESEN", None)

import httpx  # noqa: E402

import server  # noqa: E402

SPIELORDNER = "/games/ni1_1/ftproot/minecraft"
DATEIEN = {f"{SPIELORDNER}/server.properties": b"motd=Alt\nenable-rcon=false\n",
           f"{SPIELORDNER}/logs/latest.log": b"".join(f"[12:00:{i:02d}] Zeile {i}\n".encode() for i in range(60))}
AUFRUFE: list[str] = []


def api(request: httpx.Request) -> httpx.Response:
    assert request.headers["Authorization"] == "Bearer test-token"
    p, q = request.url.path, request.url.params
    AUFRUFE.append(f"{request.method} {p}")
    form = dict(parse_qsl(request.content.decode()))
    ok = lambda data=None, msg="ok": httpx.Response(200, json={"status": "success", "message": msg, "data": data or {}})  # noqa: E731
    if p == "/services":
        return ok({"services": [{"id": 42, "type": "gameserver", "status": "active",
                                 "details": {"name": "Test", "game": "Minecraft"}}]})
    if p == "/services/42/gameservers":
        return ok({"gameserver": {"status": "started", "ip": "127.0.0.1", "port": 25565, "rcon_port": 25575,
                                  "game_specific": {"path": SPIELORDNER + "/", "log_files": [], "features": {"has_rcon": True}},
                                  "credentials": {"ftp": {"hostname": "ftp", "username": "u", "password": "GEHEIM"}},
                                  "settings": {"config": {"general": {"motd": "Alt"}}}}})
    if p.endswith("/file_server/list"):
        return ok({"entries": [{"type": "file", "name": "server.properties", "path": q["dir"] + "/server.properties", "size": 10}]})
    if p.endswith("/file_server/download"):
        return ok({"token": {"url": "https://fs.test/download/", "token": "dl:" + q["file"]}})
    if p.endswith("/file_server/seek"):
        return httpx.Response(400, json={"status": "error", "message": "seek nicht im Fake"})
    if p.endswith("/file_server/upload"):
        return ok({"token": {"url": "https://fs.test/upload/", "token": "ul:" + form["path"] + "/" + form["file"]}})
    if p.endswith("/file_server/copy") or p.endswith("/restart") or p.endswith("/settings"):
        return ok(msg="erledigt")
    if p.endswith("/app_server/command"):
        return ok(msg="Command successfully sent to the application server")
    return httpx.Response(404, json={"status": "error", "message": f"unbekannt: {p}"})


def transfer(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/download/":
        return httpx.Response(200, content=DATEIEN[request.url.params["token"][3:]])
    if request.url.path == "/upload/":
        assert request.headers["content-type"] == "application/binary"
        DATEIEN[request.headers["token"][3:]] = request.content
        return httpx.Response(200, json={"status": "success"})
    if request.url.host == "plugins.test":
        if request.url.path == "/seite":
            return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>")
        if request.url.path == "/weiter":
            return httpx.Response(302, headers={"location": "https://plugins.test/dl/Cool%20Plugin-1.2.jar"})
        return httpx.Response(200, headers={"content-type": "application/java-archive"}, content=JAR)
    return httpx.Response(404)


JAR = bytes(range(256)) * 40  # binär, mit Nullbytes


server.nitrado._http = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(api),
                                    headers=server.nitrado._http.headers)
server.nitrado.transfer = httpx.Client(transport=httpx.MockTransport(transfer), follow_redirects=True)


async def tool(name: str, **args) -> str:
    try:
        ergebnis = await server.mcp.call_tool(name, args)
    except Exception as e:  # ToolError → als Text zurück, damit Tests die Meldung prüfen können
        return f"FEHLER: {e}"
    inhalt = ergebnis[0] if isinstance(ergebnis, tuple) else ergebnis
    if hasattr(inhalt, "content"):
        inhalt = inhalt.content
    return "\n".join(getattr(c, "text", str(c)) for c in inhalt)


async def main() -> None:
    namen = sorted(t.name for t in await server.mcp.list_tools())
    print("Tools:", ", ".join(namen))

    status = json.loads(await tool("server_status"))
    assert status["service_id"] == 42 and status["spielordner"].startswith(SPIELORDNER)
    assert "GEHEIM" not in json.dumps(status), "Passwort darf nicht ausgegeben werden"

    assert "motd=Alt" in await tool("datei_lesen", pfad="server.properties")
    print(await tool("datei_schreiben", pfad="server.properties", inhalt="motd=Neu\n"))
    assert DATEIEN[f"{SPIELORDNER}/server.properties"] == b"motd=Neu\n"

    log = await tool("log_lesen", zeilen=3)
    assert log.splitlines()[-1].endswith("Zeile 59") and len(log.splitlines()) == 4

    assert "application server" in await tool("konsole_befehl", befehl="/say hallo")
    assert json.loads(await tool("dateien_liste"))["eintraege"][0]["name"] == "server.properties"
    print(await tool("einstellung_aendern", kategorie="general", schluessel="motd", wert="x"))
    print(await tool("server_neustarten", ingame_nachricht="Gleich Neustart"))

    # Binärdateien
    import tempfile
    from pathlib import Path
    tmp = Path(tempfile.mkdtemp())
    (tmp / "Mein.jar").write_bytes(JAR)
    print(await tool("datei_hochladen", lokaler_pfad=str(tmp / "Mein.jar"), ziel="plugins"))
    assert DATEIEN[f"{SPIELORDNER}/plugins/Mein.jar"] == JAR
    print(await tool("datei_von_url", url="https://plugins.test/weiter"))
    assert DATEIEN[f"{SPIELORDNER}/plugins/Cool Plugin-1.2.jar"] == JAR
    assert "Webseite" in await tool("datei_von_url", url="https://plugins.test/seite")
    print(await tool("datei_herunterladen", pfad="plugins/Mein.jar", lokaler_pfad=str(tmp / "zurueck")+"/"))
    assert (tmp / "zurueck" / "Mein.jar").read_bytes() == JAR
    assert "existiert schon" in await tool("datei_herunterladen", pfad="plugins/Mein.jar", lokaler_pfad=str(tmp / "zurueck"))

    server.konfig.nur_lesen = True
    try:
        gesperrt = await tool("server_stoppen")
        assert "Nur-Lesen" in gesperrt, gesperrt
    except Exception as e:  # je nach SDK-Version Exception statt Fehler-Ergebnis
        assert "Nur-Lesen" in str(e), e
    print("Aufrufe:", *AUFRUFE, sep="\n  ")
    print("\nAlle Offline-Prüfungen bestanden.")


asyncio.run(main())
