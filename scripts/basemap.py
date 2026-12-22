"""Build the static Shanghai OSM basemap. No live web requests in the map viewer."""
from collections import defaultdict
import json
import urllib.parse
import urllib.request

from basemap_districts import districts, dazhi
from basemap_places import WORK, PBF, ARCHIVE, input_file, osm, save, shp

OVERPASS = "https://ovp.dresel.systems/api-as/interpreter"
QUERY = '[out:json][timeout:60];way["natural"="coastline"](30.46,120.69,32.05,122.57);out geom;'
ROADS = {
    "major": {"motorway", "motorway_link", "trunk", "trunk_link"},
    "secondary": {"primary", "primary_link", "secondary", "secondary_link"},
    "minor": {"tertiary", "tertiary_link", "residential", "unclassified", "living_street", "pedestrian"}
}
ROAD_LAYER = {kind: layer for layer, values in ROADS.items() for kind in values}
STREAMS = {"river", "canal", "stream", "drain"}
PARKS = {"park", "garden", "nature_reserve", "golf_course"}
PLACES = {"town", "suburb", "quarter"}


def ocean():
    # The Shanghai extract does not include all of the Yangtze estuary.
    # Use a surrounding OSM coastline extract to polygonize the sea and islands.
    cache = WORK / "shore.json"
    if not cache.is_file():
        query = urllib.parse.urlencode({"data": QUERY})
        req = urllib.request.Request(OVERPASS + "?" + query, headers={"User-Agent": "LocalShanghaiRentMap/1.0"})
        with urllib.request.urlopen(req, timeout=90) as response:
            payload = response.read()
        if not json.loads(payload).get("elements"):
            raise ValueError("OSM coastal extract unavailable")
        cache.write_bytes(payload)
    source = json.loads(cache.read_bytes())
    lines = shp.MultiLineString([[(p["lon"], p["lat"]) for p in way["geometry"]]
        for way in source["elements"] if way["tags"]["natural"] == "coastline"])
    window = shp.box(120.8, 30.5, 122.45, 32)
    shoreline = shp.union_all([window.boundary, lines.intersection(window)])
    faces = shp.polygonize(shp.get_parts(shoreline))
    # Select the face spanning most of the eastern edge, keeping every island as a hole.
    east = shp.LineString([(122.45, 30.5), (122.45, 32)])
    sea, = [face for face in faces.geoms if face.intersection(east).length > east.length / 2]
    if not sea.is_valid or len(sea.interiors) < 3:
        raise ValueError("Incomplete estuary coastline")
    return sea, source["osm3s"]["timestamp_osm_base"]


def polygon(g, tolerance=0.000025):
    # Match the display precision and avoid sub-metre slivers.
    geom = shp.set_precision(g.simplify(tolerance), 0.00001)
    return [shp.geometry.mapping(p)["coordinates"] for p in shp.get_parts(geom)
            if p.geom_type == "Polygon" and not p.is_empty]


def label(name, p, kind):
    return dict(name=name, lng=round(p.x, 5), lat=round(p.y, 5), kind=kind)


def add_landscape(path, result):
    fac = osm.geom.WKBFactory()
    labels = result["labels"]
    areas = osm.FileProcessor(path).with_areas().with_filter(osm.filter.EntityFilter(
        osm.osm.AREA
    )).with_filter(osm.filter.KeyFilter("leisure", "landuse", "natural"))
    for area in areas:
        tags = area.tags
        if tags.get("natural") == "water":
            layer = "water"
        elif (tags.get("leisure") in PARKS or tags.get("landuse") in {"forest", "grass", "meadow"}
              or tags.get("natural") in {"wood", "grassland"}):
            layer = "green"
        else:
            continue
        try:
            g = shp.from_wkb(fac.create_multipolygon(area))
        except RuntimeError as error:
            print("OSM polygon skipped:", error)
            continue
        name = tags.get("name:zh") or tags.get("name")
        if name and tags.get("leisure") in PARKS and g.area >= 0.000002:
            labels.append(label(name, g.representative_point(), "park"))
        for part in g.geoms:
            if part.area > 0.00000010:
                if not part.is_valid:
                    part = shp.make_valid(part)
                result[layer].extend(polygon(part))

    for n in osm.FileProcessor(path, osm.osm.NODE).with_filter(osm.filter.KeyFilter("place")):
        name = n.tags.get("name:zh") or n.tags.get("name")
        if name and n.tags["place"] in PLACES:
            labels.append(label(name, shp.Point(n.location.lon, n.location.lat), n.tags["place"]))


def add_roads_and_streams(path, result):
    fac = osm.geom.WKBFactory()
    grouped = defaultdict(list)
    data = osm.FileProcessor(path).with_locations().with_filter(
        osm.filter.EntityFilter(osm.osm.WAY)
    ).with_filter(osm.filter.KeyFilter("highway", "waterway"))
    for way in data:
        t = way.tags
        if t.get("waterway") in STREAMS:
            layer = "streams"
        else:
            layer = ROAD_LAYER.get(t.get("highway"))
        if not layer:
            continue
        try:
            line = shp.from_wkb(fac.create_linestring(way))
        except RuntimeError as error:
            print("OSM line skipped:", error)
            continue
        name = t.get("name:zh") or t.get("name") or ""
        grouped[layer, name].append(line)

    for (layer, name), pieces in grouped.items():
        merged = shp.line_merge(shp.MultiLineString(pieces))
        lines = shp.get_parts(merged)
        if name and len(name) <= 12 and len(lines):
            longest = max(lines, key=lambda line: line.length)
            if longest.length > (0.010 if layer == "minor" else 0.006):
                p = longest.interpolate(0.5, normalized=True)
                result["labels"].append(label(name, p, "river" if layer == "streams" else "road"))
        simplified = shp.simplify(lines, 0.00003, preserve_topology=False)
        for geom in shp.set_precision(simplified, 0.00001):
            if not geom.is_empty:
                result[layer].append(list(geom.coords))


if __name__ == "__main__":
    pbf = input_file()
    sea, coast_date = ocean()
    output = dict(districts=districts(pbf), green=[], water=polygon(sea), streams=[],
                  major=[], secondary=[], minor=[], labels=[])
    dazhi(pbf)
    add_landscape(pbf, output)
    add_roads_and_streams(pbf, output)
    for key, items in output.items():
        print(key, len(items))
    output["attribution"] = {
        "credit": "© OpenStreetMap contributors",
        "url": "https://www.openstreetmap.org/copyright",
        "license": "https://opendatacommons.org/licenses/odbl/1-0/",
        "source": ARCHIVE if pbf == PBF else pbf.name,
        "shoreline": OVERPASS,
        "shorelineDate": coast_date,
        "crs": "WGS84",
    }
    save("web/data/basemap.js", output, js=True)
