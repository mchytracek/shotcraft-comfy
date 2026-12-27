#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Erzeugt Bilder, Freisteller, Clips und Musik für ein Remotion-Projekt im lokalen ComfyUI.

  python3 comfyui/shotgen.py <projekt> --draft        # Platzhalter, ohne ComfyUI (Layout und Timing prüfen)
  python3 comfyui/shotgen.py <projekt> --dry-run      # zeigen, was liefe
  python3 comfyui/shotgen.py <projekt>                # alles, was fehlt oder sich geändert hat
  python3 comfyui/shotgen.py <projekt> --only studio --force
  python3 comfyui/shotgen.py <projekt> --check        # vor der Endfassung: nichts fehlt, veraltet oder ist Platzhalter
  python3 comfyui/shotgen.py --doctor                 # Umgebung und Modelle prüfen

Liest <projekt>/material.json, schreibt <projekt>/public/gen/ und <projekt>/src/material.ts.
Format und Regeln: references/comfy-material.md

Die ComfyUI-Anbindung (Client, Workflows) kommt aus dem Repo opuscar-hybrid, damit es sie nur einmal gibt.
Gesucht wird $OPUSCAR_HYBRID, dann ein Ordner opuscar-hybrid neben diesem Repo.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _find_hybrid() -> Path:
    env = os.environ.get("OPUSCAR_HYBRID")
    path = Path(env).expanduser() if env else REPO.parent / "opuscar-hybrid"
    if not (path / "tools" / "comfy.py").is_file():
        sys.exit(f"✖ ComfyUI-Anbindung nicht gefunden: {path}/tools/comfy.py\n"
                 "  opuscar-hybrid neben dieses Repo legen oder OPUSCAR_HYBRID=<pfad> setzen.")
    return path.resolve()


HYBRID = _find_hybrid()
sys.path.insert(0, str(HYBRID / "tools"))
import comfy as cu  # noqa: E402
import gen as og  # noqa: E402
from _common import comfy_api, comfy_is_remote, comfy_url, die, ffmpeg, load_json, media_duration, save_json  # noqa: E402

FPS = 30
# Vollbilder in Filmgröße; opuscar-hybrid nimmt 1344 px, das wäre in 1920×1080 sichtbar weich
PLATE_SIZE = {"16:9": (1920, 1088), "9:16": (1088, 1920), "1:1": (1440, 1440)}
# Bei Änderung an Größen oder Kodierung hochzählen: macht vorhandenes Material ungültig
RECIPE = 1

# Prüfmeldungen aus opuscar-hybrid nennen dessen Dateinamen
og.die = lambda msg, code=1: die(str(msg).replace("film.json", "material.json"), code)


def load_spec(pdir: Path) -> dict:
    path = pdir / "material.json"
    spec = load_json(path)
    if spec is None:
        die(f"{path} fehlt. Format: references/comfy-material.md")
    if not (pdir / "package.json").is_file():
        die(f"{pdir} ist kein Remotion-Projekt (package.json fehlt)")
    spec.setdefault("slug", pdir.name)
    spec.setdefault("fps", FPS)
    og.validate(spec, pdir)
    return spec


def fingerprint(aid: str, spec: dict, pdir: Path) -> str:
    return f"{og.fingerprint(aid, spec['assets'], spec, pdir)}-{RECIPE}"


def with_deps(ids: set[str], assets: dict) -> set[str]:
    out, stack = set(ids), list(ids)
    while stack:
        for d in og.deps(assets[stack.pop()]):
            if d not in out:
                out.add(d)
                stack.append(d)
    return out


def encode_clip(src: Path, dst: Path, fps: int, seconds: float) -> None:
    """MP4 mit fester Bildrate und dichten Keyframes: Remotion springt beim Rendern in jedes Einzelbild."""
    part = dst.with_name(dst.stem + ".part.mp4")
    ffmpeg(["-i", str(src), "-frames:v", str(round(seconds * fps)), "-an",
            "-vf", f"fps={fps},scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
            "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-g", "15", "-movflags", "+faststart",
            str(part)], "Clip kodieren")
    os.replace(part, dst)


def clip_entry(path: Path, fps: int, seconds: float) -> dict:
    w, h = og.image_dims(path)
    return {"src": path.name, "w": w, "h": h, "frames": round(seconds * fps)}


def draft_asset(aid: str, s: dict, spec: dict, gen: Path) -> dict:
    if s["kind"] != "clip":
        return og.draft_asset(aid, s, spec, gen)
    tmp, dst = gen / f"{aid}.draft.mp4", gen / f"{aid}.mp4"
    ffmpeg(["-f", "lavfi", "-i", f"gradients=s=1280x720:r={spec['fps']}:c0={og.tint(aid, 0)}:c1={og.tint(aid, 1)}:"
            "n=2:speed=0.03:seed=7", "-t", str(s["seconds"] + 0.5), str(tmp)], "Platzhalter")
    encode_clip(tmp, dst, spec["fps"], s["seconds"])
    tmp.unlink()
    return clip_entry(dst, spec["fps"], s["seconds"])


