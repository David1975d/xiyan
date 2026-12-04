"""Build only the reviewed static assets for Cloudflare Pages."""
from pathlib import Path
from shutil import copyfile

root = Path(__file__).resolve().parent.parent
output = root / "portfolio-dist"
output.mkdir(exist_ok=True)

for name in ("index.html", "samples.json", "demo.js"):
    copyfile(root / "portfolio" / name, output / name)
copyfile(root / "frontend" / "negative.css", output / "negative.css")

expected = {"index.html", "samples.json", "demo.js", "negative.css"}
if {path.name for path in output.iterdir()} != expected:
    raise SystemExit("Unexpected files in portfolio-dist. Build from a clean checkout.")
