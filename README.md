# chessgamme-extractor

Ein Claude-Code-Plugin, das aus einem Schach-Stream-VOD **jede Partie findet, als eigenes Video schneidet** und für jedes Video ein **Thumbnail** baut.

- **Keine Züge fehlen:** Jeder Schnitt beginnt 6 s vor dem ersten Zug und endet bis zu 15 s nach dem letzten. Erster und letzter Zug werden auf eine Viertelsekunde genau bestimmt.
- **Abgleich mit Chess.com:** Mit deinem Benutzernamen holt das Tool deine Partie-Historie und legt sie übers Video. Dann zählt das genaue Partie-Ende von chess.com (auch Aufgabe oder Zeitablauf nach dem letzten Zug), die Endstellung im Bild wird gegen chess.com geprüft, und Analyse-Brett oder fremde Partien fliegen sicher raus.
- **Kurze Partien zusammen:** Partien unter 15 Minuten werden hintereinandergehängt, bis ein Video 20 Minuten erreicht. Was das nicht schafft (vor einer langen Partie oder am Stream-Ende), fliegt raus.
- **Thumbnails:** Ein Screenshot aus dem Video wird zu 1280×720 umgebaut: Facecam links, Brett rechts, großer Text oben. Den Text schreibt Claude passend zur Partie.

## Installation

