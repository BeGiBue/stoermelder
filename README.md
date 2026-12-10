# Störmelder

Störmelder sammelt die Statusmeldungen deiner Home-Assistant-Installation an einer Stelle. Neue Probleme kommen als Push-Nachricht in die Companion App, und ein Badge im Dashboard-Header zeigt alle offenen Meldungen in einem Popup.

## Was überwacht wird

| Kategorie | Problem, wenn | Gemeldet |
| --- | --- | --- |
| Integrationen | Einrichtung fehlgeschlagen, Neuversuch, Migrationsfehler, nicht geladen, neue Anmeldung nötig | sofort |
| Gerätefehler | `binary_sensor` mit Geräteklasse `problem` ist an | sofort |
| Reparaturen | offener Eintrag unter Einstellungen → Reparaturen | sofort |
| Nicht verfügbar | Entität länger als die Wartezeit `unavailable` (Standard 15 min) | sofort |
| Batterie | Geräteklasse `battery` unter der Schwelle (Standard 20 %) oder „niedrig“ | Tageszusammenfassung |
| Updates | `update.*` (Core, OS, Supervisor, Add-ons, HACS, Firmware) und bestätigte Zählsensoren, z. B. TouchKio-Pakete | Tageszusammenfassung |

Fällt eine ganze Integration aus, meldet Störmelder nur die Integration und nicht jede ihrer Entitäten einzeln. Kommen innerhalb von 30 Sekunden mehr als drei Sofort-Meldungen derselben Integration, fasst Störmelder sie in einer Nachricht zusammen.

## Installation

1. Repository im Marketplace öffnen und „Störmelder“ installieren:

   [![Im Marketplace öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=BeGiBue&repository=stoermelder&category=integration)

   Ohne Button: Einstellungen → Marketplace, oben rechts „Add from link“ und `BeGiBue/stoermelder` eintragen. Der Marketplace braucht dafür eine Verbindung zu GitHub. Vor Home Assistant 2026.11 führt derselbe Button zu HACS.
2. Home Assistant neu starten, wenn der Marketplace unter Reparaturen dazu auffordert.
3. Integration hinzufügen:

   [![Integration hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=stoermelder)

Du brauchst Home Assistant 2026.2 oder neuer.

## Einrichtung

Im ersten Schritt wählst du die Integrationen. Alle sind vorausgewählt; was du abwählst, überwacht Störmelder nicht. Im zweiten Schritt legst du fest, an welche `notify.mobile_app_*`-Dienste die Nachrichten gehen, wann die Tageszusammenfassung kommt und auf welchem Dashboard der Badge liegt (z. B. `/lovelace/0`).

Später änderst du alles im Options-Dialog (Integration → Konfigurieren). Dort kannst du auch einzelne Geräte ausschließen, Wartezeit und Batterie-Schwelle anpassen und Update-Quellen ein- oder ausschalten.

### Neue Integrationen und Update-Sensoren

Kommt eine neue Integration dazu, fragt Störmelder unter Einstellungen → Reparaturen, ob sie überwacht werden soll. Dieselbe Frage kommt für Sensoren, deren Name „update“, „upgrade“ oder „Aktualisierung“ enthält und die nach einem Update-Zähler aussehen. Erst wenn du zustimmst, gilt ein Wert über 0 als verfügbares Update.

## Badge im Dashboard

Das Badge-Modul lädt Störmelder selbst, du musst keine Ressource anlegen. Im Dashboard-Editor wählst du unter „Badge hinzufügen“ den Eintrag „Störmelder“, oder du trägst ihn per YAML ein:

```yaml
badges:
  - type: custom:stoermelder-badge
    show_when_ok: false  # optional; true zeigt den Badge auch ohne Meldungen
```

Ein Klick auf den Badge öffnet das Popup mit allen Meldungen, nach Kategorie gruppiert. Jede Meldung verlinkt auf die passende Seite in Home Assistant. Admins können eine Meldung im Popup für 24 Stunden stummschalten oder die Stummschaltung wieder aufheben.

## Push-Nachrichten

Integrationsfehler, Gerätefehler, Reparaturen und nicht verfügbare Entitäten meldet Störmelder sofort. Jede dieser Nachrichten hat zwei Buttons: „24 h stummschalten“ und „Home Assistant öffnen“. Der zweite öffnet das Dashboard mit bereits geöffnetem Popup.

Ist ein Problem behoben, ersetzt eine Nachricht „Behoben: …“ die ursprüngliche. Batterie- und Update-Meldungen kommen gesammelt zur eingestellten Uhrzeit, aber nur, wenn es etwas zu melden gibt. Nach einem Neustart meldet Störmelder bekannte Probleme nicht noch einmal.

## Entitäten

| Entität | Inhalt |
| --- | --- |
| `sensor.stoermelder_offene_probleme` | Anzahl offener, nicht stummgeschalteter Meldungen; Attribut `severity` (`ok`, `info`, `warning`, `critical`) |
| `sensor.stoermelder_integrationen`, `_geraetefehler`, `_reparaturen`, `_nicht_verfuegbar`, `_batterie`, `_updates` | Anzahl je Kategorie; Attribut `muted` |
| `binary_sensor.stoermelder_<integration>` | an, wenn die Integration oder eine ihrer Entitäten eine offene Meldung hat |

Der Recorder speichert nur die Zustände, nicht die Attribute.

## WebSocket-API

| Befehl | Parameter |
| --- | --- |
| `stoermelder/subscribe` | keine; liefert die Liste und danach jede Änderung |
| `stoermelder/mute` | `key`, optional `hours` (Standard 24), nur Admins |
| `stoermelder/unmute` | `key`, nur Admins |

## Entwicklung

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt ruff
ruff check . && pytest
```

## Release

Zuerst die Version in `custom_components/stoermelder/manifest.json` erhöhen und in `main` mergen. Danach gibt es zwei Wege:

- Auf GitHub unter Actions → Release → „Run workflow“ starten, optional mit einer Beschreibung. Das geht auch vom Handy. Der Tag heißt wie die Manifest-Version, also z. B. `v0.2.0`.
- Einen annotierten Tag pushen: `git tag -a v0.2.0 -m "Beschreibung"` und `git push origin v0.2.0`. Der Tag muss zur Manifest-Version passen.

Gibt es das Release schon, macht der Workflow nichts. Ohne Beschreibung erzeugt GitHub die Notizen aus den Pull Requests.

## Lizenz

Unabhängiges Community-Projekt ohne Verbindung zu Home Assistant. Getestet mit automatischen Tests gegen Home Assistant 2026.2.3. Badge und Push-Buttons sind noch nicht in der echten Companion App getestet. Lizenz: [AGPL-3.0-only](https://github.com/BeGiBue/stoermelder/blob/main/LICENSE).
