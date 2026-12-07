"""Builds build/Nabra.msix for the Microsoft Store from the PyInstaller bundle (build/dist/Nabra, made by build.bat):
python package.py 1.7.0. The Store signs it on upload; store.json holds the Product identity from Partner Center."""
import glob, json, os, shutil, subprocess, sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
version = sys.argv[1]
ident = json.load(open(os.path.join(HERE, "store.json"), encoding="utf-8"))
stage = os.path.join(HERE, "build", "msix")
shutil.rmtree(stage, ignore_errors=True)
shutil.copytree(os.path.join(HERE, "build", "dist", "Nabra"), stage)
manifest = open(os.path.join(HERE, "AppxManifest.xml"), encoding="utf-8").read()
for key, value in {"NAME": ident["name"], "PUBLISHER": ident["publisher"], "PUBLISHER_NAME": ident["publisher_name"],
                   "VERSION": ".".join((version.split(".") + ["0"] * 4)[:3]) + ".0"}.items():  # the Store wants x.y.z.0
    manifest = manifest.replace("{" + key + "}", value)
open(os.path.join(stage, "AppxManifest.xml"), "w", encoding="utf-8").write(manifest)
os.makedirs(os.path.join(stage, "Assets"))
logo = Image.open(os.path.join(HERE, "logo.png")).convert("RGBA")
for name, size in (("StoreLogo", 50), ("Square44x44Logo", 44), ("Square150x150Logo", 150)):
    logo.resize((size, size), Image.LANCZOS).save(os.path.join(stage, "Assets", name + ".png"))
makeappx = sorted(glob.glob(r"C:\Program Files (x86)\Windows Kits\10\bin\*\x64\makeappx.exe"))[-1]  # newest SDK
out = os.path.join(HERE, "build", "Nabra.msix")
subprocess.run([makeappx, "pack", "/o", "/d", stage, "/p", out], check=True)
print("Built", out)
