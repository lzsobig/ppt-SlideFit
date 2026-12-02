"""PDF crops preserve displayed-page geometry and auditable source locations."""
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import media_assets
import pdf_assets
import workbench as w

try:
    import pymupdf
except ImportError:
    pymupdf = None


@unittest.skipIf(pymupdf is None, 'PDF region tests need optional PyMuPDF')
class PdfAssetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'material.pdf'
        self.spec = self.root / 'regions.json'
        self.manifest = self.root / 'media' / 'assets.json'
        self.preview_dir = self.root / 'pdf-preview'
        with pymupdf.open() as document:
            page = document.new_page(width=200, height=300)
            for rectangle, rgb in [((0, 0, 100, 150), (1, 0, 0)),
                                   ((100, 0, 200, 150), (0, 1, 0)),
                                   ((0, 150, 100, 300), (0, 0, 1)),
                                   ((100, 150, 200, 300), (1, 1, 0))]:
                page.draw_rect(rectangle, color=None, fill=rgb)
            page.insert_text((20, 40), 'Fig. S2. Vector specimen comparison')
            page.insert_text((20, 80), 'Table A.1: Measurements')
            page.set_rotation(90)

            page = document.new_page(width=200, height=300)
            scanned = io.BytesIO()
            Image.new('RGB', (150, 300), '#e0c08c').save(scanned, 'PNG')
            page.insert_image(page.rect, stream=scanned.getvalue())

            page = document.new_page(width=200, height=300)
            page.insert_text((20, 40), 'Body mentions Figure 4 here.')
            document.save(self.source)

    def region(self, **options):
        return {'page': 1, 'crop': [0, 0, .5, .5], 'figure': 'Fig. S2',
                'panels': ['a', 'b'], 'source_sha256': w.sha(self.source), **options}

    def test_cli_previews_candidates_and_scan_fallback(self):
        subprocess.run([sys.executable, str(SCRIPTS / 'pdf_assets.py'), 'inspect', str(self.source),
                        '-o', str(self.preview_dir)], capture_output=True, check=True)
        inspection = w.read_json(self.preview_dir / 'inspection.json')
        self.assertEqual(inspection['source_sha256'], w.sha(self.source))
        self.assertEqual(inspection['page_count'], 3)
        self.assertEqual(inspection['crop_space'], pdf_assets.CROP_SPACE)
        first, second, third = inspection['pages']
        self.assertEqual(first['page'], 1)
        self.assertEqual(first['rotation'], 90)
        self.assertEqual(first['status'], 'caption_candidates')
        self.assertEqual(first['preview']['width'], 400)
        self.assertEqual(first['preview']['sha256'], w.sha(first['preview']['path']))
        by_category = {candidate['kind']: candidate for candidate in first['caption_candidates']}
        figure = by_category['figure']
        self.assertEqual(figure['label'], 'Fig. S2')
        self.assertGreater(figure['caption_bbox'][0], .8)
        self.assertAlmostEqual(figure['caption_bbox'][1], .1)
        self.assertEqual(by_category['table']['label'], 'Table A.1')
        self.assertEqual(second['status'], 'no_extractable_text')
        self.assertEqual(second['caption_candidates'], [])
        self.assertTrue(Path(second['preview']['path']).is_file())
        self.assertEqual(third['status'], 'no_caption_candidates')

    def test_cli_rotated_crop_provenance_and_atlas(self):
        photo = self.root / 'provided.png'
        Image.new('RGB', (12, 20), 'pink').save(photo)
        w.write_json(self.spec, {'regions': [self.region(), self.region(label='Second reference')]})
        subprocess.run([sys.executable, str(SCRIPTS / 'media_assets.py'), str(self.source), str(photo),
                        '--pdf-regions', str(self.spec), '-o', str(self.manifest), '--atlas'],
                       capture_output=True, check=True)
        catalog = media_assets.verify(self.manifest)
        self.assertEqual(catalog['schema'], 'ppt-slidefit-material-assets.v1')
        self.assertEqual(catalog['warnings'], [])
        asset, provided = catalog['assets']
        self.assertEqual(provided['source_kind'], 'provided')
        self.assertEqual(asset['source_kind'], 'extracted')
        self.assertFalse(asset['reviewed'])
        self.assertEqual(len(asset['contexts']), 2)
        context = asset['contexts'][0]
        self.assertEqual(context['source'], str(self.source))
        self.assertEqual(context['source_sha256'], w.sha(self.source))
        self.assertEqual(context['page'], 1)
        self.assertEqual(context['crop'], [0, 0, .5, .5])
        self.assertEqual(context['crop_space'], pdf_assets.CROP_SPACE)
        self.assertEqual(context['figure'], 'Fig. S2')
        self.assertEqual(context['panels'], ['a', 'b'])
        self.assertFalse(context['redrawn'])
        self.assertEqual(context['asset_sha256'], w.sha(asset['path']))
        self.assertEqual(context['asset_sha256'], asset['sha256'])
        self.assertEqual(asset['contexts'][1]['label'], 'Second reference')
        self.assertEqual(context['render_dpi'], 300)
        with Image.open(asset['path']) as image:
            self.assertEqual(image.size, (625, 417))
            self.assertEqual(image.getpixel((50, 50)), (0, 0, 255))
        atlas = w.read_json(self.manifest.parent / 'previews' / 'atlas.json')
        self.assertEqual(atlas['sheets'][0]['items'][0]['contexts'][0], context)

        context['asset_sha256'] = '0' * 64
        w.write_json(self.manifest, catalog)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            media_assets.verify(self.manifest)
        context['asset_sha256'] = asset['sha256']
        w.write_json(self.manifest, catalog)
        self.source.write_bytes(self.source.read_bytes() + b'\n')
        with self.assertRaisesRegex(ValueError, 'source changed'):
            media_assets.verify(self.manifest)

    def test_renderer_preserves_origin_of_displayed_cropbox(self):
        trimmed = self.root / 'trimmed.pdf'
        with pymupdf.open() as document:
            page = document.new_page(width=400, height=300)
            page.draw_rect((90, 60, 220, 210), color=None, fill=(0, 0, 1))
            page.draw_rect((220, 60, 350, 210), color=None, fill=(1, 0, 0))
            page.set_cropbox(pymupdf.Rect(90, 60, 350, 210))
            page.set_rotation(180)
            document.save(trimmed)
        region = self.region(crop=[0, .25, .5, .5], source_sha256=w.sha(trimmed))
        w.write_json(self.spec, {'regions': [region]})
        asset = media_assets.extract([trimmed], self.manifest, self.spec)['assets'][0]
        with Image.open(asset['path']) as image:
            self.assertEqual(image.getpixel((100, 100)), (255, 0, 0))

    def test_missing_region_is_reported_without_pdf_dependency(self):
        with mock.patch.object(pdf_assets, 'open_pdf', side_effect=AssertionError('Backend must stay optional')):
            result = media_assets.extract([self.source], self.manifest)
        self.assertEqual(result['assets'], [])
        self.assertEqual(result['sources'][0]['sha256'], w.sha(self.source))
        self.assertIn('No explicit PDF regions', result['warnings'][0]['reason'])

    def test_scanned_page_uses_manual_region_without_inventing_a_label(self):
        w.write_json(self.spec, {'regions': [{'page': 2, 'crop': [.15, .1, .7, .8]}]})
        result = media_assets.extract([self.source], self.manifest, self.spec)
        asset = result['assets'][0]
        self.assertEqual(asset['contexts'][0]['page'], 2)
        self.assertNotIn('figure', asset['contexts'][0])
        with Image.open(asset['path']) as image:
            self.assertEqual(image.getpixel((image.width // 2, image.height // 2)), (224, 192, 140))

    def test_malformed_pdf_fails_inspection_before_creating_output(self):
        self.source.write_bytes(b'this is not a PDF')
        with self.assertRaisesRegex(ValueError, 'Unable to open PDF'):
            pdf_assets.inspect(self.source, self.preview_dir)
        self.assertFalse(self.preview_dir.exists())

    def test_invalid_regions_are_rejected_before_writing_a_manifest(self):
        for values, message in [({'page': True}, '1-based'),
                                ({'page': 4}, 'outside'),
                                ({'crop': [.75, 0, .5, .5]}, 'inside the displayed page'),
                                ({'crop': [0, 0, float('nan'), 1]}, 'inside the displayed page'),
                                ({'crop': [0, 0, 1, 0]}, 'inside the displayed page'),
                                ({'panels': ['a', 'a ']}, 'distinct nonempty labels'),
                                ({'figure': ''}, 'figure must be nonempty text'),
                                ({'source': 'other.pdf'}, 'identify exactly one'),
                                ({'source_sha256': '0' * 64}, 'does not match')]:
            with self.subTest(values=values):
                w.write_json(self.spec, {'regions': [self.region(**values)]})
                with self.assertRaisesRegex(ValueError, message):
                    media_assets.extract([self.source], self.manifest, self.spec)
                self.assertFalse(self.manifest.exists())

    def test_multiple_pdfs_require_an_unambiguous_source_selector(self):
        second = self.root / 'nested' / self.source.name
        second.parent.mkdir()
        second.write_bytes(self.source.read_bytes())
        for values in ({}, {'source': self.source.name}):
            with self.subTest(values=values):
                w.write_json(self.spec, {'regions': [self.region(**values)]})
                with self.assertRaisesRegex(ValueError, 'identify exactly one'):
                    media_assets.extract([self.source, second], self.manifest, self.spec)
        w.write_json(self.spec, {'regions': [self.region(source='nested/material.pdf')]})
        result = media_assets.extract([self.source, second], self.manifest, self.spec)
        self.assertEqual(result['assets'][0]['contexts'][0]['source'], str(second))
        self.assertEqual(result['warnings'][0]['context']['source'], str(self.source))


if __name__ == '__main__':
    unittest.main()
