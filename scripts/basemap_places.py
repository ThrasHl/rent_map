"""Generate a local OSM place index with source references and WGS84 label points."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work/basemap"
PBF = WORK / "shanghai-latest.osm.pbf"
ARCHIVE = "https://download.geofabrik.de/asia/china/shanghai/shanghai-261217.osm.pbf"
SUM = "1880cfe10a5784cf3bcedcf296417ac0364c71a60dbd4e5cbff553eb4e464c13"
sys.path.insert(0, str(WORK / "site"))

import osmium as osm
import shapely as shp


def input_file():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pbf", type=Path, help="Use a separate, manually downloaded Shanghai extract.")
    opts = parser.parse_args()
    if opts.pbf:
        return opts.pbf
    WORK.mkdir(exist_ok=True, parents=True)
    if not PBF.exists():
        tmp = PBF.with_suffix(".download")
        urllib.request.urlretrieve(ARCHIVE, tmp)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != SUM:
            raise ValueError("Unexpected snapshot checksum")
        tmp.replace(PBF)
    if hashlib.sha256(PBF.read_bytes()).hexdigest() != SUM:
        raise ValueError("Snapshot differs from dated release. For newer data explicitly set --pbf.")
    return PBF


def save(path, obj, js=False):
    target = ROOT / path
    target.parent.mkdir(exist_ok=True, parents=True)
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if js:
        data = "window.BASEMAP=" + data + ";"
    tmp = WORK / (target.name + ".tmp")
    tmp.write_text(data + "\n", encoding="utf-8")
    tmp.replace(target)
    print(path, target.stat().st_size, "bytes")


def index(path):
    db = []
    fac = osm.geom.WKBFactory()
    data = osm.FileProcessor(path).with_areas().with_filter(
        osm.filter.EntityFilter(osm.osm.NODE | osm.osm.AREA)
    ).with_filter(osm.filter.KeyFilter("place", "landuse", "residential", "building", "addr:housenumber"))
    for elt in data:
        t = elt.tags
        address = t.get("addr:full") or t.get("address") or ""
        if not address and t.get("addr:street") and t.get("addr:housenumber"):
            address = t["addr:street"] + t["addr:housenumber"]
        name = t.get("name:zh") or t.get("name") or ""
        if not name and not address:
            continue
        tag = next((key for key in ("landuse", "building", "place", "residential") if t.get(key)), None)
        if not tag and not address:
            continue
        if elt.is_node():
            lng, lat = elt.location.lon, elt.location.lat
            ref = f"node/{elt.id}"
        else:
            try:
                g = shp.from_wkb(fac.create_multipolygon(elt))
            except RuntimeError as error:
                print(error)
                continue
            p = g.centroid
            if not g.covers(p):
                p = g.representative_point()
            lng, lat = p.x, p.y
            ref = ("way/" if elt.from_way() else "relation/") + str(elt.orig_id())
        db.append(dict(name=name, lng=round(lng, 6), lat=round(lat, 6), osm=ref,
                       address=address, kind=tag+"="+t[tag] if tag else "address"))
    return sorted(db, key=lambda e: (e["name"], e["osm"]))


if __name__ == "__main__":
    rows = index(input_file())
    print(len(rows), "entries")
    save("data/basemap_places.json", rows)
