# NitradoMCP

Ein kleiner [MCP](https://modelcontextprotocol.io)-Server, mit dem Claude (Desktop oder Code)
einen bei **Nitrado** gemieteten Gameserver verwalten kann – z. B. einen Minecraft-Server.

Er nutzt die offizielle Nitrado-API und kann:

| Bereich | Tools |
|---|---|
| Server | `server_liste`, `server_status`, `server_starten`, `server_stoppen`, `server_neustarten`, `statistik`, `aktivitaetslog` |
| Einstellungen (Webinterface) | `einstellungen_lesen`, `einstellung_aendern` |
| Dateien (Text) | `dateien_liste`, `datei_lesen`, `datei_schreiben` (mit `.bak`-Sicherung), `datei_kopieren`, `datei_verschieben`, `datei_loeschen`, `ordner_anlegen` |
| Dateien (binär, z. B. Plugins) | `datei_hochladen` (vom eigenen Rechner), `datei_von_url` (direkt aus dem Internet), `datei_herunterladen` (auf den eigenen Rechner) |
| Konsole & Logs | `konsole_befehl` (Nitrado-API, Fallback RCON), `konsole_ausgabe`, `log_lesen` |
| Datenbank | `mysql_abfrage` (die MySQL-Datenbank, die Nitrado zum Server mitliefert) |

Relative Dateipfade (z. B. `server.properties`) beziehen sich auf den Spielordner des Servers.

> ⚠️ Das Tool kann Dateien überschreiben/löschen und den Server stoppen. Wer nur schauen
> will, setzt `NITRADO_NUR_LESEN=1`.

---

## 1. Nitrado-Token besorgen

1. Im Nitrado-Webinterface einloggen → **Mein Account** → **Developer Portal**
   (bzw. „Long-Life Token“).
2. Neues Long-Life-Token anlegen, Scope **`service`** auswählen.
3. Token kopieren – es wird gleich als `NITRADO_TOKEN` eingetragen. **Nicht weitergeben**,
   es erlaubt den vollen Zugriff auf deine Server.

Hast du mehrere Gameserver, brauchst du zusätzlich die **Service-ID** (steht in der URL des
Webinterfaces oder kommt aus dem Tool `server_liste`) als `NITRADO_SERVICE_ID`.

## 2. Voraussetzungen installieren

Benötigt wird nur [uv](https://docs.astral.sh/uv/) (installiert Python automatisch) und Git.

**macOS** (Terminal):

```bash
brew install uv git
```

(ohne Homebrew: `curl -LsSf https://astral.sh/uv/install.sh | sh`)

**Windows** (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
winget install --id Git.Git -e
```

Danach PowerShell neu öffnen. `uv --version` muss funktionieren.

## 3. Projekt holen

**macOS**

```bash
git clone <repo-url> ~/NitradoMCP
cd ~/NitradoMCP
uv sync
```

**Windows**

```powershell
git clone <repo-url> $HOME\NitradoMCP
cd $HOME\NitradoMCP
uv sync
```

> Liegt der Ordner in iCloud/OneDrive/Dropbox, die Umgebung **außerhalb** ablegen, sonst
> zerlegt der Sync sie: vor `uv sync` die Variable `UV_PROJECT_ENVIRONMENT` setzen, z. B.
> macOS `export UV_PROJECT_ENVIRONMENT=$HOME/.venvs/NitradoMCP`,
> Windows `$env:UV_PROJECT_ENVIRONMENT="$HOME\.venvs\NitradoMCP"` – und denselben Wert
> unten in der Konfiguration unter `env` eintragen.

Optionaler Selbsttest ohne Server: `uv run pruefe_offline.py`

## 4. In Claude eintragen

Den vollständigen Pfad zu `uv` herausfinden (die Claude-App kennt den Shell-PATH nicht):
macOS `which uv` (meist `/opt/homebrew/bin/uv`), Windows `where.exe uv`
(meist `C:\Users\<Name>\.local\bin\uv.exe`).

### Claude Desktop

Einstellungen → Entwickler → **Konfiguration bearbeiten**, oder die Datei direkt öffnen:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

**macOS-Beispiel**

```json
{
  "mcpServers": {
    "nitrado": {
      "command": "/opt/homebrew/bin/uv",
      "args": ["run", "--quiet", "--project", "/Users/DEINNAME/NitradoMCP",
               "/Users/DEINNAME/NitradoMCP/server.py"],
      "env": {
        "NITRADO_TOKEN": "dein-token"
      }
    }
  }
}
```

**Windows-Beispiel** (Backslashes doppelt!)

```json
{
  "mcpServers": {
    "nitrado": {
      "command": "C:\\Users\\DEINNAME\\.local\\bin\\uv.exe",
      "args": ["run", "--quiet", "--project", "C:\\Users\\DEINNAME\\NitradoMCP",
               "C:\\Users\\DEINNAME\\NitradoMCP\\server.py"],
      "env": {
        "NITRADO_TOKEN": "dein-token"
      }
    }
  }
}
```

Claude Desktop danach komplett beenden und neu starten.

### Claude Code

```bash
claude mcp add nitrado -s user -e NITRADO_TOKEN=dein-token -- uv run --quiet --project /pfad/zu/NitradoMCP /pfad/zu/NitradoMCP/server.py
```

(Windows: dieselbe Zeile in PowerShell mit Windows-Pfaden.)

## 5. Weitere Einstellungen (alle optional, unter `env`)

| Variable | Bedeutung |
|---|---|
| `NITRADO_SERVICE_ID` | Welcher Server, falls das Token mehrere sieht |
| `NITRADO_RCON_PASSWORT` | RCON-Passwort für `konsole_befehl`, falls die Nitrado-API den Befehl nicht annimmt. Ohne Angabe wird `rcon.password` aus `server.properties` gelesen (Minecraft: `enable-rcon=true`) |
| `NITRADO_NUR_LESEN` | `1` = nur lesende Tools erlaubt |

Für Tests auf der Kommandozeile kann man die Werte auch in eine `.env` im Projektordner
schreiben (Vorlage: `.env.example`; die Datei wird nicht eingecheckt).

## 6. Beispiele für Anfragen an Claude

- „Wie ist der Status meines Servers und wer ist online?“
- „Setz in der server.properties die Sichtweite auf 12 und starte den Server neu, kündige es vorher im Chat an.“
- „Schreib ‚Neustart in 5 Minuten‘ in den Chat.“ / „Füge Spieler XY zur Whitelist hinzu.“
- „Zeig mir die letzten 50 Zeilen vom Log, nur Fehler.“
- „Welche Tabellen liegen in der MySQL-Datenbank?“
- „Lad ~/Downloads/MeinPlugin.jar in den plugins-Ordner und starte den Server neu.“
- „Installier das Plugin von diesem Link: https://…/plugin.jar“ (direkter Download-Link, keine Webseite)
- „Hol mir die config.yml von Plugin X in meinen Downloads-Ordner.“

## Hinweise

- **Plugins/Mods** werden erst nach einem Neustart geladen. Nur Dateien aus
  vertrauenswürdigen Quellen hochladen – ein Plugin hat vollen Zugriff auf den Server.
- `datei_hochladen` und `datei_herunterladen` arbeiten mit dem Dateisystem des Rechners,
  auf dem der MCP läuft (also deinem Mac/PC). `datei_von_url` lädt höchstens 512 MB.

- Nitrado überschreibt bei manchen Spielen Konfigurationsdateien aus den
  Webinterface-Einstellungen. Wenn eine Dateiänderung nach dem Neustart wieder weg ist,
  stattdessen `einstellung_aendern` benutzen.
- Fehlende Berechtigungen des Tokens zeigen sich als „Nitrado 403“.
- Dieses Projekt ist nicht mit Nitrado verbunden oder von Nitrado unterstützt.

## Lizenz

MIT – siehe [LICENSE](LICENSE).
