"""Verify semantic shortlist ranking and the storyboard's compiled edit options."""
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from test_workbench import make_template
import media_assets
import page_design
import recommend
import storyboard
import workbench as w


class SemanticRecommendationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        original, self.ids = make_template(self.root)
        self.source = self.root / 'template-candidates.pptx'
        clone = {'source_sha256': w.sha(original),
                 'slides': [{'source_slide': n} for n in [1, 1, 1, 1, 3]]}
        w.apply_plan(original, clone, self.source, transition='keep')
        self.analysis = self.root / 'analysis.json'
        w.write_json(self.analysis, w.analyze(self.source))
        self.brief = self.root / 'brief.json'
        self.message = {'id': 'method', 'kind': 'image-text', 'title': '试件与检测方法',
                        'images': 1, 'source': 'experiment notes'}
        self.write_brief()
        self.previews = self.root / 'previews'
        self.previews.mkdir()
        size = w.xml(w.entries(self.source)['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
        report = {'source_sha256': w.sha(self.source), 'slides': 5,
                  'canvas_emu': {'width': int(size.get('cx')), 'height': int(size.get('cy'))},
                  'slide_images': {}}
        for n in range(1, 6):
            preview = self.previews / f'slide-{n:03d}.png'
            Image.new('RGB', (160, 90), 'white').save(preview)
            report['slide_images'][preview.name] = w.sha(preview)
        report_path = self.previews / 'render-report.json'
        w.write_json(report_path, report)
        labels = self.root / 'labels.json'
        w.write_json(labels, {
            'source_sha256': w.sha(self.source), 'render_report_sha256': w.sha(report_path),
            'pages': [
                {'slide': 4, 'pattern': 'hero-explanation', 'purpose': '试件照片与实验方法',
                 'primary_shapes': [self.ids['picture']], 'review_note': '右图左文'},
                {'slide': 5, 'pattern': 'title-led', 'purpose': '章节标题',
                 'primary_shapes': [self.ids['borrow']], 'review_note': '标题没有图片框'},
            ],
        })
        self.catalog = self.root / 'page-catalog.json'
        page_design.catalog(self.analysis, self.previews, labels, self.catalog)

    def write_brief(self):
        w.write_json(self.brief, {'messages': [self.message]})

    def candidates(self, catalog=None):
        match = recommend.recommend(self.analysis, self.brief, page_catalog=catalog)['matches'][0]
        return match['primary_candidates']

    def selected_storyboard(self, usage='evidence'):
        assets = self.root / 'assets.json'
        media_assets.extract([self.root / 'template-original.png'], assets)
        catalog = w.read_json(assets)
        asset = catalog['assets'][0]
        asset.update(reviewed=True, description='试件照片', usage=usage)
        w.write_json(assets, catalog)
        path = self.root / 'board.json'
        board = storyboard.draft(self.analysis, self.brief, assets, path)
        board['pages'][0].update(
            source_slide=4, reviewed=True, selection_reason='原页右图左文',
            takeaway='说明试件形态', composition='图文说明', title_shape_id=self.ids['title'],
            text_bindings=[{'shape_id': self.ids['title'], 'node_texts': ['试件与', '检测方法']}],
            visual={'mode': 'comparison', 'reason': '与实验条件一起说明', 'images': [
                {'shape_id': self.ids['picture'], 'asset_id': asset['id'],
                 'purpose': '显示试件', 'reviewed': True},
            ]},
        )
        w.write_json(path, board)
        return path, board

    def test_number_prefix_does_not_consume_title_capacity(self):
        slide = w.analyze(self.source)['slides'][0]
        slide['slots'][:0] = [
            {'slot_id': 's01_sh900', 'role': 'title_candidate', 'text': '3.1',
             'geometry': {'width': 65, 'height': 60}, 'text_metrics': {'font_size_px': 44}},
            {'slot_id': 's01_sh901', 'role': 'title_candidate', 'text': '',
             'geometry': {'width': 2, 'height': 60}},
        ]
        candidate = recommend.score_slide(self.message, slide)
        self.assertTrue(candidate['estimated_fit'], candidate['issues'])
        self.assertTrue(candidate['title_slot'].endswith('_sh' + self.ids['title']))

    def test_primary_image_ratio_and_composite_text_capacity(self):
        slide = w.read_json(self.analysis)['slides'][0]
        from copy import deepcopy
        msg = dict(self.message, main_image_aspect_ratio=2.0, points=['下降 5%', '提高 8%'])
        wide = deepcopy(slide)
        narrow = deepcopy(slide)
        for target, width in ((wide, 200), (narrow, 30)):
            for obj in target['objects']:
                if obj.get('image'):
                    obj['geometry_xml'] = f'<a:xfrm xmlns:a="{w.A}"><a:ext cx="{width}" cy="100"/></a:xfrm>'
        a, b = (recommend.score_slide(msg, row) for row in (wide, narrow))
        self.assertGreater(a['score'], b['score'])
        self.assertTrue(a['visual_fit']['composite_requested'])
        self.assertGreater(a['visual_fit']['interpretation_slots'], 0)
        with self.assertRaises(ValueError):
            recommend.score_slide(dict(msg, main_image_aspect_ratio=0), slide)

    def test_semantics_are_used_before_shortlisting_and_only_when_fit(self):
        self.assertEqual([c['source_slide'] for c in self.candidates()], [1, 2, 3])
        candidates = self.candidates(self.catalog)
        self.assertEqual([c['source_slide'] for c in candidates], [4, 1, 2])
        self.assertEqual(candidates[0]['template_semantics']['pattern'], 'hero-explanation')
        self.assertIsNone(candidates[1]['template_semantics'])
        self.message['composition_pattern'] = 'title-led'
        self.write_brief()
        self.assertEqual([c['source_slide'] for c in self.candidates(self.catalog)], [1, 2, 3])

    def test_recommend_checks_catalog_preview_integrity(self):
        (self.previews / 'slide-004.png').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            recommend.recommend(self.analysis, self.brief, page_catalog=self.catalog)

    def test_catalog_must_belong_to_this_template(self):
        alternate, _ = make_template(self.root, name='alternate')
        w.write_json(self.analysis, w.analyze(alternate))
        with self.assertRaisesRegex(ValueError, 'different template'):
            self.candidates(self.catalog)

    def test_storyboard_draft_shortlists_semantically_matching_page(self):
        assets = self.root / 'assets.json'
        media_assets.extract([self.root / 'template-original.png'], assets)
        board = storyboard.draft(self.analysis, self.brief, assets, self.root / 'board.json',
                                 page_catalog=self.catalog)
        self.assertEqual(board['pages'][0]['candidates'][0]['source_slide'], 4)

    def test_comparison_evidence_defaults_to_contain_and_rejects_cover(self):
        path, board = self.selected_storyboard()
        output = self.root / 'fill.json'
        storyboard.compile_plan(path, output)
        self.assertEqual(w.read_json(output)['slides'][0]['image_edits'][0]['fit'], 'contain')
        board['pages'][0]['visual']['images'][0]['fit'] = 'cover'
        w.write_json(path, board)
        self.assertFalse(storyboard.check(path)['passed'])

    def test_illustration_defaults_to_cover_and_allows_contain(self):
        path, board = self.selected_storyboard('illustration')
        output = self.root / 'default.json'
        storyboard.compile_plan(path, output)
        self.assertEqual(w.read_json(output)['slides'][0]['image_edits'][0]['fit'], 'cover')
        board['pages'][0]['visual']['images'][0]['fit'] = 'contain'
        w.write_json(path, board)
        output = self.root / 'contain.json'
        storyboard.compile_plan(path, output)
        self.assertEqual(w.read_json(output)['slides'][0]['image_edits'][0]['fit'], 'contain')

    def test_explicit_empty_notes_reach_fill_plan(self):
        path, board = self.selected_storyboard()
        board['pages'][0]['notes'] = ''
        w.write_json(path, board)
        output = self.root / 'with-notes.json'
        storyboard.compile_plan(path, output)
        self.assertEqual(w.read_json(output)['slides'][0]['notes'], '')
        board['pages'][0]['notes'] = []
        w.write_json(path, board)
        self.assertFalse(storyboard.check(path)['passed'])

    def test_legacy_binding_can_still_verify_its_original_image_options(self):
        path, _ = self.selected_storyboard()
        output = self.root / 'fill.json'
        storyboard.compile_plan(path, output)
        compiled = w.read_json(output)
        binding = compiled.pop('storyboard_binding')
        compiled['slides'][0]['image_edits'][0].pop('fit')
        binding['plan_sha256'] = storyboard.digest(compiled)
        compiled['storyboard_binding'] = binding
        with self.assertRaisesRegex(ValueError, 'does not match'):
            storyboard.verify_binding(compiled)
        binding.pop('schema')
        storyboard.verify_binding(compiled)
