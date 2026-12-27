# comfy-material: Material aus dem lokalen ComfyUI

Generiertes Material gibt einem Produktfilm Ort, Licht und Stofflichkeit. Das Produkt selbst zeigt es nie.

## 1. Entscheidung je Shot

Der Reihe nach, der erste Treffer gilt:

1. Zeigt der Shot Oberfläche, Schrift, Zahlen oder Logo? → **Screenshot** (vorhandene Seite) oder **Code**.
2. Trägt eine Shot Card die Aussage allein? → **Code**. Das ist der Normalfall.
3. Braucht der Shot einen Ort, eine Stimmung, ein Material oder einen Gegenstand aus der echten Welt? → **ComfyUI**.

| Art | Wofür | Beispiel |
|---|---|---|
| `plate` | vollflächiger Grund | Schreibtisch im Morgenlicht, Papierstruktur, Studiowand |
| `figure` | freigestelltes Objekt über oder neben der Oberfläche | Kaffeetasse, Paket, Werkzeug |
| `clip` | Bewegung, die Code nicht kann | Stoff, Wasser, Licht, langsame Kamerafahrt im Raum |
| `music` | eigene Musik, wenn die 5 Tracks in `assets/audio/bgm/` nicht passen | |

Richtwerte für 30 s: höchstens 2 bis 4 Shots mit generiertem Bild, davon höchstens 2 Clips. Eine Kamerafahrt über ein Standbild
macht `MaterialPlate` per `push`, dafür braucht es keinen Clip. Häufigster Fehler: vor jeden Screenshot einen
austauschbaren Stimmungs-Hintergrund legen. Jede Plate muss etwas sagen, das ohne sie fehlt.

## 2. material.json

Liegt im Remotion-Projekt neben `package.json`:

```json
{
  "slug": "meine-app",
  "look": "Editorial product photography, muted warm neutrals, soft window light, shallow depth of field",
  "assets": {
    "studio": { "kind": "plate", "aspect": "16:9", "seed": 7,
      "prompt": "Oak desk edge in the lower third, bare plaster wall behind, blurred plants on the left" },
    "tasse": { "kind": "figure", "aspect": "1:1", "seed": 3, "prompt": "Matte dark green ceramic coffee cup" },
    "licht": { "kind": "clip", "from": "studio", "seconds": 4, "seed": 7,
      "motion": "The camera pushes in very slowly. Leaves sway gently, light drifts across the desk. No people." },
    "musik": { "kind": "music", "tags": "calm minimal electronic, warm pads, soft pulse", "bpm": 100, "seconds": 30, "seed": 1 }
  }
}
```

- `refs: ["tasse"]` bei `plate`/`figure`: dasselbe Objekt in neuem Bild. `source: "pfad.png"` statt `prompt`:
  eigenes Foto; `figure` stellt es frei. **Echte Produktfotos immer über `source`**, nicht nachgenerieren.
- `clip`: höchstens 7,5 s nutzbar. Ist der Shot länger, läuft er in `MaterialPlate` als überblendete Schleife.
- `look` hängt an jedem Bild-Prompt. Farben und Licht aus den Design-Tokens des Produkts ableiten.
  „no text, no logo“ ergänzt das Werkzeug.
- `fps` nur angeben, wenn der Film nicht mit 30 fps läuft.

**Prompts:** auf Englisch und nur beschreiben, was zu sehen ist, nicht wofür. „Empty wall for typography“ wurde im
Test zur Schultafel; „bare plaster wall“ ist richtig. Eine Akzentfarbe an einen Gegenstand binden („a green plant“),
sonst erfindet das Modell einen. Freie Fläche für Schrift über den Bildaufbau erzeugen („desk in the lower third“).

## 3. Ablauf

```bash
python3 comfyui/shotgen.py --doctor            # einmal je Sitzung
python3 comfyui/shotgen.py <projekt> --draft   # Platzhalter: Layout und Timing bauen
python3 comfyui/shotgen.py <projekt> --only studio,tasse   # zuerst nur Bilder
python3 comfyui/shotgen.py <projekt>           # dann Clips und Musik
python3 comfyui/shotgen.py <projekt> --check   # vor der Endfassung
```

1. **Bilder ansehen, bevor daraus Clips werden.** Jedes PNG in `public/gen/` öffnen. Bei Schrift, falscher
   Geometrie oder unpassendem Licht Prompt oder `seed` ändern. Ein Clip übernimmt jeden Fehler seines Startbilds.
2. **Clips prüfen:** erstes, mittleres und letztes Bild mit ffmpeg herausziehen und ansehen. LTX verlagert bei
   Kamerafahrten gern die Schärfe; soll sie bleiben, „focus stays locked“ in `motion` schreiben.
3. Erneutes Starten erzeugt nur, was fehlt oder sich geändert hat. Läufe von mehreren Minuten im Hintergrund starten.

Gemessen auf einem M5 Ultra mit 96 GB: Bild 1920×1088 rund 25 s, Freisteller rund 11 s, Clip mit 4 s Nutzlänge rund 3 min
(1280×704, das Werkzeug erzeugt 3 s Reserve, weil LTX am Ende manchmal ausblendet).

## 4. Einbauen

`assets/lib/MaterialPlate.tsx` und `ClipCard.tsx` ins Projekt kopieren. `src/material.ts` schreibt das Werkzeug.

```tsx
import { MATERIAL } from './material';

<MaterialPlate {...MATERIAL.studio} durationInFrames={SHOTS.open.dur}
  scrim={{ side: 'left', strength: 0.5 }} grade="#1f3d2f">
  <Headline />
</MaterialPlate>

<Img src={staticFile(MATERIAL.tasse.src)} style={{ height: 420 }} />              // figure, mit Alphakanal
<ClipCard src={MATERIAL.licht.src} width={960} height={540}                      // Clip als Karte
  loopDurationInFrames={MATERIAL.licht.frames} durationInFrames={SHOTS.b.dur} />
<Audio src={staticFile(MATERIAL.musik.src)} volume={0.34} />
```

- Schrift und Oberfläche liegen immer als DOM über dem Bild. Kontrast der Schrift am gerenderten Standbild prüfen.
- Schwebende Oberfläche über einer Plate braucht Schatten aus derselben Richtung wie das Licht im Bild.
- Plates sind 1920 px breit: `push` höchstens 0,1. Clips haben 1280 px und wirken vollflächig weicher;
  als Karte oder hinter einer scharfen Oberfläche fällt das nicht auf.
- Musik aus ComfyUI wie gewählte BGM behandeln: erst `music-beat-sync.md`, dann Schnitte setzen.
