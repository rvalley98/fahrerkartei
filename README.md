# Fahrerkartei

**Die Fahrer einer DLRG-Gliederung führen: Führerscheinkontrolle 2× im Jahr, Blaulichtunterweisung
1× im Jahr, Fahrer- und Fahrzeugeinweisungen, Führerscheinklassen und Schlüssel – mit einer
Übersicht, was als Nächstes ansteht.**

Gleicher Aufbau wie die [Dotationslisten](../dotationslisten): eine installierbare App für Mac und
Windows, die komplett auf dem eigenen Rechner läuft – ohne Server, ohne Cloud, ohne Konto. Beide
Apps können gleichzeitig laufen (eigener Port 8766, eigener Datenordner).

> Kein offizielles Angebot der DLRG.

## Was die App kann

- **Fahrer:** Name, Geburtsdatum, Telefon, Führerscheinklassen (bei befristeten Klassen
  C1/C1E/C/CE/D… mit Ablaufdatum), „fährt mit Sonderrechten“ ja/nein, Schlüssel (welcher, Nummer,
  ausgegeben, zurück), Dokumente (z. B. Schlüsselquittung), aktiv/ausgeschieden.
- **Führerscheinkontrolle** und **Blaulichtunterweisung** werden getrennt geführt – einzeln auf
  der Fahrerseite („Erledigt eintragen“) oder als Termin mit vielen Teilnehmern (abhaken).
  Bei der Kontrolle lässt sich ein Mangel vermerken; der Fahrer steht dann rot in der Übersicht.
- **Übersicht „Was steht an?“:** überfällig / bald fällig / Angabe fehlt, filterbar nach
  Führerschein, Blaulicht und Klassen-Ablauf (Warnung 90 Tage vor Ablauf einer C/CE-Klasse).
- **Protokolle einlesen:** Fotos (JPG, iPhone-HEIC) oder Scans (PDF, auch mehrseitig) an einen
  Termin hängen; schief liegende Seiten drehen. Die **Namenserkennung** (Ollama, lokal) liest Namen,
  Klassen und Datum und schlägt die passenden Fahrer vor; unbekannte Namen lassen sich mit ihren
  Klassen direkt als neue Fahrer anlegen. Vorschläge zählen erst, wenn sie gespeichert werden.
  Zwei Arten von Vordrucken: **Teilnehmerlisten** (z. B. Fahrerschulung §§35/38 StVO mit Geburtsdatum –
  das Datum macht die Zuordnung sicher) und **Einweisungsbögen je Person** (z. B. Fahrereinweisung
  GW-W): viele Fotos auf einmal hochladen („jedes Foto ein eigenes Protokoll“), danach mit
  „Speichern & nächstes“ durchgehen. Fahrzeug/Kennzeichen werden erkannt, die „letzte Schulung
  §35 + §38“ vom Bogen kann als Blaulichtunterweisung übernommen werden. Quer fotografierte Seiten
  werden automatisch aufgerichtet.
- **Fahrzeuge** mit benötigter Klasse und **Fahrzeugeinweisungen**; Übersicht „Wer darf was
  fahren?“ (eingewiesen und Klasse gültig – höhere Klassen schließen niedrigere ein).
- **Excel-Export** (Fällig, Fahrer, Termine) und **Druckansicht** für Vorstand oder Versicherung.

### Wie gezählt wird

Einstellbar unter „Einstellungen“:

- **Abstand** (voreingestellt): fällig 6 bzw. 12 Monate nach der letzten Kontrolle/Unterweisung.
- **Kalender:** einmal je Halbjahr bzw. Kalenderjahr, egal an welchem Tag.

Es zählt immer das Datum auf dem Protokoll, nicht der Tag des Hochladens – alte Protokolle lassen
sich also nachtragen. Noch nie erfasst = überfällig. Ausgeschiedene Fahrer und Fahrer ohne
Sonderrechte (für Blaulicht) bekommen keine Erinnerungen.

## Daten und Datenschutz

- Alles bleibt auf dem Rechner: `Dokumente/Fahrerkartei` mit `kartei.json` (alle Angaben),
  `nachweise/` (Fotos/Scans) und `sicherung/` (tägliche Kopie der `kartei.json`, 30 Tage).
- Oberfläche nur unter http://127.0.0.1:8766 erreichbar; Namenserkennung lokal über Ollama.
- Keine Führerscheinkopien ablegen – für den Nachweis reicht das Datum der Kontrolle.

## Entwicklung

Python 3.12, FastAPI + Jinja2 (`app/`), Desktop-Launcher wie bei den Dotationslisten
(`desktop/launcher.py`: Menüleiste/Taskleiste, Datenordner, mitgeliefertes Ollama auf Port 11436).

- `app/faellig.py` – Fälligkeiten (reine Funktionen, `today` wird übergeben)
- `app/klassen.py` – Führerscheinklassen, Einschlüsse, Datumsformate
- `app/store.py` – `kartei.json` (atomar, mit Sperre, tägliche Sicherung)
- `app/images.py` – Uploads → JPEG-Seiten (EXIF-Drehung, HEIC über pi-heif, PDF über PDFium)
- `app/recognize.py`, `app/worker.py`, `app/match.py` – Namenserkennung und Abgleich mit der Kartei
- `app/export.py` – Excel

```sh
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt rumps   # Windows: pystray
DATA_DIR=$PWD/data .venv/bin/python desktop/launcher.py
```

Tests: `.venv/bin/python -m pytest -q`. Smoke-Test gegen eine laufende App:
`python desktop/smoke_test.py <Datenordner>`.

Bauen: `macos/build_app.sh` bzw. `windows\build_windows.ps1`; GitHub Actions
(`.github/workflows/build.yml`) baut bei einem Versions-Tag DMG und Setup.

## Lizenz

Copyright (c) 2026 Robin Valley. Alle Rechte vorbehalten – siehe [LICENSE](LICENSE).
Komponenten Dritter: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
