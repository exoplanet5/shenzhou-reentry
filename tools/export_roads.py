#!/usr/bin/env python3
"""Roads & rail layer for this page: the launch-page template's exporter with this page's extents.

    ~/.venvs/astro313/bin/python tools/export_roads.py            # fetch what is missing from Overpass, then export
    ~/.venvs/astro313/bin/python tools/export_roads.py --offline  # from the cached Overpass answers only

Extent 75-102 E, 36.3-46 N (the entry corridor from the Pamirs to Dongfeng): motorways, trunk and primary roads and
main-line railways; secondary roads around the landing site. Writes docs/data/roads-{coarse,medium,fine}.json and
ROADS-LICENSE.txt and sets the manifest's roads flag; the raw Overpass cache is out/osm/ (not committed). The files
survive tools/build_page.py --upgrade, so run this only to refresh the OSM data. The layer starts on here because
tools/export_mission.py sets meta.layer_defaults.roads."""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPORTER = Path.home() / 'launch' / 'launch-page-template' / 'tools' / 'export_roads.py'
EXTENT = '75,102,36.3,46'
SECONDARY = '98,102,39.5,43.5'                         # around Dongfeng (41.654 N 100.754 E)

if __name__ == '__main__':
    sys.exit(subprocess.run([sys.executable, str(EXPORTER), str(ROOT), '--extent', EXTENT, '--secondary-extent', SECONDARY,
                             '--cache', str(ROOT / 'out' / 'osm'), *sys.argv[1:]]).returncode)
