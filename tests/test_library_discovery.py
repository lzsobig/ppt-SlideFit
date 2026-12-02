"""Integration coverage for reviewed local library discovery and native filling."""
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from test_workbench import make_template

import import_objects
import library_discovery
import media_assets
import page_design
import registry
import storyboard
import workbench as w


class LibraryDiscoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.library = self.root / 'library'
        self.target, self.ids = make_template(self.root)
        self.registration = self.register(self.target, self.ids)
        self.request = {'target_template_id': w.sha(self.target), 'destination_slide': 1,
                        'purpose': '方法说明', 'material_source': '试验记录',
                        'page': {'kind': 'image-text', 'page_use': '方法说明', 'images': 1},
                        'content_shape': 'method', 'item_count': 1, 'slot_roles': ['body'],
                        'region_pt': [480, 400, 370, 70],
                        'protect_shape_ids': [self.ids['title'], self.ids['picture']]}

    def register(self, source, ids):
        preview = self.root / f'{source.stem}-previews'
        preview.mkdir()
        for i in range(1, 4):
            Image.new('RGB', (320, 180), 'white').save(preview / f'slide-{i:03d}.png')
        data = w.entries(source)
        size = w.xml(data['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
        report = preview / 'render-report.json'
        source_hash = w.sha(source)
        w.write_json(report, {'source_sha256': source_hash, 'slides': 3, 'rendered_slides': [1, 2, 3],
                             'canvas_emu': {'width': int(size.get('cx')), 'height': int(size.get('cy'))},
                             'slide_images': {p.name: w.sha(p) for p in preview.glob('*.png')}})
        pages = preview / 'pages.json'
        w.write_json(pages, {'source_sha256': source_hash, 'render_report_sha256': w.sha(report), 'pages': [
            {'slide': 1, 'pattern': 'hero-explanation', 'purpose': '方法说明', 'uses': ['方法说明'],
             'primary_shapes': [ids['title']], 'review_note': 'fixture visual review'}]})
        annotations = preview / 'components.json'
        w.write_json(annotations, {'source_sha256': source_hash, 'components': [
            {'component_id': f"s03_sh{ids['borrow']}", 'name': '方法标签', 'content_shapes': ['method'],
             'item_count': 1, 'review_note': 'fixture note', 'slots': {f"text_{ids['borrow']}": {'role': 'body'}}}]})
        return registry.ingest(source, self.library, annotations, preview, page_labels=pages)

    def test_discover_prioritizes_reviewed_page_and_filters_placement(self):
        result = library_discovery.discover(self.request, self.library)
        self.assertEqual([p['source_slide'] for p in result['pages']], [1])
        self.assertEqual(result['components'][0]['scope'], 'same_template')
        self.assertFalse(result['automatic_selection'])
        for patch, reason in [({'slot_roles': ['citation']}, 'missing_editable_slot_roles'),
                              ({'region_pt': [480, 400, 150, 70]}, 'larger_than_region_at_native_size'),
                              ({'region_pt': [460, 160, 370, 70]}, 'overlaps_protected_objects')]:
            limited = library_discovery.discover(dict(self.request, **patch), self.library)
            self.assertFalse(limited['components'])
            self.assertEqual(limited['excluded'][0]['reason'], reason)

    def test_discover_deduplicates_donor_pages_and_reports_incompatible_theme(self):
        donor, ids = make_template(self.root, 'incompatible', '7f0000')
        parts = w.entries(donor)
        part = next(k for k in parts if k.startswith('ppt/theme/theme'))
        theme = w.xml(parts[part])
        theme.set('name', 'Incompatible donor theme')
        parts[part] = w.dump_xml(theme)
        w.save_package(donor, parts)
        foreign = self.register(donor, ids)
        w.write_json(self.library / 'template-labels.json', {
            foreign['template_id']: {'name': '另一个供体', 'design_source': w.sha(self.target)}})
        result = library_discovery.discover(self.request, self.library)
        self.assertEqual(len(result['pages']), 1)
        self.assertEqual(result['excluded'][0]['template_id'], foreign['template_id'])
        self.assertIn('inheritance differs', result['excluded'][0]['reason'])

    @unittest.skipUnless(shutil.which('node') and
                        (import_objects.BACKEND / 'node_modules/pptx-automizer/package.json').is_file(),
                        'Optional PowerPoint object staging backend is absent')
    def test_compatible_cross_template_import_uses_native_placement_and_slots(self):
        donor, ids = make_template(self.root, 'compatible', '7f0000')
        self.register(donor, ids)
        candidates = library_discovery.discover(self.request, self.library)['components']
        selected = next(c for c in candidates if c['scope'] == 'compatible_import')
        item = dict(selected['plan_hint'], props={f"text_{ids['borrow']}": '跨模板新文字'})
        path = self.root / 'imports.json'
        w.write_json(path, {'source_sha256': w.sha(self.target), 'imports': [item]})
        output = self.root / 'imported.pptx'
        audit = import_objects.import_objects(self.target, path, output)
        self.assertTrue(audit['validation']['passed'])
        self.assertEqual(audit['imports'][0]['placed_box']['x'], 480 * 12700)
        page_part = w.refs(output)[0].part_name
        node = w.xml(w.entries(output)[page_part])
        self.assertIn('跨模板新文字', node.xpath('.//a:t/text()', namespaces=w.NS))
        item['registered_component']['registry_sha256'] = '0' * 64
        w.write_json(path, {'source_sha256': w.sha(self.target), 'imports': [item]})
        with self.assertRaisesRegex(ValueError, 'registration changed'):
            import_objects.import_objects(self.target, path, self.root / 'stale.pptx')

    def test_storyboard_compiles_registered_binding_and_blocks_overlap(self):
        asset = self.root / 'project-assets.json'
        media_assets.extract([self.root / 'template-original.png'], asset)
        brief = self.root / 'brief.json'
        w.write_json(brief, {'messages': [{'id': 'p1', 'kind': 'points', 'title': '项目说明', 'source': '记录'}]})
        board_path = self.root / 'storyboard.json'
        board = storyboard.draft(self.registration['analysis'], brief, asset, board_path, library=self.library)
        self.assertIn('page_catalog', board)
        row = board['pages'][0]
        row.update(source_slide=1, selection_reason='保留原图文比例', reviewed=True, takeaway='看实验条件',
                   title_shape_id=self.ids['title'], composition='图文',
                   text_bindings=[{'shape_id': self.ids['title'], 'node_texts': ['项目', '说明']}],
                   retained_images={self.ids['picture']: '保留示意图'},
                   visual={'mode': 'text-only', 'reason': '仅替换文字', 'images': []})
        binding = {**{k: self.request[k] for k in ('purpose', 'material_source', 'region_pt', 'protect_shape_ids')},
                   'component_id': f"s03_sh{self.ids['borrow']}", 'registry_revision': self.registration['revision'],
                   'registry_sha256': self.registration['registry_sha256'],
                   'props': {f"text_{self.ids['borrow']}": '添加说明'}}
        row['component_bindings'] = [binding]
        w.write_json(board_path, board)
        plan, output = self.root / 'native-plan.json', self.root / 'filled.pptx'
        storyboard.compile_plan(board_path, plan)
        w.apply(self.target, plan, output)
        part = w.refs(output)[0].part_name
        self.assertIn('添加说明', w.xml(w.entries(output)[part]).xpath('.//a:t/text()', namespaces=w.NS))
        row['component_bindings'].append(binding)
        w.write_json(board_path, board)
        self.assertIn('overlaps_protected_objects', storyboard.check(board_path)['errors'][0])

    def test_revision_actions_address_measured_objects(self):
        actions = page_design.revision_actions([{'kind': 'low_content_density', 'slide': 6}], {
            'overlap_candidates': [{'kind': 'text_media', 'slide': 2, 'shape_ids': ['8', '9']}],
            'powerpoint_flags': []})
        self.assertIn('试合', actions[0]['action'])
        self.assertEqual(actions[1]['shape_ids'], ['8', '9'])