def real_plate(aid: str, s: dict, spec: dict, pdir: Path, gen: Path, dry: bool) -> dict | None:
    aspect, seed = s.get("aspect", "16:9"), int(s.get("seed", 1))
    size = PLATE_SIZE.get(aspect) or cu.size_for(aspect, 2.07)
    prompt = og.image_prompt(s, spec)
    if s.get("refs"):
        raw = cu.make_edit(pdir, spec["slug"], aid, prompt, [gen / f"{r}.png" for r in s["refs"]], size, seed, dry)
    else:
        raw = cu.make_image(pdir, spec["slug"], aid, prompt, size, seed, dry)
    if dry:
        return None
    dst = gen / f"{aid}.png"
    ffmpeg(["-i", str(raw), "-frames:v", "1", str(dst)], "Bild ablegen")
    w, h = og.image_dims(dst)
    return {"src": dst.name, "w": w, "h": h}


def real_clip(aid: str, s: dict, spec: dict, pdir: Path, gen: Path, dry: bool) -> dict | None:
    fps, seconds = spec["fps"], s["seconds"]
    if s.get("source"):
        out = pdir / s["source"]
    else:
        start = gen / f"{s['from']}.png"
        size = cu.clip_size(*og.image_dims(start)) if start.is_file() else cu.CLIP_SIZE["landscape"]
        image = cu.stage(pdir, start, f"shotcraft_{spec['slug']}_{aid}_start.png", dry)
        # wie cu.make_clip, aber in der Bildrate des Films: aus 25 fps auf 30 fps gerechnet ruckelt es
        out = cu.run_workflow(pdir, aid, cu.I2V, {
            "image": image, "prompt": s["motion"], "enhance": "false", "width": size[0], "height": size[1],
            "seconds": min(math.ceil(seconds) + cu.CLIP_EXTRA, cu.CLIP_MAX), "fps": fps, "seed": int(s.get("seed", 1)),
            "prefix": f"shotcraft/{spec['slug']}/{aid}"}, timeout=3600, dry=dry)
    if dry:
        return None
    have = media_duration(out)
    if have + 0.05 < seconds:
        die(f"{aid}: Clip dauert nur {have:.1f} s, verlangt sind {seconds} s")
    dst = gen / f"{aid}.mp4"
    encode_clip(out, dst, fps, seconds)
    return clip_entry(dst, fps, seconds)


def real_asset(aid: str, s: dict, spec: dict, pdir: Path, gen: Path, dry: bool) -> dict | None:
    if s["kind"] == "clip":
        return real_clip(aid, s, spec, pdir, gen, dry)
    if s["kind"] == "plate" and not s.get("source"):
        return real_plate(aid, s, spec, pdir, gen, dry)
    return og.real_asset(aid, s, spec, pdir, gen, dry)


def write_ts(pdir: Path, manifest: dict) -> None:
    """src/material.ts: Pfade und Maße für den Film-Code, Tippfehler in IDs fallen beim Kompilieren auf."""
    rows = {k: {"kind": v["kind"], "src": f"gen/{v['src']}",
                **{f: v[f] for f in ("w", "h", "frames") if f in v}} for k, v in manifest.items()}
    dst = pdir / "src" / "material.ts"
    dst.parent.mkdir(exist_ok=True)
    dst.write_text("// Erzeugt von comfyui/shotgen.py aus material.json. Nicht von Hand ändern.\n"
                   f"export const MATERIAL = {json.dumps(rows, ensure_ascii=False, indent=2)} as const;\n",
                   encoding="utf-8")


def problems(spec: dict, pdir: Path, manifest: dict) -> list[str]:
    out = []
    for aid in spec["assets"]:
        cur = manifest.get(aid)
        if not cur or not (pdir / "public" / "gen" / cur["src"]).is_file():
            out.append(f"{aid}: fehlt")
        elif cur.get("draft"):
            out.append(f"{aid}: ist noch ein Platzhalter")
        elif cur["fp"] != fingerprint(aid, spec, pdir):
            out.append(f"{aid}: material.json wurde seitdem geändert")
    return out


