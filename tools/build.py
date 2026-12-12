"""打包扩展 zip（版本号取自 blender_manifest.toml）。"""
import os
import re
import zipfile

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src = os.path.join(root, "src", "curve_hair")

with open(os.path.join(src, "blender_manifest.toml"), encoding="utf-8") as f:
    manifest = f.read()
version = re.search(r'^version = "([^"]+)"', manifest, re.M).group(1)

dist = os.path.join(root, "dist")
os.makedirs(dist, exist_ok=True)
out = os.path.join(dist, f"curve_hair-{version}.zip")
if os.path.exists(out):
    os.remove(out)

with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for dp, dn, fn in os.walk(src):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if f.endswith(".blend1"):
                continue
            p = os.path.join(dp, f)
            z.write(p, os.path.relpath(p, src))
print("BUILT:", out)
