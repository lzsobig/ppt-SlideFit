"""Regressions for planning, binding and exact-version delivery."""
import copy
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from test_workbench import make_template

import binding_audit
import delivery
import import_objects
import page_design
import page_selection
import workbench as w
from recommend import score_slide


class OutlineTests(unittest.TestCase):
    def candidate(self, slide, group, match=True, fit=True):
        return {'source_slide': slide, 'source_sha256': 'template', 'estimated_fit': fit,
                'composition_match': match, 'template_semantics': {'layout_group': group}}

    def test_unresolved_whole_deck_repeat_is_reported_without_weakening_semantics(self):
        messages = [{'id': f'p{i}', 'kind': 'image-text'} for i in range(4)]
        same = self.candidate(1, 'same')
        high_risk = self.candidate(2, 'only looks different', match=False)
        unsuitable = self.candidate(3, 'native chart', fit=False)
        alternate = self.candidate(4, 'wide chart')
        choices = [[same, high_risk], [same, unsuitable], [same, alternate], [same]]
        result = page_selection.plan_outline(messages, choices)
        self.assertEqual([p['proposed']['source_slide'] for p in result['pages']], [1, 1, 4, 1])
        self.assertIn('review_repeated_layout', {r['kind'] for r in result['baseline_findings']})
        self.assertEqual([item['slides'] for item in result['findings']], [[1, 2, 4]])
        self.assertFalse(result['automatic_selection'])

    def test_comparison_series_can_reuse_a_layout_twice(self):
        messages = [{'id': f'p{i}', 'kind': 'comparison', 'compare_series': 'conditions'}
                    for i in range(3)]
        same = self.candidate(1, 'same')
        alt = self.candidate(2, 'alt')
        result = page_selection.plan_outline(messages, [[same, alt]] * 3)
        self.assertEqual([p['proposed']['source_slide'] for p in result['pages']], [1, 1, 2])
        self.assertEqual(result['baseline_findings'][0]['declared_comparison_series'], 'conditions')
        self.assertFalse(result['findings'])
        pages = [{'slide': i, 'page_kind': 'content', 'layout_group': 'pair',
                  'density': 'appropriate', 'two_half_images': True,
                  'series_rationale': 'Same scale and stable panel ordering for three independent materials'}
                 for i in range(1, 4)]
        self.assertFalse(page_design.rhythm_issues(pages[:2]))
        self.assertEqual([issue['kind'] for issue in page_design.rhythm_issues(pages)], ['repeated_layout'])
        pages[-1]['density'] = 'low'
        self.assertEqual({issue['kind'] for issue in page_design.rhythm_issues(pages)},
                         {'repeated_layout', 'low_density_two_half_images'})

    def test_role_and_explicit_picture_size_prevent_false_fits(self):
        cover = dict(self.candidate(1, 'cover'), page_type='cover_candidate')
        large = dict(self.candidate(2, 'figures'), page_type='content_candidate')
        message = {'id': 'evidence', 'kind': 'image-text', 'images': 1, 'min_picture_frame_pt': [180, 100]}
        result = page_selection.plan_outline([message], [[cover, large]])
        self.assertEqual(result['pages'][0]['proposed'], large)
        frame = {'image': True, 'geometry_xml': f'<a:xfrm xmlns:a="{w.A}"><a:ext cx="900000" cy="700000"/></a:xfrm>'}
        slide = {'slide_index': 1, 'objects': [frame]}
        self.assertIn('insufficient_picture_frames_at_minimum_size', score_slide(message, slide)['issues'])
        frame['geometry_xml'] = frame['geometry_xml'].replace('900000', '2400000').replace('700000', '1300000')
        self.assertTrue(score_slide(message, slide)['estimated_fit'])

    def test_mirroring_or_interleaving_does_not_remove_layout_repetition(self):
        pages = [{'slide': i, 'page_kind': 'content', 'layout_group': f'group-{i}',
                  'visual_family': 'single-figure-analysis' if i in (1, 4, 8) else f'other-{i}',
                  'density': 'appropriate', 'two_half_images': False} for i in range(1, 9)]
        pages[4] = {'slide': 5, 'page_kind': 'section'}
        self.assertEqual(page_design.rhythm_issues(pages), [
            {'kind': 'concentrated_visual_family', 'slides': [1, 4, 8],
             'layout_group': 'single-figure-analysis'}])

    def test_recommend_can_replace_an_interleaved_repeat(self):
        messages = [{'id': f'p{i}', 'kind': 'image-text'} for i in range(5)]
        same, process, alt = [self.candidate(i, name) for i, name in enumerate(('same', 'process', 'alt'), 1)]
        result = page_selection.plan_outline(messages, [[same], [process], [same], [process], [same, alt]])
        self.assertEqual(result['baseline_findings'][0]['slides'], [1, 3, 5])
        self.assertEqual([p['proposed']['source_slide'] for p in result['pages']], [1, 2, 1, 2, 3])
        self.assertFalse(result['findings'])

    def test_measured_body_font_flags_small_runs_but_not_footer(self):
        report = {'slides': 2, 'source_sha256': 'fixture', 'canvas_emu': {'width': 12192000, 'height': 6858000},
                  'object_metrics': [
                      {'slide': 1, 'shape_id': str(i), 'coordinate_space': 'slide_points',
                       'type': 17, 'text_bounds_status': 'available',
                       'text_bounds_points': {'x': 0, 'y': y, 'cx': 150, 'cy': 10},
                       'font_runs': [{'points': size, 'characters': 10}]}
                      for i, (y, size) in enumerate([(120, 12), (515, 12), (260, 17), (340, 20)], 1)]}
        report['object_metrics'].append(dict(report['object_metrics'][2], slide=2, shape_id='1'))
        findings = page_design.geometry_report(report)['small_text_candidates']
        self.assertEqual([(item['slide'], item['shape_id'], item['kind']) for item in findings], [
            (1, '1', 'small_projected_text'), (1, '3', 'below_projection_text_target'),
            (2, '1', 'below_projection_text_target')])


class BindingDeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source, self.ids = make_template(self.root)
        self.plan_path = self.root / 'plan.json'
        self.output = self.root / 'filled.pptx'
        self.plan = {'source_sha256': w.sha(self.source), 'slides': [
            {'source_slide': 1, 'replacements': [
                {'shape_id': self.ids['title'], 'node_texts': ['Test title', ' new']},
                {'shape_id': self.ids['body'], 'text': 'Stage A\nSecond detail'}]}]}
        self.review_dir = self.root / 'gate'
        self.previews = self.root / 'render'

    def add_annotations(self):
        annotation = self.root / 'regions.json'
        i = self.ids
        regions = [{'id': role, 'anchor_shape_id': i[role], 'slots': [
            {'id': role, 'role': role, 'content_shape_id': i[role], 'shape_path': [i[role]]}]}
                   for role in ('title', 'body')]
        w.write_json(annotation, {'source_sha256': self.plan['source_sha256'], 'review_note': 'Reviewed fixture boxes',
                                 'slides': [{'slide': 1, 'regions': regions, 'protected_shape_ids': [i['picture']]}]})
        self.plan['binding_annotations'] = {'path': annotation.name, 'sha256': w.sha(annotation)}
        self.plan['slides'][0]['binding_review'] = {'replacements:1': 'title', 'replacements:2': 'body'}
        return annotation

    def test_wrong_region_and_group_path_stop_before_cloning(self):
        annotation = self.add_annotations()
        self.assertTrue(binding_audit.audit(self.source, self.plan, self.root)['pages'][0]['region_review'])
        self.plan['slides'][0]['binding_review'] = {'replacements:1': 'body', 'replacements:2': 'title'}
        w.write_json(self.plan_path, self.plan)
        with self.assertRaisesRegex(ValueError, 'outside its reviewed slot'):
            w.apply(self.source, self.plan_path, self.output)
        self.assertFalse(self.output.exists())
        self.plan['slides'][0]['binding_review'] = {'replacements:1': 'title', 'replacements:2': 'body'}
        data = w.read_json(annotation)
        data['slides'][0]['regions'][0]['slots'][0]['shape_path'].insert(0, '999')
        w.write_json(annotation, data)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            binding_audit.audit(self.source, self.plan, self.root)
        self.plan['binding_annotations']['sha256'] = w.sha(annotation)
        with self.assertRaisesRegex(ValueError, 'Parent group path differs'):
            binding_audit.audit(self.source, self.plan, self.root)

    def test_duplicate_and_protected_bindings_fail_on_the_original(self):
        title = self.plan['slides'][0]['replacements'][0]
        self.plan['slides'][0]['replacements'].append(title)
        with self.assertRaisesRegex(ValueError, 'Duplicate native binding'):
            binding_audit.audit(self.source, self.plan, self.root)
        self.plan['slides'][0]['replacements'].pop()
        self.add_annotations()
        self.plan['slides'][0]['image_edits'] = [{'shape_id': self.ids['picture'], 'path': 'unused.png'}]
        with self.assertRaisesRegex(ValueError, 'protected object'):
            binding_audit.audit(self.source, self.plan, self.root)

    def assess(self, **options):
        return delivery.assess(self.output, self.source, self.plan_path, self.review_dir, check_only=True, **options)

    def fixture_render(self, renderer):
        from layout import scene

        self.previews.mkdir(exist_ok=True)
        picture = self.previews / 'slide-001.png'
        Image.new('RGB', (32, 18), 'white').save(picture)
        canvas = scene(self.output.read_bytes())['canvas_emu']
        report = self.previews / 'render-report.json'
        w.write_json(report, {'renderer': renderer, 'source_sha256': w.sha(self.output), 'slides': 1,
                             'canvas_emu': {'width': canvas['cx'], 'height': canvas['cy']},
                             'slide_images': {picture.name: w.sha(picture)}})
        return report

    def test_delivery_pending_failure_pass_and_rejects_stale_review(self):
        w.write_json(self.plan_path, self.plan)
        w.apply(self.source, self.plan_path, self.output)
        self.assertEqual(self.assess()['stages']['render'], 'pending')
        report = self.fixture_render('approximate')
        self.assertEqual(self.assess(previews=self.previews)['stages']['render'], 'fail')
        # This fixture exercises gate transitions; it does not attest to Office rendering.
        self.fixture_render('Microsoft PowerPoint')
        self.assertEqual(self.assess(previews=self.previews)['stages']['visual_review'], 'pending')
        tasks = w.read_json(self.review_dir / 'visual-review-tasks.json')
        observed = {key: tasks[key] for key in ('source_sha256', 'template_sha256', 'plan_sha256', 'render_report_sha256')}
        observed['pages'] = [{'slide': 1, 'page_kind': 'content', 'layout_group': 'fixture',
                              'density': 'appropriate', 'two_half_images': False,
                              'planned_takeaway': tasks['pages'][0]['planned_takeaway'],
                              'checks': dict.fromkeys(page_design.REVIEW_CHECKS, True),
                              'note': 'Fixture visual state transition'}]
        path = self.root / 'observations.json'
        w.write_json(path, observed)
        result = self.assess(previews=self.previews, observations=path)
        self.assertTrue(result['passed'])
        caps = {o['shape_id']: o['capabilities'] for o in result['editability'][0]['objects']}
        self.assertIn('edit_text', caps[self.ids['title']])
        self.assertEqual(caps[self.ids['picture']], ['move', 'replace_picture'])
        self.assertEqual(self.assess(previews=self.previews, stale_terms=['Second detail'])['stages']['content'], 'fail')
        data = w.read_json(report)
        data['render_note'] = 'receipt changed'
        w.write_json(report, data)
        self.assertEqual(self.assess(previews=self.previews, observations=path)['stages']['visual_review'], 'fail')

    def test_reflow_gate_checks_exact_package_and_selection(self):
        from reflow import apply

        plan = {'schema': 'ppt-slidefit-reflow.v1', 'source_sha256': w.sha(self.source),
                'pages': [{'slide': 1, 'placements': [
                    {'shape_id': self.ids['body'], 'box': [45, 150, 340, 142]}]}]}
        w.write_json(self.plan_path, plan)
        apply(self.source, self.plan_path, self.output)
        result = self.assess(slides='1')
        self.assertEqual(result['fidelity_basis'], 'exact_native_replay')
        self.assertEqual(result['stages']['object_fidelity'], 'pass')
        with self.assertRaisesRegex(ValueError, 'cover all planned edits'):
            self.assess(slides='2')
        data = w.entries(self.output)
        second = w.refs(self.output)[1].part_name
        data[second] = data[second].replace(b'</p:sld>', b'<!-- extra change --></p:sld>')
        w.save_package(self.output, data)
        self.assertEqual(self.assess(slides='1')['stages']['object_fidelity'], 'missing_or_stale')

    def test_explicit_group_style_changes_fill_only_and_rejects_inheritance(self):
        def tag(prefix, name):
            return f"{{{w.NS[prefix]}}}{name}"

        group = w.X.Element(tag('p', 'grpSp'))
        shape = w.X.SubElement(group, tag('p', 'sp'))
        props = w.X.SubElement(shape, tag('p', 'spPr'))
        fill = w.X.SubElement(w.X.SubElement(props, tag('a', 'solidFill')), tag('a', 'srgbClr'), val='0066CC')
        tx = w.X.SubElement(shape, tag('p', 'txBody'))
        run = w.X.SubElement(w.X.SubElement(tx, tag('a', 'p')), tag('a', 'r'))
        run_props = w.X.SubElement(run, tag('a', 'rPr'), sz='1800')
        ink = w.X.SubElement(w.X.SubElement(run_props, tag('a', 'solidFill')), tag('a', 'srgbClr'), val='0066CC')
        for face in ('latin', 'ea'):
            w.X.SubElement(run_props, tag('a', face), typeface='Microsoft YaHei')
        w.X.SubElement(run, tag('a', 't')).text = '步骤流程'
        package = w.entries(self.source)
        import_objects.explicit_native_component(package, package, group)
        import_objects.apply_fill_colors(group, {'style_policy': 'explicit_native', 'fill_colors': {'0066CC': '203F69'}})
        self.assertEqual((fill.get('val'), ink.get('val')), ('203F69', '0066CC'))
        inherited = copy.deepcopy(group)
        inherited.find('.//' + tag('a', 'srgbClr')).tag = tag('a', 'schemeClr')
        with self.assertRaisesRegex(ValueError, 'without themed values'):
            import_objects.explicit_native_component(package, package, inherited)
