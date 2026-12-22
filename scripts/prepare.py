"""Create a local map from the published OSM extract. No rental records required."""
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    scope = ROOT / 'data' / 'scope.json'
    scope.parent.mkdir(parents=True, exist_ok=True)
    if not scope.exists():
        shutil.copyfile(ROOT / 'config' / 'scope.json', scope)
    for script in ('basemap_places.py', 'basemap.py', 'metro.py'):
        subprocess.run([sys.executable, '-B', str(ROOT / 'scripts' / script)], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
