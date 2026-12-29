import os
import json
from io import BytesIO
from zipfile import ZipFile
from pathlib import Path
import unittest

from devices.b2500 import guide, workshop

ROOT = Path(__file__).resolve().parents[2]


class Guide(unittest.TestCase):
    def test_all_recipes_explained(self):
        names = {path.stem for path in (ROOT / 'recipes/b2500').glob('*.json')}
        self.assertEqual(set(guide.EXPLANATIONS), names)
        self.assertLessEqual(workshop.PRESETS.keys(), names)

    @unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'both stock files')
    def test_guide_matches_version(self):
        for key, version in [('B2500_V230', 'V230.7'), ('B2500_STOCK', 'V232.2')]:
            path = Path(os.environ[key])
            text = guide.guide(path)
            self.assertIn(version, text)
            self.assertIn('discovery.json', text)
            self.assertEqual('live-control.json' in text, version == 'V232.2')
            html = workshop.page(path.read_bytes()).decode()
            self.assertIn('rollback-emu', html)
            self.assertIn(guide.EXPLANATIONS['discovery'], html)

            for name in guide.inspect(path.read_bytes())['recipes']:
                self.assertIn(f'name=example value="{Path(name).stem}"', html)
                with ZipFile(BytesIO(workshop.bundle(path.read_bytes(), 'example='+Path(name).stem))) as z:
                    recipe = json.loads((ROOT / 'recipes/b2500' / name).read_text())
                    self.assertEqual(json.loads(z.read('recipe.json')), recipe)
            for form in ('example=portable&preset=adaptive', 'example=../portable', 'example=lab&mqtt_port=80'):
                with self.assertRaises(ValueError):
                    workshop.bundle(path.read_bytes(), form)
