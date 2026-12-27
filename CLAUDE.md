# shotcraft-comfy

Produkt- und App-Videos mit Remotion, Material aus dem lokalen ComfyUI. Sprich mit dem User in seiner Sprache, meist Deutsch.

- **Video machen oder ändern** → zuerst `SKILL.md` lesen und danach vorgehen
- **ComfyUI-Material** → `references/comfy-material.md`
- **ComfyUI geht nicht** → `python3 comfyui/shotgen.py --doctor`

## Regeln für dieses Repo
- Die ComfyUI-Anbindung liegt in `opuscar-hybrid` (`tools/comfy.py`, `comfy/workflows/`) und wird hier nur importiert. Modell- oder Workflow-Änderungen dort machen, sie gelten dann für beide.
- Dateien des Originals möglichst wenig ändern, damit `git merge upstream/main` einfach bleibt.
- Nach Änderungen an `comfyui/`: `python3 -m unittest discover -s comfyui/tests`
