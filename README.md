# Störmelder

Störmelder sammelt alle Statusmeldungen deiner Home-Assistant-Installation an einer Stelle, schickt sie als Push-Nachricht an die Companion App und zeigt sie in einem Badge mit Popup im Dashboard-Header.

## Was überwacht wird

| Kategorie | Problem, wenn | Gemeldet |
| --- | --- | --- |
| Integrationen | Einrichtung fehlgeschlagen, Neuversuch, Migrationsfehler, nicht geladen, neue Anmeldung nötig | sofort |
| Gerätefehler | `binary_sensor` mit Geräteklasse `problem` ist an | sofort |
| Reparaturen | offener Eintrag unter Einstellungen → Reparaturen | sofort |
| Nicht verfügbar | Entität länger als die Wartezeit `unavailable` (Standard 15 min) | sofort |
| Batterie | Geräteklasse `battery` unter der Schwelle (Standard 20 %) oder „niedrig“ | Tageszusammenfassung |
| Updates | `update.*` (Core, OS, Supervisor, Add-ons, HACS, Firmware) und bestätigte Zählsensoren, z. B. TouchKio-Pakete | Tageszusammenfassung |

Fällt eine ganze Integration aus, meldet Störmelder nur die Integration, nicht zusätzlich jede ihrer Entitäten. Mehr als drei Sofort-Meldungen derselben Integration innerhalb von 30 Sekunden kommen als eine Nachricht.

## Installation

1. HACS → Integrationen → ⋮ → Benutzerdefinierte Repositories → `https://github.com/BeGiBue/stoermelder`, Typ „Integration“.
2. „Störmelder“ herunterladen und Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → Integration hinzufügen → „Störmelder“.

Voraussetzung: Home Assistant 2026.2 oder neuer.

## Einrichtung

1. **Integrationen wählen**: Alle sind vorausgewählt. Was du abwählst, gilt als „nicht überwachen“.
2. **Benachrichtigung**: einen oder mehrere `notify.mobile_app_*`-Dienste, die Uhrzeit der Tageszusammenfassung und den Pfad des Dashboards, auf dem der Badge liegt (z. B. `/lovelace/0`).

Alles Weitere steht im Options-Dialog (Integration → Konfigurieren): Integrationen, Geräte ausschließen, Wartezeit und Batterie-Schwelle, Update-Quellen, Benachrichtigung.

### Neue Integrationen und Update-Sensoren

Kommt eine neue Integration dazu, legt Störmelder einen Eintrag unter **Einstellungen → Reparaturen** an: „Überwachen“ oder „Nicht überwachen“. Genauso fragt Störmelder bei Sensoren nach, die nach einem Update-Zähler aussehen (Name enthält „update“, „upgrade“ oder „Aktualisierung“). Erst nach deiner Bestätigung zählt ein Wert über 0 als Update.

## Badge im Dashboard

Der Badge wird automatisch geladen. Im Dashboard-Editor unter „Badge hinzufügen“ → „Störmelder“ wählen oder per YAML:

```yaml
badges:
  - type: custom:stoermelder-badge
    show_when_ok: false  # optional; true zeigt den Badge auch ohne Meldungen
```

Ein Klick öffnet das Popup mit allen Meldungen, nach Kategorie gruppiert. Ein Klick auf eine Meldung führt zur passenden Seite in Home Assistant. Admins können jede Meldung 24 h stummschalten oder die Stummschaltung aufheben.

## Push-Nachrichten

- **Sofort**: Integrationsfehler, Gerätefehler, Reparaturen, nicht verfügbare Entitäten. Buttons: „24 h stummschalten“ und „Home Assistant öffnen“ (öffnet das Dashboard mit geöffnetem Popup).
- **Entwarnung**: Ist ein Problem behoben, ersetzt „Behoben: …“ die ursprüngliche Nachricht.
- **Tageszusammenfassung**: Batterie und Updates zur eingestellten Uhrzeit, nur wenn es etwas zu melden gibt.

Nach einem Neustart werden bereits gemeldete Probleme nicht erneut gemeldet.

## Entitäten

| Entität | Inhalt |
| --- | --- |
| `sensor.stoermelder_offene_probleme` | Anzahl offener, nicht stummgeschalteter Meldungen; Attribut `severity` (`ok`, `info`, `warning`, `critical`) |
| `sensor.stoermelder_integrationen`, `_geraetefehler`, `_reparaturen`, `_nicht_verfuegbar`, `_batterie`, `_updates` | Anzahl je Kategorie; Attribut `muted` |
| `binary_sensor.stoermelder_<integration>` | an, wenn die Integration oder eine ihrer Entitäten eine offene Meldung hat |

Die Attribute werden nicht im Recorder gespeichert.

## WebSocket-API

| Befehl | Parameter |
| --- | --- |
| `stoermelder/subscribe` | – (liefert die Liste und danach jede Änderung) |
| `stoermelder/mute` | `key`, optional `hours` (Standard 24), nur Admins |
| `stoermelder/unmute` | `key`, nur Admins |

## Entwicklung

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt ruff
ruff check . && pytest
```

## Lizenz

Unabhängiges Community-Projekt ohne Verbindung zu Home Assistant. Lizenz: [AGPL-3.0-only](https://github.com/BeGiBue/stoermelder/blob/main/LICENSE).
