"""Render Shanghai metro geometry from a Geofabrik extract, with no runtime API."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "metro"
sys.path.insert(0, str(WORK / "vendor"))
import osmium as osm

URL = "https://download.geofabrik.de/asia/china/shanghai/shanghai-261217.osm.pbf"
SHA256 = "1880cfe10a5784cf3bcedcf296417ac0364c71a60dbd4e5cbff553eb4e464c13"
# One full, local service for each branch. Do not also render the return tracks.
ROUTES = {
    "1": [199200], "2": [5611325], "3": [196738], "4": [196854],
    "5": [214779, 9170631], "6": [214736], "7": [6819599],
    "8": [196737], "9": [214629], "10": [199189, 7452117],
    "11": [5611108, 5611110], "12": [5498699], "13": [214631],
    "14": [10557250], "15": [12231216], "16": [5178631],
    "17": [6325787], "18": [10095916], "浦江": [8167020],
    "磁浮": [443258], "市域机场线": [16404066], "金山铁路": [8019733],
}
EXTRA_NAMES = {"磁浮": "磁浮线", "浦江": "浦江线", "市域机场线": "市域机场线", "金山铁路": "金山铁路"}
# Route 16404066 has no OSM colour. This is a display choice.
AIRPORT_COLOUR = "#356593"
SOURCES = [
    {"name": "© OpenStreetMap contributors", "url": "https://www.openstreetmap.org/copyright",
     "license": "ODbL 1.0", "licenseUrl": "https://opendatacommons.org/licenses/odbl/1-0/"},
    {"name": "Geofabrik 上海 2026-12-17", "url": URL, "sha256": SHA256},
    {"name": "浦东新区建设和交通委员会 · 龙居路站过站不停",
     "url": "https://liuyan.people.com.cn/threads/content/?tid=26185230"},
    {"name": "金山区人民政府 · 金山铁路各站信息",
     "url": "https://www.shanghai.gov.cn/nw17239/20260313/cc9fe6e3e47a47aca3a55b29cd0fb089.html"},
]


def checked_file(path):
    if path is None:
        WORK.mkdir(parents=True, exist_ok=True)
        cache = ROOT / "work/basemap/shanghai-latest.osm.pbf"
        if cache.exists() and hashlib.sha256(cache.read_bytes()).hexdigest() == SHA256:
            return cache
        path = WORK / "shanghai-261217.osm.pbf"
        if not path.exists():
            print("Fetching", URL)
            with urllib.request.urlopen(URL, timeout=180) as response:
                body = response.read()
            if hashlib.sha256(body).hexdigest() != SHA256:
                raise ValueError("Unexpected download checksum")
            path.write_bytes(body)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Wrong PBF snapshot. Review the routes and checksum before updating.")
    return path


def read_routes(path):
    selected = [rid for line in ROUTES.values() for rid in line]
    routes = {}
    ways = set()
    for r in osm.FileProcessor(path, osm.osm.RELATION).with_filter(osm.filter.IdFilter(selected)):
        stops = [m.ref for m in r.members if m.type == "n"
                 and m.role in ("stop", "stop_entry_only", "stop_exit_only")]
        tracks = [m.ref for m in r.members if m.type == "w" and m.role == ""]
        if r.id == 5611110:
            # Kunshan is outside the Shanghai map. End the line at Anting.
            if stops[-4] != 3800185048:
                raise ValueError("Review the municipal boundary at Anting")
            stops = stops[:-3]
            tracks = tracks[:tracks.index(68578444) + 1]
        routes[r.id] = (dict(r.tags), stops, tracks)
        ways.update(tracks)
    by_id = {}
    proc = osm.FileProcessor(path, osm.osm.WAY)
    for w in proc.with_filter(osm.filter.IdFilter(ways)):
        by_id[w.id] = [n.ref for n in w.nodes]
    node_ids = {n for track in by_id.values() for n in track}
    nodes = {n.id: (n.tags.get("name"), round(n.lon, 6), round(n.lat, 6))
             for n in osm.FileProcessor(path, osm.osm.NODE).with_filter(osm.filter.IdFilter(node_ids))}
    return routes, by_id, nodes


def ordered_track(tracks, stops, ways):
    """Stitch matching OSM endpoints and remove turnback tracks past the terminal."""
    result = []
    for wid in tracks:
        part = ways[wid]
        if (result and result[-1] == part[-1]) or (not result and part[0] in ways[tracks[1]]):
            part = part[::-1]
        if result and result[-1] != part[0]:
            raise ValueError(f"Disconnected track at way {wid}")
        result.extend(part[1:] if result else part)
    result = result[result.index(stops[0]):len(result) - result[::-1].index(stops[-1])]
    stop_set = set(stops)
    if [n for n in result if n in stop_set] != stops:
        raise ValueError("Track shape does not match the ordered station list")
    return result


def build(path):
    routes, ways, nodes = read_routes(checked_file(path))
    stations, lines = {}, []
    for ref, rids in ROUTES.items():
        paths = []
        for rid in rids:
            tags, stops, tracks = routes[rid]
            if tags["ref"] != ref:
                raise ValueError(f"Route mismatch {rid}")
            track = ordered_track(tracks, stops, ways)
            paths.append([nodes[n][1:] for n in track])
            for n in stops:
                name, lng, lat = nodes[n]
                if not name:
                    raise ValueError(f"Missing stop name {n}")
                if ref == "14" and name == "龙居路":
                    continue
                if ref == "金山铁路" and n == 1103394768 and name == "上海南":
                    name = "上海南站"
                stations.setdefault(name, {})[ref, n] = (lng, lat)
        color = AIRPORT_COLOUR if ref == "市域机场线" else tags["colour"]
        lines.append(dict(id=ref, name=EXTRA_NAMES.get(ref, ref + "号线"), color=color, paths=paths))
        if ref == "金山铁路":
            lines[-1]["kind"] = "市域铁路"
    points = []
    for name, positions in stations.items():
        # Do not shift metro-based search centres when a suburban platform is added.
        anchors = [xy for (ref, _), xy in positions.items() if ref != "金山铁路"]
        lng, lat = [round(statistics.mean(values), 6) for values in zip(*(anchors or positions.values()))]
        platforms = [dict(line=ref, lng=x, lat=y) for (ref, _), (x, y) in positions.items()]
        refs = list(dict.fromkeys(p["line"] for p in platforms))
        points.append(dict(id=name, name=name, lng=lng, lat=lat, lines=refs, platforms=platforms))
    if len(points) != 419 or sum(len(s["lines"]) for s in points) != 537:
        raise ValueError("Unexpected station inventory")
    return {"stations": points, "lines": lines, "sources": SOURCES}


def english_names(path, stations):
    labels = {}
    for node in osm.FileProcessor(path, osm.osm.NODE).with_filter(osm.filter.KeyFilter("railway")):
        if node.tags.get("railway") not in ("station", "stop"):
            continue
        name = node.tags.get("name")
        english = node.tags.get("name:en")
        if name in stations and english:
            labels.setdefault(english, set()).add(name)
    return {k: next(iter(v)) for k, v in sorted(labels.items()) if len(v) == 1}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pbf", type=Path, help="Local Geofabrik Shanghai extract (2026-12-17)")
    args = parser.parse_args()
    path = checked_file(args.pbf)
    data = build(path)
    labels = english_names(path, {s['name'] for s in data['stations']})
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    for dest, contents in [
        ("data/station_names.json", json.dumps(labels, ensure_ascii=False, sort_keys=True)),
        ("data/metro.json", payload + "\n"),
        ("web/data/metro.js", "window.METRO=" + payload + ";\n")
    ]:
        file = ROOT / dest
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(contents, encoding="utf-8", newline="\n")
    print(len(data["stations"]), "unique stations,", len(data["lines"]), "lines")


if __name__ == "__main__":
    main()
