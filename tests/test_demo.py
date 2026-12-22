"""Public demo must build and run without any real residential observations."""
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import demo


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = demo.ROOT / "work"
        work.mkdir(exist_ok=True)
        temp = TemporaryDirectory(dir=work)
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        # Recreate a public checkout: no private rent.js, data archives, or capture cache.
        cls.html, cls.assets = demo.demo_html((demo.ROOT/"index.html").read_text(encoding="utf8"))
        for f in ("index.html", "data/scope.json", "data/basemap_dazhi.json", *cls.assets):
            dst = cls.root/f
            dst.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(demo.ROOT/f, dst)
        cls.result = demo.publish(cls.root)
        cls.rent = (cls.result/demo.RENT_JS).read_text(encoding="utf8")
        cls.data = json.loads(cls.rent.removeprefix("window.RENT=").strip().removesuffix(";"))

    def test_public_only(self):
        paths = {p.relative_to(self.result).as_posix() for p in self.result.rglob("*") if p.is_file()}
        self.assertEqual(paths, self.assets | demo.GENERATED)
        self.assertIn("模拟数据", self.html)
        self.assertTrue(self.data["demo"])
        for row in self.data["rows"]:
            self.assertTrue(row["name"].startswith("模拟"))
            self.assertTrue(row["source"].startswith("模拟"))
            self.assertTrue(row["url"].startswith("web/simulation.html#sample-"))
        self.assertNotIn("https:", self.rent)
        self.assertNotIn("http:", self.rent)

    def test_public_guide(self):
        app = (self.result/"web"/"app.js").read_text(encoding="utf8")
        self.assertIn("模拟数据与统计说明", app)
        for private in ("我爱我家", "SmartShanghai", "PRIVATE GUIDE"):
            self.assertNotIn(private, app)
        for bad in ("", "// BEGIN PRIVATE GUIDE", "// END PRIVATE GUIDE",
                    "// BEGIN PRIVATE GUIDE\n// BEGIN PRIVATE GUIDE"):
            with self.assertRaises(ValueError):
                demo.public_app(bad)

    def test_months_and_units(self):
        rows, scope = self.data["rows"], self.data["scope"]
        self.assertEqual({r["areaBasis"] for r in rows},
                         {"整套面积", "平台面积", "房间面积", "户型估算", "项目公示"})
        self.assertEqual({r["month"] for r in rows}, {m.isoformat()[:7] for m,_ in
                         demo.periods(scope["start"], scope["end"])})
        for r in rows:
            self.assertNotIn(r["district"],scope["exclude"])
            self.assertTrue(scope["start"] <= r["date"] <= scope["end"])
            if "rent" in r:
                self.assertAlmostEqual(r["price"], r["rent"]/r["area"], delta=.0001)
            if r["areaBasis"]=="户型估算":
                self.assertAlmostEqual(r["area"], r["totalArea"]/(r["bedrooms"]+r["hallWeight"]*r["halls"]))
            if r["areaBasis"]=="房间面积":
                self.assertEqual(r["area"],r["roomArea"])

    def test_private_files_ignored(self):
        marker = "PRIVATE_DATA_FOR_TEST"
        private = self.root/demo.RENT_JS
        private.write_text(marker, encoding="utf8")
        (self.root/"web"/"private.js").write_text(marker, encoding="utf8")
        (self.root/"work"/"cache.txt").write_text(marker, encoding="utf8")
        self.assertEqual(demo.publish(self.root), self.result)
        self.assertEqual(private.read_text(encoding="utf8"), marker)
        self.assertEqual((self.result/demo.RENT_JS).read_text(encoding="utf8"), self.rent)
        self.assertFalse((self.result/"web"/"private.js").exists())

    def test_unreviewed_assets_blocked(self):
        with self.assertRaises(ValueError):
            demo.demo_html(self.html + '<script src="web/private.js"></script>')
        with self.assertRaises(ValueError):
            demo.check_links({"web/app.js": "https://example.invalid/private"})
        extra=self.result/"old-snapshot.json"
        extra.write_text("private",encoding="utf8")
        try:
            with self.assertRaisesRegex(ValueError,"额外文件"):
                demo.publish(self.root)
            self.assertEqual(extra.read_text(encoding="utf8"), "private")
        finally:
            extra.unlink()


if __name__ == "__main__":
    unittest.main()