Voraussetzungen: [Claude Code](https://code.claude.com), Git, ffmpeg und uv. Unter Windows:

```
winget install --id=Gyan.FFmpeg -e
winget install --id=astral-sh.uv -e
```

Dann in PowerShell:

```
claude plugin install chessgames --marketplace vanimio/chessgamme-extractor
```

## Benutzung

In den Ordner mit dem VOD wechseln, Claude Code starten (oder in der Desktop-App den Tab „Code“ mit diesem Ordner öffnen) und eingeben:

```
/chessgames:extract stream.mp4
```

Claude führt dann die Schritte aus, prüft jede Partie anhand von Bildern und fragt vor jedem Befehl nach.

Damit Claude deinen Chess.com-Account immer kennt, schreib ihn in eine `CLAUDE.md` im VOD-Ordner (oder einem Ordner darüber):

```
Chess.com-Account: vanimio
```

Alternativ die Umgebungsvariable `CHESSVOD_CHESSCOM=vanimio` setzen.

### Wünsche und Einstellungen

Alles, was Claude bei jedem Lauf beachten soll, gehört in dieselbe `CLAUDE.md`, zum Beispiel:

```
## Schach-Videos (/chessgames:extract)

- Chess.com-Account: vanimio
- Thumbnails: 10 pro Video, jedes mit anderem Bild und anderem Text
- Thumbnail-Text: 2 bis 5 Wörter, Deutsch, locker, ohne irreführendes Clickbait
- Titel: 3 Vorschläge pro Video, mit Gegner und Ergebnis
```

Für einen einzelnen Lauf schreibst du es einfach hinter den Befehl, das gilt dann vor der `CLAUDE.md`:

```
/chessgames:extract stream.mp4 nur 3 Thumbnails, Titel auf Englisch
```

Die Ergebnisse landen in `chess-output/<VOD-Name>/`:

```
chess-output/stream/
├── games.json       alle gefundenen Partien mit Schnittzeiten, Gegnern, Ergebnis (zum Korrigieren)
├── checks/01.jpg    pro Partie: Bild vor dem ersten Zug und nach dem Partie-Ende
├── videos.json      welche Partien in welches Video kommen
└── videos/
    ├── 01.mp4       das Video
    ├── 01.txt       Titel, Beschreibung, Kapitel, Gegner, Wertung, Ergebnis, Link
    ├── 01-frames.jpg  Kandidaten fürs Thumbnail
    └── 01-thumb.jpg   das Thumbnail (bei mehreren: 01-thumb-1.jpg, 01-thumb-2.jpg, …)
```

## Wie die Partien erkannt werden

Das Tool liest das Brett direkt aus dem Video:

1. **Brett finden:** das größte 8×8-Schachmuster im Bild, egal wo es im Stream-Layout sitzt.
2. **Belegung ablesen:** Für jedes Feld wird die Mitte mit den eigenen Ecken verglichen. So wird erkannt, ob eine Figur darauf steht, auch bei markierten Feldern und Holzoptik.
3. **Partien abgrenzen:**
   - Eine Partie **beginnt** mit der Grundstellung.
   - Während der Partie verschwinden Figuren nur (Schlagen), sie kommen nie zurück.
   - Eine Partie **endet**, wenn die Grundstellung wiederkommt, Figuren zurückkehren (Analyse, Ergebnisfenster) oder das Brett endgültig weg ist.
   - Ein Alert übers Brett oder ein kurzer Szenenwechsel (bis 3 Minuten) beendet keine Partie, solange danach weitergespielt wird.
4. **Genau einmessen:** An den Grenzen wird mit 4 Bildern pro Sekunde nachgeschaut, wann genau der erste und der letzte Zug passiert ist.

Der Durchlauf liest nur die Keyframes (bei Twitch alle 2 Sekunden). Ein 8-Stunden-VOD ist so in wenigen Minuten durch.

### Mit Chess.com

Mit `--chesscom <name>` kommt ein zweiter Schritt dazu:

1. **Historie holen:** über die öffentliche [Published-Data-API](https://www.chess.com/news/view/published-data-api) von chess.com, ohne Login und ohne Schlüssel. Pro Monat eine Anfrage, Daily-Partien und Varianten wie Chess960 werden ignoriert.
2. **Uhrzeit des Videos finden:** Das Tool sucht den Zeitversatz, bei dem möglichst viele Partien im Bild zu Partien in der Historie passen (Startzeit und Länge). Fällt mitten im Stream ein Stück aus dem VOD (Verbindungsabbruch), wird das erkannt und ab da neu eingemessen.
3. **Partien übernehmen:** Die Historie entscheidet, welche Partien es gibt. Der Schnitt läuft vom ersten Zug im Bild bis 8 s nach dem Ende, das chess.com gespeichert hat.
4. **Gegenprüfen:** Am Partie-Ende wird das Brett im Bild mit der Endstellung von chess.com verglichen (egal ob du Weiß oder Schwarz hattest). Passt sie nicht, markiert das Tool die Partie zur Kontrolle.

Klappt der Abgleich nicht (z. B. nur eine Partie im Stream), fragt Claude nach der Startzeit des Streams und nutzt `--stream-start "2026-12-05 19:00"`.

## Befehle

Claude ruft sie über den Skill auf. Man kann sie aber auch selbst nutzen, mit `uv run --project <Plugin-Ordner> chessvod ...`:

| Befehl | Was er macht |
|---|---|
| `chessvod doctor` | prüft ffmpeg |
| `chessvod scan <datei> [--chesscom name] [--stream-start "JJJJ-MM-TT HH:MM"] [--month JJJJ-MM]` | findet die Partien, gleicht sie mit chess.com ab, schreibt `games.json` und die Prüfbilder |
| `chessvod plan <datei> [--short 15] [--target 20]` | fasst Partien zu Videos zusammen |
| `chessvod cut <datei> [--reencode]` | schneidet die Videos (Standard: verlustfrei kopieren) |
| `chessvod frames <datei> <n> [--count 6]` | Kandidatenbilder fürs Thumbnail von Video n |
| `chessvod thumb <datei> <n> --at <sek> --text "…" [--accent "…"] [--variant k]` | baut das Thumbnail (mit `--variant` mehrere pro Video: `NN-thumb-k.jpg`) |
| `chessvod run <datei>` | scan, plan und cut in einem Rutsch |

## Grenzen

- Das Brett muss im Stream gut sichtbar sein. Sehr kleine Bretter (unter etwa einem Drittel der Bildhöhe) werden nicht gefunden.
- Das Tool unterscheidet keine Figurenarten, nur „Feld besetzt oder leer“. Das reicht für Anfang und Ende, liefert aber keine Partienotation.
- Pfeile, die während einer eigenen Partie aufs Brett gezeichnet werden, können wie Figuren aussehen.
- Der Chess.com-Abgleich kennt nur Partien deines Accounts. Partien auf Lichess oder einem Zweitaccount fallen damit raus; dann `scan` ohne `--chesscom` laufen lassen.
- Standardmäßig wird die Historie der letzten zwei Monate geholt. Für ältere Streams `--month` angeben.

## Kosten

Die Software ist kostenlos. In Claude fallen nur wenige Tokens an, weil kein Transkript gelesen wird: im Wesentlichen die Prüfbilder und Thumbnails, die Claude sich anschaut.
