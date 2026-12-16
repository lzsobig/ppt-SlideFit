"""Template semantics and visual acceptance are bound to actual renders."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import workbench as w
import page_design as d
from test_workbench import make_template


class PageDesignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source, self.ids = make_template(self.root)
        self.analysis = self.root / 'analysis.json'; w.write_json(self.analysis, w.analyze(self.source))
        self.render = self.root / 'render'; self.render.mkdir()
        size = w.xml(w.entries(self.source)['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
        report = {'source_sha256': w.sha(self.source), 'slides': 3,
                  'canvas_emu': {'width': int(size.get('cx')), 'height': int(size.get('cy'))}, 'slide_images': {}}
        for n in range(1, 4):
            path = self.render / f'slide-{n:03d}.png'; Image.new('RGB', (160, 90), 'white').save(path)
            report['slide_images'][path.name] = w.sha(path)
        w.write_json(self.render / 'render-report.json', report)
        self.labels = self.root / 'labels.json'
        w.write_json(self.labels, {'source_sha256': w.sha(self.source),
            'render_report_sha256': w.sha(self.render / 'render-report.json'), 'pages': [{
            'slide': 1, 'pattern': 'hero-explanation', 'purpose': '装置照片与检测方法',
            'primary_shapes': [self.ids['picture']], 'review_note': '看过原页，主图位于右侧'}]})

    def test_review_exclusions_skip_unfit_pages_without_hiding_unreviewed_pages(self):
        from recommend import recommend

        labels = w.read_json(self.labels)
        labels['excluded_pages'] = [{'slide': 2, 'reason': '使用教程'}]
        w.write_json(self.labels, labels)
        catalog = self.root / 'catalog.json'
        pages = d.catalog(self.analysis, self.render, self.labels, catalog)['pages']
        self.assertEqual(pages[1]['excluded_reason'], '使用教程')
        brief = self.root / 'brief.json'
        w.write_json(brief, {'messages': [{'id': 'intro', 'kind': 'points', 'source': 'test'}]})
        for reviewed_only, expected in [(False, {1, 3}), (True, {1})]:
            result = recommend(self.analysis, brief, page_catalog=catalog, reviewed_only=reviewed_only)
            self.assertEqual({row['source_slide'] for row in result['matches'][0]['primary_candidates']}, expected)
        for invalid in ([{'slide': 1, 'reason': 'conflict'}], [{'slide': 2, 'reason': ''}],
                        [{'slide': 8, 'reason': 'missing'}], [{'slide': 3, 'reason': 'duplicate'}] * 2):
            labels['excluded_pages'] = invalid
            w.write_json(self.labels, labels)
            with self.assertRaisesRegex(ValueError, 'Excluded pages'):
                d.catalog(self.analysis, self.render, self.labels, self.root / 'invalid.json')

    def test_revision_checks_preserved_page_and_promised_text(self):
        after = self.root / 'after'
        after.mkdir()
        report = w.read_json(self.render / 'render-report.json')
        report['renderer'] = 'test renderer'
        w.write_json(self.render / 'render-report.json', report)
        for number in range(1, 4):
            name = f'slide-{number:03d}.png'
            Image.new('RGB', (160, 90), 'black' if number == 2 else 'white').save(after / name)
            report['slide_images'][name] = w.sha(after / name)
        w.write_json(after / 'render-report.json', report)
        report = d.verify_revision(self.source, self.source, self.render, after,
                                   changed_slides=[2], expected_text=[(1, '原模板 重点')])
        self.assertTrue(report['passed'])
        self.assertEqual(report['changed_pages_for_visual_review'], [2])
        report = d.verify_revision(self.source, self.source, self.render, after,
                                   expected_text=[(1, '本轮承诺写入的内容')])
        self.assertEqual([i['kind'] for i in report['issues']],
                         ['unplanned_visual_difference', 'missing_expected_text'])
        report = d.verify_revision(self.source, self.source, self.render, after, page_map=[3, None, 1])
        self.assertTrue(report['passed'])
        self.assertEqual(report['compared_pages'][0], {'before_slide': 3, 'slide': 1})
        with self.assertRaisesRegex(ValueError, 'Page map'):
            d.verify_revision(self.source, self.source, self.render, after, page_map=[1, 2])
        receipt = w.read_json(after / 'render-report.json')
        receipt['source_sha256'] = '0' * 64
        w.write_json(after / 'render-report.json', receipt)
        with self.assertRaisesRegex(ValueError, 'Stale render'):
            d.verify_revision(self.source, self.source, self.render, after)

    def test_delivery_detects_stale_title_and_incomplete_figure_review(self):
        brief, evidence, design, observations = (self.root / f'{name}.json' for name in
                                                 ('brief', 'evidence', 'design', 'observations'))
        narrative = dict(question='问题', answer='回答', evidence_basis='原图', transition='收束')
        w.write_json(brief, {'messages': [
            {'title': '原模板 重点', 'narrative': narrative, 'evidence_ids': ['fig1']},
            {'title': '上一版标题', 'narrative': narrative},
            {'title': '可借用文字框', 'narrative': narrative}]})
        w.write_json(evidence, {'items': [{'id': 'fig1', 'kind': 'figure'}]})
        w.write_json(design, {})
        pdf = self.render / 'preview.pdf'
        pdf.write_bytes(b'test pdf bytes')
        receipt_path = self.render / 'render-report.json'
        receipt = w.read_json(receipt_path)
        receipt['pdf_export'] = {'sha256': w.sha(pdf)}
        w.write_json(receipt_path, receipt)
        obs = dict(source_sha256=w.sha(self.source), render_report_sha256=w.sha(receipt_path),
                   content_brief_sha256=w.sha(brief), evidence_manifest_sha256=w.sha(evidence),
                   design_brief_sha256=w.sha(design),
                   pages=[{'slide': 1, 'title_shape_id': self.ids['title']},
                          {'slide': 2, 'title_shape_id': self.ids['table']},
                          {'slide': 3, 'title_shape_id': self.ids['borrow']}])
        w.write_json(observations, obs)
        with patch('profile.validate', return_value={'profile': 'research', 'passed': True}):
            result = d.verify_delivery(self.source, self.render, brief, evidence, design, observations, pdf=pdf)
            self.assertFalse(result['passed'])
            self.assertEqual({issue['kind'] for issue in result['issues']},
                             {'title_mismatch', 'missing_figure_review'})
            pdf.write_bytes(b'wrong PDF')
            with self.assertRaisesRegex(ValueError, 'PDF is not bound'):
                d.verify_delivery(self.source, self.render, brief, evidence, design, observations, pdf=pdf)
            w.write_json(brief, {})
            with self.assertRaisesRegex(ValueError, 'observations are stale'):
                d.verify_delivery(self.source, self.render, brief, evidence, design, observations)

    def test_catalog_keeps_unreviewed_pages_as_inventory(self):
        out = self.root / 'catalog.json'; d.catalog(self.analysis, self.render, self.labels, out)
        result = d.verify_catalog(out)
        self.assertTrue(result['pages'][0]['reviewed'])
        self.assertFalse(result['pages'][1]['reviewed'])

    def test_catalog_semantics_reach_storyboard_candidates(self):
        import media_assets, storyboard
        out = self.root / 'catalog.json'; d.catalog(self.analysis, self.render, self.labels, out)
        media = self.root / 'assets.json'
        media_assets.extract([self.source], media)
        brief = self.root / 'brief.json'
        w.write_json(brief, {'messages': [{'id': 'p1', 'kind': 'image-text', 'title': '装置方法', 'source': 'notes'}]})
        board = storyboard.draft(self.analysis, brief, media, self.root / 'board.json', page_catalog=out)
        candidate = next(c for c in board['pages'][0]['candidates'] if c['source_slide'] == 1)
        self.assertEqual(candidate['template_semantics']['pattern'], 'hero-explanation')

    def test_recommended_page_can_match_reviewed_use(self):
        from recommend import recommend
        labels = w.read_json(self.labels)
        labels['pages'][0]['uses'] = ['结果解读']
        w.write_json(self.labels, labels)
        out = self.root / 'catalog.json'
        d.catalog(self.analysis, self.render, self.labels, out)
        brief = self.root / 'brief.json'
        w.write_json(brief, {'messages': [{'id': 'p1', 'kind': 'image-text', 'source': '计数结果',
                                          'images': 1, 'page_use': '结果解读'}]})
        candidate = recommend(self.analysis, brief, page_catalog=out)['matches'][0]['primary_candidates'][0]
        self.assertEqual(candidate['source_slide'], 1)
        self.assertTrue(candidate['page_use_match'])

    def test_registered_page_catalog_resolves_cached_source_and_previews(self):
        import registry
        from recommend import load_primary
        info = registry.ingest(self.source, self.root / 'library', previews=self.render, page_labels=self.labels)
        cached = d.verify_catalog(info['page_catalog'])
        self.assertEqual(cached['source_pptx'], info['source_pptx'])
        self.assertEqual(cached['source_sha256'], load_primary(info['analysis'])['sha256'])
        self.assertTrue(Path(cached['pages'][0]['preview']).is_file())

    def test_invented_shape_and_stale_preview_are_rejected(self):
        labels = w.read_json(self.labels); labels['pages'][0]['primary_shapes'] = ['9999']; w.write_json(self.labels, labels)
        with self.assertRaises(ValueError):
            d.catalog(self.analysis, self.render, self.labels, self.root / 'bad.json')
        labels['pages'][0]['primary_shapes'] = [self.ids['picture']]; w.write_json(self.labels, labels)
        out = self.root / 'catalog.json'; d.catalog(self.analysis, self.render, self.labels, out)
        (self.render / 'slide-001.png').write_bytes(b'changed')
        with self.assertRaises(ValueError): d.verify_catalog(out)

    def review_inputs(self):
        board = self.root / 'board.json'; w.write_json(board, {'pages': [{'takeaway': f'论点{n}'} for n in range(3)]})
        observations = self.root / 'observations.json'
        data = {'source_sha256': w.sha(self.source), 'storyboard_sha256': w.sha(board),
                'render_report_sha256': w.sha(self.render / 'render-report.json'),
                'pages': [{'slide': n + 1, 'planned_takeaway': f'论点{n}', 'note': '已看实际渲染',
                           'page_kind': 'content', 'layout_group': f'版式{n}', 'density': 'appropriate',
                           'two_half_images': False, 'checks': {name: True for name in d.REVIEW_CHECKS}} for n in range(3)]}
        w.write_json(observations, data)
        return board, observations, data

    def test_visual_review_checks_coverage_and_readability(self):
        board, observations, data = self.review_inputs()
        self.assertTrue(d.review(self.source, self.render, board, observations)['passed'])
        data['pages'][0]['checks']['no_tiny_body_text'] = False; w.write_json(observations, data)
        self.assertFalse(d.review(self.source, self.render, board, observations)['passed'])
        data['pages'].pop(); w.write_json(observations, data)
        with self.assertRaises(ValueError): d.review(self.source, self.render, board, observations)

    def test_visual_review_cannot_use_old_render_observations(self):
        board, observations, data = self.review_inputs()
        data['render_report_sha256'] = '0' * 64; w.write_json(observations, data)
        with self.assertRaises(ValueError): d.review(self.source, self.render, board, observations)

    def test_old_labels_do_not_approve_a_different_render(self):
        path = self.render / 'slide-001.png'; Image.new('RGB', (160, 90), 'navy').save(path)
        report_path = self.render / 'render-report.json'
        report = w.read_json(report_path); report['slide_images'][path.name] = w.sha(path)
        w.write_json(report_path, report)
        with self.assertRaises(ValueError):
            d.catalog(self.analysis, self.render, self.labels, self.root / 'new-catalog.json')

    def test_repeated_layout_and_sparse_halves_fail_visual_acceptance(self):
        board, observations, data = self.review_inputs()
        for page in data['pages']:
            page.update(layout_group='左右双图', density='low', two_half_images=True)
        w.write_json(observations, data)
        result = d.review(self.source, self.render, board, observations)
        self.assertFalse(result['passed'])
        self.assertEqual([i['kind'] for i in result['issues']], ['low_density_two_half_images'] * 3 + ['repeated_layout'])
        self.assertEqual(result['issues'][-1]['slides'], [1, 2, 3])

    def test_geometry_uses_measured_text_and_media_bounds(self):
        render = {'source_sha256': 'x', 'slides': 1, 'object_metrics': [
            {'slide': 1, 'shape_id': '1', 'coordinate_space': 'slide_points', 'type': 17, 'text_bounds_status': 'available',
             'text_bounds_points': {'x': 10, 'y': 10, 'cx': 80, 'cy': 20}},
            {'slide': 1, 'shape_id': '2', 'coordinate_space': 'slide_points', 'type': 13, 'text_bounds_status': 'no_text',
             'box_points': {'x': 70, 'y': 16, 'cx': 90, 'cy': 60}},
        ]}
        report = d.geometry_report(render)
        self.assertEqual(report['overlap_candidates'][0]['shape_ids'], ['1', '2'])
        self.assertEqual(report['overlap_candidates'][0]['intersection_points'], [20, 14])

    def test_near_footer_reports_touch_and_small_gap_but_not_nearby_columns(self):
        guide = ('47', 'footer', {'x': 40, 'y': 497, 'cx': 880, 'cy': 3})
        def text(ident, x, y):
            return {'shape_id': ident, 'text_bounds_points': {'x': x, 'y': y, 'cx': 30, 'cy': 10}}
        findings = list(d.guide_findings(1, [text('touch', 50, 488), text('gap', 60, 484),
                                             text('clear', 60, 481), text('outside', 8, 488)], [guide]))
        self.assertEqual([(item['shape_ids'][0], item['gap_pt']) for item in findings],
                         [('touch', -1), ('gap', 3)])

    def test_geometry_excludes_transparent_contain_padding(self):
        picture = self.root / 'wide.png'
        Image.new('RGB', (400, 80), 'blue').save(picture)
        plan, output = self.root / 'plan.json', self.root / 'contain.pptx'
        w.write_json(plan, {'source_sha256': w.sha(self.source), 'slides': [{'source_slide': 1, 'image_edits': [
            {'shape_id': self.ids['picture'], 'path': str(picture), 'fit': 'contain'},
        ]}]})
        w.apply(self.source, plan, output)
        report = {'source_sha256': w.sha(output), 'slides': 1, 'object_metrics': [
            {'slide': 1, 'shape_id': self.ids['title'], 'coordinate_space': 'slide_points', 'type': 17,
             'text_bounds_status': 'available', 'text_bounds_points': {'x': 10, 'y': 2, 'cx': 80, 'cy': 12}},
            {'slide': 1, 'shape_id': self.ids['picture'], 'coordinate_space': 'slide_points', 'type': 13,
             'text_bounds_status': 'no_text', 'box_points': {'x': 60, 'y': 0, 'cx': 100, 'cy': 62.5}},
        ]}
        self.assertEqual(len(d.geometry_report(report)['overlap_candidates']), 1)
        self.assertEqual(d.geometry_report(report, output)['overlap_candidates'], [])


if __name__ == '__main__': unittest.main()
