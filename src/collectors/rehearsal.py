"""Generate offline, deterministic mock responses using the local map for anchors."""
from scripts import build


def generate():
    def anchor(region):
        for name, points in sorted(build.PLACES.items()):
            if len(points) == 1 and build.district(points[0]['lng'], points[0]['lat']) == region:
                return name, points[0]
        raise ValueError('地图缺少演练所需的唯一地名，请检查本地底图')

    day = "2026-12-18"
    pages, listings = [], []
    for index, (area, district) in enumerate(((60, "普陀"), (75, "静安"))):
        region = district + "区"
        name, point = anchor(region)
        pages.append(dict(items=[dict(communityname=name, renttypename="整租",
                     regionname=region, price=str(area * 100), area=str(area), flag=0,
                     houseid=f"DEMO-{index}", roomid="")], pages=2))
        rooms = [[3, 9000, 90]] if not index else [[0, 3000, 30], [0, 3600, 36]]
        listings.append(dict(type="studio" if index else "property", titleZh=f"模拟住宅{index}",
            districtZh=district, streetZh=f"演练地点{index}", urlZh=f"/zh/demo-{index}/",
            rooms=rooms, point=[point["lng"], point["lat"]], precision="street_or_lane_verified",
            stale=False, updated="2026-09-01"))
    return dict(day=day, gov=pages, market=dict(date=day, listings=listings), simulation=True)
