"""Write what the 3D system knows (sets and their marks, characters) as JSON, for code that runs outside Blender.

    blender -b --factory-startup --python blender/catalogue.py -- out.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from anim3d import characters, sets  # noqa: E402

out = Path(sys.argv[sys.argv.index("--") + 1])
out.write_text(json.dumps({
    "sets": {name: {mark: {k: v for k, v in info.items() if k != "heading"} for mark, info in marks.items()}
             for name, marks in sets.MARKS.items()},
    "characters": sorted(characters.CHARACTERS),
}, indent=1, default=list), encoding="utf-8")
print("CATALOGUE", out)
