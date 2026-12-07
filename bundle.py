"""Builds build/Nabra-Windows.zip: Nabra's code with its own copy of python.org's Python and every package it needs
already in place, so Install-Nabra.bat only downloads from GitHub (no pip, no python.org: some networks block them)
and Smart App Control runs it (python.org's Python is signed). Run with the project's .venv: .venv\\Scripts\\python bundle.py"""
import importlib.metadata as md, os, shutil, sys, zipfile

from pip._vendor.packaging.requirements import Requirement  # pip's own copy: no extra package needed

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = sys.base_prefix  # the python.org install the .venv was made from
APP = ["answer.py", "config.py", "effects.py", "live.py", "nabra.py", "pill.py", "settings.py", "logo.png", "logo.ico",
       "LICENSE", "fonts"]
SKIP = {"__pycache__", "test", "tests", "idlelib", "ensurepip", "site-packages", "Scripts", "Doc", "include", "libs",
        "Tools", "turtledemo"}

stage = os.path.join(HERE, "build", "Nabra-Windows")
shutil.rmtree(stage, ignore_errors=True)
os.makedirs(stage)
for name in APP:
    src = os.path.join(HERE, name)
    (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, os.path.join(stage, name))
py = os.path.join(stage, "python")
shutil.copytree(BASE, py, ignore=lambda d, names: [n for n in names if n in SKIP or n.endswith(".pdb")])

# the packages requirements.txt names, and theirs, copied file by file from this .venv
wanted = [line.split("==")[0].strip() for line in open(os.path.join(HERE, "requirements.txt")) if line.strip()]
site, seen = os.path.join(py, "Lib", "site-packages"), set()
while wanted:
    dist = md.distribution(wanted.pop())
    key = dist.metadata["Name"].lower().replace("_", "-")
    if key in seen:
        continue
    seen.add(key)
    for f in dist.files or []:
        if "__pycache__" not in f.parts and not str(f).startswith(".."):  # skip compiled caches and scripts outside
            os.makedirs(os.path.join(site, os.path.dirname(str(f))), exist_ok=True)
            shutil.copy2(f.locate(), os.path.join(site, str(f)))
    for r in map(Requirement, dist.requires or []):  # only what Windows needs (pycaw lists macOS-only pyobjc too)
        if not r.marker or r.marker.evaluate({"extra": ""}):
            wanted.append(r.name)
# its own search path: this folder, the app beside it, nothing from other Pythons on the PC
tag = f"python{sys.version_info[0]}{sys.version_info[1]}"
open(os.path.join(py, tag + "._pth"), "w").write(f"{tag}.zip\nDLLs\nLib\nLib\\site-packages\n..\nimport site\n")

out = os.path.join(HERE, "build", "Nabra-Windows.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for root, _, files in os.walk(stage):
        for f in files:
            z.write(os.path.join(root, f), os.path.relpath(os.path.join(root, f), stage))
print(f"Built {out}: {os.path.getsize(out) // 2**20} MB, packages {sorted(seen)}")
