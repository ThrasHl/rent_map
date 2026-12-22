"""Build the municipal district overlay from the OSM Shanghai relation."""
from basemap_places import input_file, save, osm, shp


def districts(path):
    fac = osm.geom.WKBFactory()
    identifiers = []
    for rel in osm.FileProcessor(path, osm.osm.RELATION).with_filter(
        osm.filter.TagFilter(("admin_level", "4"))
    ):
        if rel.tags.get("name") == "上海市":
            identifiers.extend(m.ref for m in rel.members if m.type == "r" and m.role == "subarea")

    names, labels, edges = {}, {}, {}
    for rel in osm.FileProcessor(path, osm.osm.RELATION).with_filter(osm.filter.IdFilter(identifiers)):
        if rel.tags.get("admin_level") != "6" or rel.tags.get("boundary") != "administrative":
            raise ValueError("Check Shanghai subarea structure")
        names[rel.id] = rel.tags["name"]
        labels[rel.id] = next(m.ref for m in rel.members if m.type == "n" and m.role in ("label", "admin_centre"))
        edges[rel.id] = [(m.ref, m.role) for m in rel.members if m.type == "w"]
    if len(names) != 16:
        raise ValueError("Check current number of Shanghai districts")
    nodes = {n.id: (n.location.lon, n.location.lat) for n in
             osm.FileProcessor(path, osm.osm.NODE).with_filter(osm.filter.IdFilter(labels.values()))}
    geometries = {}
    for area in osm.FileProcessor(path).with_areas().with_filter(
        osm.filter.EntityFilter(osm.osm.AREA)
    ).with_filter(osm.filter.TagFilter(("admin_level", "6"))):
        if not area.from_way() and area.orig_id() in names:
            geometries[area.orig_id()] = shp.from_wkb(fac.create_multipolygon(area))

    # Some out-of-province exclave ways are absent in the Shanghai extract.
    # Only accept actual, closed outer rings. No interpolation over missing segments.
    for rid in sorted(set(names) - set(geometries)):
        if any(role != "outer" for _, role in edges[rid]):
            raise ValueError(f"Incomplete relation with inner rings: {rid}")
        refs = {ref for ref, _ in edges[rid]}
        ways = [shp.from_wkb(fac.create_linestring(way)) for way in
                osm.FileProcessor(path).with_locations().with_filter(
                    osm.filter.EntityFilter(osm.osm.WAY)
                ).with_filter(osm.filter.IdFilter(refs))]
        faces, *discard = shp.polygonize_full(ways)
        if not ways or any(not g.is_empty for g in discard):
            raise ValueError(f"Incomplete district ring: {rid}")
        geometries[rid] = shp.MultiPolygon(list(faces.geoms))
        print("Closed from local OSM ways", names[rid], len(ways), "of", len(refs))

    output = []
    for rid in identifiers:
        g = geometries[rid]
        lng, lat = nodes[labels[rid]]
        if not g.is_valid or not g.covers(shp.Point(lng, lat)):
            raise ValueError(f"Check district geometry or label: {rid}")
        if any(g.intersection(other).area > 1e-10 for key, other in geometries.items() if key != rid):
            raise ValueError(f"District overlap: {rid}")
        polys = [shp.geometry.mapping(p)["coordinates"] for p in g.geoms]
        output.append(dict(name=names[rid], lng=lng, lat=lat, polygons=polys, osm=f"relation/{rid}"))
    save("data/basemap_districts.json", output)
    return output


def dazhi(path):
    fac = osm.geom.WKBFactory()
    relations = osm.FileProcessor(path, osm.osm.RELATION).with_filter(osm.filter.IdFilter([9079590]))
    ids = [m.ref for r in relations if r.tags.get("name") == "大治河"
           for m in r.members if m.type == "w" and m.role == "main_stream"]
    ways = [shp.from_wkb(fac.create_linestring(w)) for w in
            osm.FileProcessor(path).with_locations().with_filter(
                osm.filter.EntityFilter(osm.osm.WAY)
            ).with_filter(osm.filter.IdFilter(ids))]
    line = shp.line_merge(shp.MultiLineString(ways), directed=True)
    if len(ways) != len(ids) or not ids or line.geom_type != "LineString":
        raise ValueError("Check Dazhi River main stream geometry")
    coords = list(line.coords)
    if any(p[0] >= q[0] for p, q in zip(coords, coords[1:])):
        raise ValueError("Main stream longitude no longer strictly increasing")
    save("data/basemap_dazhi.json", coords)


if __name__ == "__main__":
    pbf = input_file()
    dazhi(pbf)
    districts(pbf)
