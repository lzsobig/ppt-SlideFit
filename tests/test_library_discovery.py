"""Integration coverage for reviewed local library discovery and native filling."""
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from test_workbench import make_template

import asset_finder
import import_objects
import library_discovery
import media_assets
import page_selection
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

    def register(self, source, ids, *, page_use='方法说明', component_tags=()):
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
            {'slide': 1, 'pattern': 'hero-explanation', 'page_role': 'content', 'purpose': page_use, 'uses': [page_use],
             'primary_shapes': [ids['title']], 'review_note': 'fixture visual review'}]})
        annotations = preview / 'components.json'
        w.write_json(annotations, {'source_sha256': source_hash, 'components': [
            {'component_id': f"s03_sh{ids['borrow']}", 'name': '方法标签', 'content_shapes': ['method'],
             'tags': list(component_tags),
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

    def test_asset_finder_can_bind_registered_shape_and_separates_inventory(self):
        found = asset_finder.find_assets(library=self.library, query='方法标签', content_shape='method')
        self.assertEqual(len(found['components']), 1)
        match = found['components'][0]
        self.assertEqual(match['content_shape'], 'method')
        self.assertEqual(match['content_shapes'], ['method'])
        hint = match['import_hint']
        verified = import_objects.registered_source(hint, Path(hint['from_pptx']))
        self.assertEqual(verified['registry_sha256'], self.registration['registry_sha256'])
        self.assertFalse(asset_finder.find_assets(library=self.library, content_shape='comparison')['components'])
        all_hits = asset_finder.find_assets(library=self.library)
        self.assertEqual(len(all_hits['components']), 1)
        self.assertTrue(all_hits['inventory'])
        self.assertTrue(all('import_hint' not in item for item in all_hits['inventory']))
        self.assertGreater(all_hits['library_stats']['components_scanned'], 1)
        self.assertEqual(all_hits['library_stats']['reviewed_usable'], 1)

    def test_diagram_query_does_not_match_unrelated_pages_by_deck_title_alone(self):
        w.write_json(self.library / 'template-labels.json', {
            w.sha(self.target): {'name': '雷达图与其他页面', 'donor_only': True},
        })
        result = asset_finder.find_assets(library=self.library, query='雷达图')
        self.assertFalse(result['pages'])
        self.assertFalse(result['components'])
        donor, ids = make_template(self.root, 'radar')
        self.register(donor, ids, page_use='雷达图')
        result = asset_finder.find_assets(library=self.library, query='雷达图')
        self.assertEqual([row['source_slide'] for row in result['pages']], [1])
        self.assertEqual(result['pages'][0]['template_id'], w.sha(donor))

    def test_retired_pages_stay_out_of_automatic_search(self):
        entries, warnings = library_discovery.local_entries(self.library)
        self.assertFalse(warnings)
        target = w.sha(self.target)
        entries[target]['archived'] = True
        self.assertEqual(library_discovery.page_matches(self.request['page'], entries), [])
        self.assertTrue(library_discovery.page_matches(self.request['page'], entries, target))

    def test_pool_uses_same_page_roles_for_options_and_candidates(self):
        donor, _ = make_template(self.root, 'uncatalogued', '7f0000')
        analysis = self.root / 'analysis.json'
        inventory = w.analyze(self.target)
        inventory['slides'][1]['page_type'] = 'toc_candidate'
        w.write_json(analysis, inventory)
        brief = self.root / 'brief.json'
        messages = [{'id': str(i), 'kind': kind, 'source': 'fixture'}
                    for i, kind in enumerate(('cover', 'section', 'points'))]
        w.write_json(brief, {'messages': messages})
        result = page_selection.pool(analysis, brief, library=self.root / 'empty', templates=[donor])
        for message, row in zip(messages, result['matches']):
            self.assertTrue(row['excluded_role_pages'])
            for candidate in row['candidates'] + row['library_pages']:
                self.assertIsNone(page_selection.page_role_issue(message, candidate))
        self.assertIn('page_role_mismatch:toc_candidate',
                      [issue for row in result['matches'][-1]['excluded_role_pages'] for issue in row['issues']])
        self.assertFalse(any(row['source_slide'] in (1, 3) for row in result['matches'][-1]['library_pages']))
        winner = next(base for base in result['base_options'] if base['template_id'] == w.sha(self.target))
        self.assertIsNone(winner['pages'][-1]['proposed'])

    def test_stronger_reviewed_purpose_can_outrank_three_generic_candidates(self):
        donors = [make_template(self.root, f'donor-{i}', color)
                  for i, color in enumerate(('163A56', '163A57', '163A58'))]
        generic_a, generic_b, stronger = sorted(donors, key=lambda p: w.sha(p[0]))
        for donor, ids in (generic_a, generic_b):
            self.register(donor, ids)
        donor, ids = stronger
        foreign = self.register(donor, ids, page_use='加载顺序', component_tags=['先后步骤'])
        target, donor_id = w.sha(self.target), foreign['template_id']
        page = {'kind': 'image-text', 'images': 1, 'page_use': '加载顺序', 'id': 'method',
                'source': '加载方案'}
        req = dict(self.request, page=page, purpose='让实验先后关系一眼可见',
                   purpose_tags=['先后步骤'], preferred_size_pt=[360, 44])
        found = library_discovery.discover(req, self.library)
        self.assertEqual(found['pages'][0]['template_id'], donor_id)
        self.assertEqual(found['components'][0]['template_id'], donor_id)
        self.assertEqual(found['components'][0]['selection_fit']['matched_purpose_terms'], ['先后步骤'])
        self.assertEqual(found['components'][1]['template_id'], target)
        self.assertFalse(found['automatic_selection'])
        with self.assertRaisesRegex(ValueError, 'preferred_size_pt must fit'):
            library_discovery.discover(dict(req, preferred_size_pt=[480, 100]), self.library)
        analysis, brief = self.registration['analysis'], self.root / 'rank-brief.json'
        w.write_json(brief, {'messages': [page]})
        pool = page_selection.pool(analysis, brief, library=self.library,
                                   component_requests=[dict(req, message_id='method')])
        self.assertEqual(pool['matches'][0]['candidates'][0]['template_id'], donor_id)
        self.assertEqual(pool['matches'][0]['primary_pages'][0]['source_sha256'], target)
        self.assertEqual(pool['base_options'][0]['template_id'], donor_id)

    def test_summary_with_actions_does_not_inherit_a_bare_thank_you_page(self):
        pages = [
            {'source_slide': 1, 'page_type': 'ending_candidate', 'source_summary': '团队名称\n谢谢！', 'score': 100},
            {'source_slide': 2, 'page_type': 'content_candidate', 'source_summary': '行动建议', 'score': 100},
        ]
        for page in pages:
            page.update(source_sha256='fixture', estimated_fit=True)
        closing = {'id': 'close', 'kind': 'points', 'role': 'closing'}
        self.assertEqual(page_selection.sequence([closing], [pages])[0]['source_slide'], 1)
        summary = dict(closing, points=['结论', '使用边界'])
        self.assertEqual(page_selection.sequence([summary], [pages])[0]['source_slide'], 2)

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

    def test_closing_page_use_matches_ending_without_explicit_role(self):
        preview = self.root / f'{self.target.stem}-ending-previews'
        preview.mkdir()
        for i in range(1, 4):
            Image.new('RGB', (320, 180), 'white').save(preview / f'slide-{i:03d}.png')
        data = w.entries(self.target)
        size = w.xml(data['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
        report = preview / 'render-report.json'
        source_hash = w.sha(self.target)
        w.write_json(report, {'source_sha256': source_hash, 'slides': 3, 'rendered_slides': [1, 2, 3],
                              'canvas_emu': {'width': int(size.get('cx')), 'height': int(size.get('cy'))},
                              'slide_images': {p.name: w.sha(p) for p in preview.glob('*.png')}})
        pages = preview / 'pages.json'
        w.write_json(pages, {'source_sha256': source_hash, 'render_report_sha256': w.sha(report), 'pages': [
            {'slide': 3, 'pattern': 'title-led', 'page_role': 'ending', 'purpose': '结尾致谢',
             'uses': ['结尾'], 'primary_shapes': [self.ids['title']], 'review_note': 'ending fixture'}]})
        registry.ingest(self.target, self.library, previews=preview, page_labels=pages)
        req = {'purpose': '结尾致谢', 'material_source': '结语',
               'page': {'kind': 'points', 'page_use': '结尾', 'composition_pattern': 'title-led', 'title': '感谢各位老师'}}
        found = library_discovery.discover(req, self.library)
        self.assertEqual([p['source_slide'] for p in found['pages']], [3])

    def test_research_profile_outranks_career_templates_in_discover_and_pool(self):
        career_a, c_ids = make_template(self.root, 'career-a', '163A56')
        research_b, r_ids = make_template(self.root, 'research-b', '163A57')
        ca = self.register(career_a, c_ids, page_use='方法说明')
        rb = self.register(research_b, r_ids, page_use='方法说明')
        w.write_json(self.library / 'template-labels.json', {
            ca['template_id']: {'name': '浅蓝职规', 'family': '浅蓝成长记录', 'design_source': ca['template_id'], 'purpose': '职规赛'},
            rb['template_id']: {'name': '高级灰文献汇报', 'family': '高级灰学术汇报', 'design_source': rb['template_id'], 'purpose': '科研组会文献汇报'},
        })
        page = {'id': 'm1', 'kind': 'image-text', 'images': 1, 'page_use': '方法说明', 'source': '实验记录'}
        req = {'profile': 'research', 'purpose': '科研汇报', 'material_source': '实验记录', 'pages': [page]}
        found = library_discovery.discover(req, self.library)
        self.assertEqual(found['template_families'][0]['family'], '高级灰学术汇报')
        brief = self.root / 'research-brief.json'
        w.write_json(brief, {'profile': 'research', 'messages': [page]})
        pooled = page_selection.pool(self.registration['analysis'], brief, library=self.library)
        names = [b['template_name'] for b in pooled['base_options']]
        self.assertLess(names.index('高级灰文献汇报'), names.index('浅蓝职规'))
