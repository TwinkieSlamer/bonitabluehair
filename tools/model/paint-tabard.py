"""Paint a guild tabard's crest onto the body texture wow.export wrote.

wow.export 0.2.21 draws the Guild Tabard plain for this client. export-kit/step-tabard-textures.js saves the crest's
layers (background, emblem, border, each for the upper and lower torso); this lays them over the torso part of the
exported body texture, in that order, the way the game does.

    python paint-tabard.py <body texture .png> <folder with tabard-<layer>-<3|4>.png> [out.png]

Without an out path the body texture is changed in place (a copy is kept beside it as .before-tabard.png).
The torso sits at x 512, y 0 (upper, 512x256) and y 256 (lower, 512x128) of the 2048x1024 body texture of the
Night Elf female model; other sizes are scaled from that.
"""
import pathlib, shutil, sys
from PIL import Image

body_path, layers = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
out = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else body_path
body = Image.open(body_path).convert("RGBA")
k = body.width / 2048
SECTIONS = {3: (512, 0, 512, 256), 4: (512, 256, 512, 128)}   # upper torso, lower torso
painted = 0
for layer in ("background", "emblem", "border"):
    for section, (x, y, w, h) in SECTIONS.items():
        f = layers / f"tabard-{layer}-{section}.png"
        if not f.exists():
            print("missing", f.name); continue
        im = Image.open(f).convert("RGBA").resize((round(w * k), round(h * k)), Image.LANCZOS)
        body.alpha_composite(im, (round(x * k), round(y * k)))
        painted += 1
if out == body_path:
    shutil.copyfile(body_path, body_path.with_suffix(".before-tabard.png"))
body.save(out)
print(f"painted {painted} layers onto {out.name} ({body.width}x{body.height})")
