"""Material images and page planning must reach the native fill executor."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import workbench as w
from test_workbench import make_template
from PIL import Image
import media_assets as media
import storyboard as board


class StoryboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.template, self.ids = make_template(self.root)
        self.image = self.root / 'specimen.png'
        Image.new('RGB', (400, 250), '#be7130').save(self.image)
        self.catalog = self.root / 'images' / 'assets.json'
        media.extract([self.image], self.catalog)
        catalog = w.read_json(self.catalog)
        catalog['assets'][0].update(reviewed=True, description='真实试件照片', usage='evidence')
        w.write_json(self.catalog, catalog)
        self.brief = self.root / 'brief.json'
        w.write_json(self.brief, {'messages': [{'id': 'specimen', 'kind': 'image-text',
            'title': '试件与检测方法', 'source': 'user supplied experiment', 'images': 1}]})
        self.analysis = self.root / 'analysis.json'
        w.write_json(self.analysis, w.analyze(self.template))
        self.path = self.root / 'storyboard.json'
        board.draft(self.analysis, self.brief, self.catalog, self.path)

    def ready(self):
        plan = w.read_json(self.path)
        page = plan['pages'][0]
        page.update(source_slide=1, reviewed=True, selection_reason='原页左右图文结构适合试件说明',
                    takeaway='交代试件和实验条件', composition='左侧说明，右侧原图', title_shape_id=self.ids['title'])
        page['text_bindings'] = [{'shape_id': self.ids['title'], 'node_texts': ['试件与', '检测方法']}]
        page['visual'] = {'mode': 'evidence-image', 'reason': '展示真实试件形态', 'images': [{
            'asset_id': w.read_json(self.catalog)['assets'][0]['id'], 'shape_id': self.ids['picture'],
            'purpose': '真实试件', 'reviewed': True, 'crop_center': [.5, .5]}]}
        w.write_json(self.path, plan)
        return plan

    def test_draft_is_not_an_approved_plan(self):
        audit = board.check(self.path)
        self.assertFalse(audit['passed'])
        self.assertTrue(w.read_json(self.path)['pages'][0]['candidates'])

    def test_draft_carries_narrative_from_the_brief(self):
        draft = self.root / 'narrative-storyboard.json'
        brief = w.read_json(self.brief)
        narrative = {'question': '看什么', 'answer': '试件形态', 'evidence_basis': '试件照片', 'transition': '转到实验方案'}
        brief['messages'][0]['narrative'] = narrative
        w.write_json(self.brief, brief)
        result = board.draft(self.analysis, self.brief, self.catalog, draft)
        self.assertEqual(result['pages'][0]['narrative'], narrative)

    def test_native_fill_end_to_end(self):
        self.ready()
        self.assertTrue(board.check(self.path)['passed'])
        fill = self.root / 'fill.json'
        board.compile_plan(self.path, fill)
        out = self.root / 'out.pptx'
        w.apply(self.template, fill, out)
        self.assertTrue(w.validate(out)['passed'])
        data = w.entries(out)
        page = w.xml(data[w.refs(out)[0].part_name])
        self.assertIn('检测方法', ''.join(page.xpath('//a:t/text()', namespaces=w.NS)))
        for key, value in w.entries(self.template).items():
            if key.startswith(('ppt/slideMasters/', 'ppt/slideLayouts/', 'ppt/theme/')):
                self.assertEqual(value, data[key])

    def test_compiled_plan_carries_reviewed_dispositions(self):
        plan = self.ready()
        page = plan['pages'][0]
        page['visual'] = {'mode': 'text-only', 'reason': 'Use only the method explanation', 'images': []}
        page['remove_shapes'] = [self.ids['picture']]
        w.write_json(self.path, plan)
        fill = self.root / 'fill-clean.json'
        board.compile_plan(self.path, fill)
        compiled = w.read_json(fill)['slides'][0]
        self.assertEqual(compiled['remove_shapes'], [self.ids['picture']])
        self.assertEqual(compiled['retained_images'], {})
        self.assertEqual(compiled['retained_data_objects'], {})
        self.assertEqual(compiled['title_shape_id'], self.ids['title'])

    def test_stale_material_is_rejected(self):
        self.ready()
        self.image.write_bytes(b'changed')
        self.assertFalse(board.check(self.path)['passed'])

    def test_missing_page_and_duplicate_message_are_rejected(self):
        plan = self.ready()
        for pages in ([], [plan['pages'][0], plan['pages'][0]]):
            modified = copy.deepcopy(plan); modified['pages'] = pages
            w.write_json(self.path, modified)
            self.assertFalse(board.check(self.path)['passed'])

    def test_wrong_picture_slot_and_duplicate_occupancy(self):
        plan = self.ready()
        plan['pages'][0]['visual']['images'][0]['shape_id'] = self.ids['body']
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])
        plan = self.ready()
        plan['pages'][0]['visual']['images'] *= 2
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_changed_image_after_compiling_is_rejected(self):
        self.ready(); fill = self.root / 'fill.json'; board.compile_plan(self.path, fill)
        asset = Path(w.read_json(self.catalog)['assets'][0]['path'])
        asset.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            w.apply(self.template, fill, self.root / 'out.pptx')

    def test_no_image_is_a_deliberate_page_decision(self):
        plan = self.ready()
        plan['pages'][0]['visual'] = {'mode': 'text-only', 'reason': '本页用原生文字说明边界', 'images': []}
        plan['pages'][0]['retained_images'] = {self.ids['picture']: '保留已核实的模板背景图'}
        w.write_json(self.path, plan)
        self.assertTrue(board.check(self.path)['passed'])
        plan['pages'][0]['visual']['reason'] = ''
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_generated_image_cannot_be_evidence(self):
        self.ready()
        cat = w.read_json(self.catalog)
        cat['assets'][0]['source_kind'] = 'generated'
        w.write_json(self.catalog, cat)
        # Rebind the reviewed catalogue, so this specifically tests source policy.
        plan = w.read_json(self.path); plan['assets_sha256'] = w.sha(self.catalog)
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_unaccounted_original_picture_blocks_compilation(self):
        plan = self.ready()
        plan['pages'][0]['visual'] = {'mode': 'text-only', 'reason': '仅说明方法', 'images': []}
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_tampered_fill_plan_is_rejected(self):
        self.ready(); fill = self.root / 'fill.json'; board.compile_plan(self.path, fill)
        plan = w.read_json(fill)
        plan['slides'][0]['replacements'][0]['node_texts'][0] = '未经审阅的新文字'
        w.write_json(fill, plan)
        with self.assertRaises(ValueError):
            w.apply(self.template, fill, self.root / 'tampered.pptx')

    def test_actual_title_cannot_disagree_with_plan(self):
        plan = self.ready()
        plan['pages'][0]['text_bindings'][0]['node_texts'] = ['另一个', '题目']
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_general_duplicate_brief_ids_cannot_collapse_pages(self):
        plan = self.ready(); brief = w.read_json(self.brief)
        brief['messages'].append(copy.deepcopy(brief['messages'][0]))
        w.write_json(self.brief, brief); plan['brief_sha256'] = w.sha(self.brief)
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_nonobject_brief_is_a_structured_failure(self):
        plan = self.ready(); w.write_json(self.brief, [])
        plan['brief_sha256'] = w.sha(self.brief); w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_evidence_mode_cannot_use_an_unlinked_illustration(self):
        self.ready()
        cat = w.read_json(self.catalog); cat['assets'][0]['usage'] = 'illustration'
        w.write_json(self.catalog, cat)
        plan = w.read_json(self.path); plan['assets_sha256'] = w.sha(self.catalog)
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_research_picture_must_match_the_page_evidence(self):
        from test_profile import design_brief, object_blueprint
        plan = self.ready()
        brief = w.read_json(self.brief); brief['profile'] = 'research'
        brief['messages'][0].update(object_blueprint('result'))
        brief['messages'][0].update(role='result', so_what='展示试件条件', evidence_ids=['fig1'])
        w.write_json(self.brief, brief); plan['brief_sha256'] = w.sha(self.brief)
        asset = w.read_json(self.catalog)['assets'][0]
        evidence = self.root / 'evidence.json'
        w.write_json(evidence, {'items': [{'id': 'fig1', 'kind': 'figure', 'source': 'user experiment',
            'source_page': 1, 'figure': 'Fig.1', 'asset': asset['path'], 'asset_sha256': asset['sha256'],
            'crop': [0, 0, 1, 1], 'supports': ['试件条件'], 'redrawn': False}]})
        design = self.root / 'design.json'
        d = design_brief(page_roles=['result']); d['layout_families'] = ['result-evidence', 'method', 'closing']
        w.write_json(design, d)
        for name, path in [('evidence', evidence), ('design', design)]:
            plan[name] = str(path); plan[name + '_sha256'] = w.sha(path)
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])
        plan['pages'][0]['visual']['images'][0]['evidence_id'] = 'fig1'
        w.write_json(self.path, plan)
        self.assertTrue(board.check(self.path)['passed'])

    def test_bad_data_edit_is_rejected_instead_of_discarded(self):
        plan = self.ready(); plan['pages'][0]['chart_edits'] = [{'chart_id': 'nonexistent'}]
        w.write_json(self.path, plan)
        self.assertFalse(board.check(self.path)['passed'])

    def test_native_chart_edits_reach_existing_executor(self):
        package = w.entries(self.template); refs = w.refs(self.template)
        first, second = w.xml(package[refs[0].part_name]), w.xml(package[refs[1].part_name])
        title = copy.deepcopy(w.objects(first)[self.ids['title']])
        title.xpath('./p:nvSpPr/p:cNvPr', namespaces=w.NS)[0].set('id', '20')
        second.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree').append(title)
        package[refs[1].part_name] = w.dump_xml(second); w.save_package(self.template, package)
        w.write_json(self.analysis, w.analyze(self.template))
        self.path = self.root / 'chart-board.json'
        board.draft(self.analysis, self.brief, self.catalog, self.path)
        plan = self.ready(); page = plan['pages'][0]
        page.update(source_slide=2, title_shape_id='20', retained_data_objects={self.ids['table']: '原表保留作对照'})
        page['text_bindings'][0]['shape_id'] = '20'
        page['visual'] = {'mode': 'native-data', 'reason': '原生柱图展示信号值', 'images': []}
        page['chart_edits'] = [{'chart_id': 's02_ch' + self.ids['chart'], 'categories': ['A', 'B'],
                               'series': [{'name': 'Signal', 'values': [5, 7]}]}]
        conflicting = copy.deepcopy(plan)
        conflicting['pages'][0]['chart_edits'][0]['shape_id'] = self.ids['table']
        conflicting['pages'][0]['retained_data_objects'] = {self.ids['chart']: '该图表必须原样保留'}
        w.write_json(self.path, conflicting)
        self.assertFalse(board.check(self.path)['passed'])
        w.write_json(self.path, plan)
        fill = self.root / 'chart-fill.json'; board.compile_plan(self.path, fill)
        self.assertEqual(w.read_json(fill)['slides'][0]['chart_edits'], page['chart_edits'])
        out = self.root / 'chart-out.pptx'; w.apply(self.template, fill, out)
        self.assertTrue(w.validate(out)['passed'])

    def test_ppt_images_have_real_slide_and_shape_context(self):
        output = self.root / 'ppt-assets' / 'assets.json'
        media.extract([self.template], output)
        catalog = w.read_json(output)
        self.assertEqual(len(catalog['assets']), 1)
        context = catalog['assets'][0]['contexts'][0]
        self.assertEqual(context['slide'], 1)
        self.assertEqual(context['shape_id'], self.ids['picture'])
        self.assertFalse(catalog['assets'][0]['reviewed'])

    def test_image_atlas_maps_labels_without_modifying_original(self):
        before = w.sha(self.image)
        sheets = media.atlas(self.catalog, self.root / 'previews')
        self.assertEqual(sheets[0]['items'][0]['asset_id'], w.read_json(self.catalog)['assets'][0]['id'])
        self.assertTrue(Path(sheets[0]['path']).is_file())
        self.assertEqual(w.sha(self.image), before)

    def test_docx_images_use_paragraph_not_invented_page(self):
        path = self.root / 'input.docx'
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body><w:p><w:r><w:t>试件图</w:t><a:blip r:embed="rId1"/></w:r></w:p></w:body></w:document>')
            z.writestr('word/_rels/document.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/pic.png"/></Relationships>')
            z.writestr('word/media/pic.png', self.image.read_bytes())
        output = self.root / 'word-assets' / 'assets.json'
        media.extract([path], output)
        ctx = w.read_json(output)['assets'][0]['contexts'][0]
        self.assertEqual(ctx['paragraph'], 1)
        self.assertNotIn('page', ctx)


if __name__ == '__main__':
    unittest.main()
