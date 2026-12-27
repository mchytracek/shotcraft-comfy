"""Läuft ohne ComfyUI: nutzt die nachgebaute comfy-cli aus opuscar-hybrid."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "shotgen.py"
HYBRID = Path(os.environ.get("OPUSCAR_HYBRID") or HERE.parents[2] / "opuscar-hybrid").resolve()

SPEC = {"look": "Soft light", "assets": {
    "licht": {"kind": "clip", "from": "studio", "motion": "slow push", "seconds": 2, "seed": 5},
    "studio": {"kind": "plate", "prompt": "Desk", "seed": 7},
    "tasse": {"kind": "figure", "prompt": "Cup", "aspect": "1:1"},
    "szene": {"kind": "plate", "prompt": "Cup on desk", "refs": ["tasse"]},
    "musik": {"kind": "music", "tags": "calm", "bpm": 100, "seconds": 3}}}


class ShotgenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.p, self.fake, bindir = root / "film", root / "fake", root / "bin"
        for d in (self.p, self.fake, bindir):
            d.mkdir()
        (self.p / "package.json").write_text("{}")
        (bindir / "comfy").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{HYBRID}/tests/fake_comfy.py" "$@"\n')
        (bindir / "comfy").chmod(0o755)
        self.env = {**os.environ, "OPUSCAR_HYBRID": str(HYBRID), "FAKE_COMFY_DIR": str(self.fake),
                    "PATH": f"{bindir}:{os.environ['PATH']}", "COMFYUI_URL": "http://127.0.0.1:9",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        self.write(SPEC)

    def write(self, spec):
        (self.p / "material.json").write_text(json.dumps(spec))

    def tool(self, *args, ok=True):
        cp = subprocess.run([sys.executable, str(TOOL), str(self.p), *args], text=True, capture_output=True, env=self.env)
        self.assertEqual(cp.returncode == 0, ok, cp.stdout + cp.stderr)
        return cp.stdout + cp.stderr

    def runs(self):
        log = self.fake / "log.jsonl"
        rows = [json.loads(x) for x in log.read_text().splitlines()] if log.is_file() else []
        return [r["slots"] for r in rows if r["cmd"] == "run"]

    def manifest(self):
        return json.loads((self.p / "public/gen/manifest.json").read_text())

    def probe(self, name):
        cp = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                             "stream=r_frame_rate,nb_read_frames,pix_fmt,codec_name", "-of", "json",
                             str(self.p / "public/gen" / name)], text=True, capture_output=True, check=True)
        return json.loads(cp.stdout)["streams"][0]

    def test_draft_then_real(self):
        self.tool("--draft")
        self.assertEqual(self.runs(), [])
        self.assertTrue(all(v["draft"] for v in self.manifest().values()))
        self.assertIn("Platzhalter", self.tool("--check", ok=False))
        self.tool()
        self.tool("--check")
        runs = self.runs()
        self.assertEqual(len(runs), 6)      # 5 Teile + Freisteller
        plate = next(r for r in runs if "57.width" in r and r["57.width"] == "1920")
        self.assertEqual(plate["57.height"], "1088")
        self.assertIn("Soft light", plate["57.text"])
        clip = next(r for r in runs if "320.value" in r)
        self.assertEqual((clip["320.value_5"], clip["320.value_4"]), ("30", "5"))
        video = self.probe("licht.mp4")
        self.assertEqual((video["codec_name"], video["pix_fmt"], video["r_frame_rate"], video["nb_read_frames"]),
                         ("h264", "yuv420p", "30/1", "60"))
        ts = (self.p / "src/material.ts").read_text()
        self.assertIn('"src": "gen/licht.mp4"', ts)
        self.assertIn('"frames": 60', ts)

    def test_only_changed_is_regenerated(self):
        self.tool()
        n = len(self.runs())
        self.tool()
        self.assertEqual(len(self.runs()), n)
        spec = json.loads(json.dumps(SPEC))
        spec["assets"]["studio"]["seed"] = 8
        self.write(spec)
        self.assertIn("studio", self.tool("--check", ok=False))
        self.tool()
        self.assertEqual(len(self.runs()), n + 2)       # Bild und der Clip daraus

    def test_errors_name_the_right_file(self):
        self.write({"assets": {"x": {"kind": "clip", "from": "fehlt", "motion": "m", "seconds": 9}}})
        out = self.tool(ok=False)
        self.assertIn("material.json", out)
        self.assertIn("fehlt", out)

    def test_dry_run_writes_nothing(self):
        self.assertIn("5 Teil(e)", self.tool("--dry-run"))
        self.assertEqual(self.runs(), [])
        self.assertFalse((self.p / "src/material.ts").exists())

    def test_doctor_knows_the_models(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import shotgen as s; "
                "print(*s.model_files(s.cu.WORKFLOWS / s.cu.QEDIT_REF['file']), *s.model_files(s.cu.WORKFLOWS / s.cu.IMAGE['file']))")
        out = subprocess.run([sys.executable, "-c", code, str(TOOL.parent)], text=True, capture_output=True, env=self.env, check=True).stdout
        self.assertIn("z_image_turbo_bf16.safetensors", out)
        self.assertIn("qwen_image_2.1_turbo_int8_convrot.safetensors", out)
        self.assertNotIn("pe_i2i", out)     # nur Vorgabe innen, außen überschrieben


if __name__ == "__main__":
    unittest.main()