def generate(pdir: Path, spec: dict, a: argparse.Namespace) -> None:
    assets = spec["assets"]
    wanted = {x.strip() for x in a.only.split(",") if x.strip()} if a.only else set(assets)
    if wanted - set(assets):
        die(f"Unbekanntes Material: {', '.join(sorted(wanted - set(assets)))}")
    forced = set(wanted) if a.force else set()
    wanted = with_deps(wanted, assets)
    gen = pdir / "public" / "gen"
    gen.mkdir(parents=True, exist_ok=True)
    mpath = gen / "manifest.json"
    manifest = load_json(mpath, {}) or {}
    count, renewed = 0, set()
    for aid in og.ordered(assets):
        if aid not in wanted:
            continue
        s, cur = assets[aid], manifest.get(aid) or {}
        there = bool(cur.get("src")) and (gen / cur["src"]).is_file()
        fresh = there and cur.get("fp") == fingerprint(aid, spec, pdir) and (a.draft or not cur.get("draft"))
        if fresh and aid not in forced and not set(og.deps(s)) & renewed:
            continue
        if a.draft and there and not cur.get("draft"):
            print(f"  – {aid}: echtes Material bleibt im Entwurf stehen")
            continue
        count += 1
        print(f"{aid}: {s['kind']}" + (" (Platzhalter)" if a.draft else ""), flush=True)
        entry = draft_asset(aid, s, spec, gen) if a.draft else real_asset(aid, s, spec, pdir, gen, a.dry_run)
        renewed.add(aid)
        if entry:
            manifest[aid] = {"kind": s["kind"], **entry, "fp": fingerprint(aid, spec, pdir),
                             **({"draft": True} if a.draft else {})}
            save_json(mpath, manifest)      # nach jedem Teil: ein Abbruch kostet nur das laufende
    if a.dry_run:
        print(f"{count} Teil(e) würden erzeugt.")
        return
    manifest = {k: manifest[k] for k in assets if k in manifest}
    save_json(mpath, manifest)
    write_ts(pdir, manifest)
    left = [k for k, v in manifest.items() if v.get("draft")]
    print(f"✔ {count} erzeugt, {len(manifest)} vorhanden" + (f" · Platzhalter: {', '.join(left)}" if left else ""))


def model_files(workflow: Path) -> set[str]:
    """Modelldateien, die ein Workflow lädt, auch in Subgraphs.

    Steht am Subgraph-Node selbst ein Wert, gilt der und nicht die Vorgabe des verbundenen Loaders innen."""
    data = json.loads(workflow.read_text(encoding="utf-8"))
    outer = {n["type"]: bool(n.get("widgets_values")) for n in data["nodes"]}
    groups = [(data["nodes"], False)]
    groups += [(g["nodes"], outer.get(g["id"], False)) for g in (data.get("definitions") or {}).get("subgraphs", [])]
    found: set[str] = set()
    for nodes, overridden in groups:
        for n in nodes:
            if "Note" in n["type"] or n.get("mode") in (2, 4):      # Notizen, stumm, umgangen
                continue
            if overridden and any(i["name"].endswith("_name") and i.get("link") for i in n.get("inputs") or []):
                continue
            values = n.get("widgets_values") or []
            found |= {v for v in (values.values() if isinstance(values, dict) else values)
                      if isinstance(v, str) and v.endswith((".safetensors", ".gguf"))}
    return found


def doctor() -> int:
    bad = 0

    def line(ok, text, hint=""):
        nonlocal bad
        bad += not ok
        print(("✔ " if ok else "✖ ") + text + ("" if ok or not hint else f"\n    → {hint}"))
    print(f"  ComfyUI-Anbindung: {HYBRID}")
    for tool, hint in (("node", "brew install node"), ("ffmpeg", "brew install ffmpeg"),
                       ("ffprobe", "brew install ffmpeg"), ("comfy", "pip install comfy-cli")):
        line(bool(shutil.which(tool)), tool, hint)
    try:
        stats = comfy_api("/system_stats", timeout=8)
        line(True, f"ComfyUI {stats['system'].get('comfyui_version', '?')} auf {comfy_url()}"
             + (" (entfernt)" if comfy_is_remote() else ""))
        with urllib.request.urlopen(f"{comfy_url()}/object_info", timeout=60) as r:
            info = r.read().decode("utf-8")
        for name, wf in (("Bild", cu.IMAGE), ("Bild mit Referenz", cu.QEDIT_REF), ("Freisteller", cu.CUTOUT),
                         ("Clip", cu.I2V), ("Musik", cu.MUSIC)):
            missing = sorted(m for m in model_files(cu.WORKFLOWS / wf["file"]) if f'"{m}"' not in info)
            line(not missing, f"Modelle für {name}", "fehlt: " + ", ".join(missing))
    except (OSError, ValueError) as exc:
        line(False, f"ComfyUI auf {comfy_url()}", f"nicht erreichbar ({exc}). ComfyUI starten oder COMFYUI_URL setzen")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("projekt", nargs="?", help="Ordner des Remotion-Projekts (mit material.json)")
    ap.add_argument("--only", help="IDs, kommagetrennt (fehlende Vorgänger kommen mit)")
    ap.add_argument("--force", action="store_true", help="auch Unverändertes neu erzeugen (mit --only: nur diese)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--draft", action="store_true", help="fehlendes Material als Platzhalter, ohne ComfyUI")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--doctor", action="store_true")
    a = ap.parse_args()
    if a.doctor:
        return doctor()
    if not a.projekt:
        ap.error("projekt fehlt")
    pdir = Path(a.projekt).expanduser().resolve()
    spec = load_spec(pdir)
    if a.check:
        bad = problems(spec, pdir, load_json(pdir / "public" / "gen" / "manifest.json", {}) or {})
        if bad:
            die("Material nicht fertig:\n  " + "\n  ".join(bad))
        print(f"✔ {len(spec['assets'])} Teil(e) vollständig und aktuell")
        return 0
    generate(pdir, spec, a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
