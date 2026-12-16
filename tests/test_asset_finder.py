"""Tests for cross-template asset finder, contact sheet, safe scaling, and auto theme adapt."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / 'scripts'
sys.path.insert(0, str(SCRIPTS))

import asset_finder
import delivery
import import_objects
import layout
import workbench as w


def _make_deck(path: Path, *, accent_rgb=(0xC0, 0x39, 0x2B), shape_w_in=4.0, shape_h_in=2.0):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.0), Inches(1.0), Inches(shape_w_in), Inches(shape_h_in))
    shp.fill.solid()
    shp.fill.fore_color.rgb = RGBColor(*accent_rgb)
    p = shp.text_frame.paragraphs[0]
    p.text = '供体节点文本'
    p.runs[0].font.size = Pt(18)
    p.runs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    prs.save(path)
    return str(shp.shape_id)


class AssetFinderTests(unittest.TestCase):
    def test_extract_target_theme_and_color_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpl = Path(tmp) / 'target.pptx'
            _make_deck(tpl, accent_rgb=(0x1F, 0x4E, 0x79))
            theme = asset_finder.extract_target_theme(tpl)
            self.assertTrue(theme['accent_colors'])
            self.assertTrue(theme['latin_font'])
            self.assertTrue(theme['ea_font'])

            cmap = asset_finder.compute_accent_color_map(
                ['E74C3C', 'FFFFFF', '333333', 'F2F2F2', '27AE60'],
                ['1F4E79', 'D97706'],
            )
            self.assertEqual(cmap.get('E74C3C'), '1F4E79')
            self.assertEqual(cmap.get('27AE60'), 'D97706')
            self.assertNotIn('FFFFFF', cmap)
            self.assertNotIn('333333', cmap)

    def test_place_component_safe_scaling_bounds(self):
        rec = {'box_emu': {'width': 1_000_000, 'height': 500_000}}
        region = (0, 0, 800_000, 500_000)
        with self.assertRaises(ValueError):
            layout.place_component(rec, region, [], allow_scale=False)
        placed = layout.place_component(rec, region, [], allow_scale=True)
        self.assertEqual(placed['scale'], 0.8)
        self.assertEqual(placed['cx'], 800_000)
        too_small_region = (0, 0, 600_000, 500_000)
        with self.assertRaises(ValueError):
            layout.place_component(rec, too_small_region, [], allow_scale=True)

    def test_render_contact_sheet_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / 'p1.png'
            p2 = root / 'p2.png'
            Image.new('RGB', (400, 225), (30, 80, 140)).save(p1)
            Image.new('RGB', (400, 225), (180, 60, 40)).save(p2)
            out = root / 'sheet.png'
            res = asset_finder.render_contact_sheet([
                {'kind': 'component', 'template_name': '流程图24页', 'source_slide': 3, 'shape_id': '12', 'native_size_pt': [300, 150], 'preview': str(p1)},
                {'kind': 'page', 'template_name': '科研母版', 'source_slide': 5, 'preview': str(p2)},
            ], out)
            self.assertTrue(out.is_file())
            self.assertEqual(res['tiles'], 2)
            with self.assertRaises(ValueError):
                asset_finder.render_contact_sheet([{'kind': 'page', 'preview': str(p1)}], out)

    def test_import_objects_with_scale_and_auto_theme_adapt_passes_delivery_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'target.pptx'
            donor = root / 'donor.pptx'
            _make_deck(target, accent_rgb=(0x1F, 0x4E, 0x79), shape_w_in=2.0, shape_h_in=1.0)
            donor_id = _make_deck(donor, accent_rgb=(0xE7, 0x4C, 0x3C), shape_w_in=4.0, shape_h_in=2.0)

            plan_path = root / 'import-plan.json'
            w.write_json(plan_path, {
                'source_sha256': w.sha(target),
                'imports': [{
                    'from_pptx': donor.name,
                    'source_sha256': w.sha(donor),
                    'source_slide': 1,
                    'shape_id': donor_id,
                    'destination_slide': 1,
                    'position_emu': {'x': 4_500_000, 'y': 1_500_000},
                    'protect_shape_ids': [],
                    'purpose': 'Borrow scaled and theme-adapted component',
                    'style_policy': 'explicit_native',
                    'auto_theme_adapt': True,
                    'scale': 0.85,
                }],
            })
            out = root / 'imported.pptx'
            res = import_objects.import_objects(target, plan_path, out)
            self.assertTrue(out.is_file())
            self.assertTrue(res['imports'][0]['imported_name'])

            hashes = {'source_sha256': w.sha(out), 'template_sha256': w.sha(target), 'plan_sha256': w.sha(plan_path)}
            readback, fidelity, _ = delivery.read_import(out, w.read_json(plan_path), plan_path, hashes, ())
            self.assertTrue(fidelity)
            self.assertTrue(readback['passed'], readback['errors'])

    def test_offer_import_only_when_source_and_target_match(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'donor.pptx'
            ident = _make_deck(source)
            theme = asset_finder.extract_target_theme(source)
            donor_hash = w.sha(source)
            target = w.entries(source)

            def check_candidate(**settings):
                hint = dict(from_pptx=str(source), source_slide=1, shape_id=ident,
                            style_policy='explicit_native', materialize_styles=True, auto_theme_adapt=True,
                            latin_font=theme['latin_font'], ea_font=theme['ea_font'])
                match = dict(template_id=donor_hash, import_hint=hint, **settings)
                asset_finder._preflight_imports([match], target, theme)
                return match

            valid = check_candidate()
            self.assertEqual(valid['import_status'], 'style_checked')
            self.assertNotIn('fill_colors', valid['import_hint'])
            limited = check_candidate(fits_with_safe_scale=False)
            self.assertIsNone(limited['import_hint'])
            self.assertEqual(limited['import_status'], 'region_too_small')
            presentation = w.xml(target['ppt/presentation.xml'])
            presentation.find('p:sldSz', w.NS).set('cx', '6858000')
            target['ppt/presentation.xml'] = w.dump_xml(presentation)
            mismatch = check_candidate()
            self.assertIsNone(mismatch['import_hint'])
            self.assertIn('canvas', mismatch['import_note'])
            source.write_bytes(b'corrupt')
            self.assertEqual(check_candidate()['import_status'], 'source_changed')

    def test_find_assets_cli_and_mock_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / 'lib'
            tid = 'a' * 64
            rdir = lib / 'templates' / tid / 'revisions' / 'rev1'
            (rdir / 'previews').mkdir(parents=True)
            (rdir / 'catalog-previews').mkdir(parents=True)
            Image.new('RGB', (480, 270), (20, 90, 160)).save(rdir / 'previews' / 'slide-001.png')
            Image.new('RGB', (480, 270), (20, 90, 160)).save(rdir / 'previews' / 'slide-002.png')
            Image.new('RGB', (320, 180), (40, 110, 180)).save(rdir / 'catalog-previews' / 'c1.png')
            w.write_json(lib / 'template-labels.json', {
                tid: {'name': '测试流程图库', 'donor_only': True, 'profiles': ['research'], 'purpose': '技术路线与流程', 'clean_branding': True}
            })
            w.write_json(lib / 'templates' / tid / 'active.json', {'revision': 'rev1'})
            w.write_json(rdir / 'manifest.json', {'source': str(Path(tmp) / 'donor.pptx')})
            w.write_json(rdir / 'page-catalog.json', {'pages': [{
                'slide': 1, 'reviewed': True,
                'semantics': {'pattern': 'process', 'purpose': '四步技术路线图', 'uses': ['roadmap', 'process'], 'layout_group': 'process'},
            }, {'slide': 2, 'reviewed': False, 'excluded_reason': '使用教程'}]})
            w.write_json(rdir / 'registry.json', {'components': [{
                'component_id': 'c1', 'name': '三步流程图', 'content_shape': 'process', 'item_count': 3,
                'reviewed': True, 'usable': True,
                'source_slide': 1, 'shape_id': '9', 'box_emu': {'width': 5_000_000, 'height': 2_500_000},
                'slots': [{'slot_id': 's1', 'role': 'body', 'static': False}], 'tags': ['技术路线', '流程'],
                'preview': 'catalog-previews/c1.png',
            }]})
            registered = w.read_json(rdir / 'registry.json')
            registered['components'].append(dict(registered['components'][0], component_id='c2', source_slide=2))
            w.write_json(rdir / 'registry.json', registered)

            out_json = Path(tmp) / 'assets.json'
            sheet_png = Path(tmp) / 'sheet.png'
            proc = subprocess.run([
                sys.executable, str(SCRIPTS / 'workbench.py'), 'find-assets',
                '--library', str(lib), '--query', '技术路线', '--profile', 'research',
                '--items', '4', '--tolerance', '1', '--contact-sheet', str(sheet_png), '-o', str(out_json),
            ], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(out_json.read_text(encoding='utf-8'))
            self.assertEqual(len(report['components']), 1)
            self.assertEqual(report['components'][0]['component_id'], 'c1')
            self.assertEqual(report['library_stats']['excluded_pages'], 1)
            self.assertEqual(report['library_stats']['reviewed_usable'], 1)
            self.assertEqual(len(report['pages']), 1)
            self.assertTrue(sheet_png.is_file())


if __name__ == '__main__':
    unittest.main()
