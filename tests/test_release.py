"""Check public package contents without touching the live map, inbox or database."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts import check_public, demo, release


class ReleaseTests(unittest.TestCase):
    def test_public_paths(self):
        private=['data/metro.json','data/basemap_places.json','web/data/basemap.js','web/data/metro.js','config/collect_demo.json','docs/preview.png','work/leases.json','web/data/rent.js','data/observations.json','scripts/extra_other.py',
                 'data/contracts.md','scripts/public_contracts.py','work/log.txt','local.sqlite3']
        self.assertEqual(check_public.blocked(private+list(check_public.ALLOWED)),sorted(private))

    def test_demo_only(self):
        self.assertRaises(ValueError,release.release,False,1)
        work=demo.ROOT/'work'
        work.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=work) as directory:
            root=Path(directory)
            files={'index.html':'地图',demo.RENT_JS:'模拟数据'}
            with patch.object(demo,'public_files',return_value=files), \
                 patch.object(release,'private_files',side_effect=AssertionError):
                dest=release.release(root=root)
                raw=dest.read_bytes()
                self.assertEqual(release.release(root=root).read_bytes(),raw)
                self.assertIn(sha256(raw).hexdigest(),dest.with_suffix('.zip.sha256').read_text())
                with ZipFile(dest) as z:
                    self.assertEqual(sorted(z.namelist()),sorted(files))
                    self.assertEqual(z.read(demo.RENT_JS).decode(),'模拟数据')
