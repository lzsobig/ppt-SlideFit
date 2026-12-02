"""Regression gates for profile audit findings, including CLI failure reports."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from test_profile import design_brief, make_evidence, research_brief, roadshow_brief, run_profile


class ProfileGateTests(unittest.TestCase):
    def audit(self, brief=None, mutate_evidence=None, mutate_design=None, strict=True):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            brief = brief or research_brief(['fig1'])
            evidence = make_evidence(folder)
            design = design_brief()
            design['layout_families'] = sorted({m['layout_family'] for m in brief['messages']})
            while len(design['layout_families']) < 3:
                design['layout_families'].append('spare-' + str(len(design['layout_families'])))
            if mutate_evidence:
                mutate_evidence(evidence)
            if mutate_design:
                mutate_design(design)
            completed, audit = run_profile(folder, brief, evidence, design, strict=strict)
            self.assertIsNotNone(audit, completed.stderr)
            self.assertNotIn('Traceback', completed.stderr)
            return completed.returncode, audit

    def assert_rejected(self, code, **kwargs):
        exit_code, audit = self.audit(**kwargs)
        self.assertEqual(exit_code, 1)
        self.assertIn(code, {e['code'] for e in audit['errors']})

    def test_invalid_roadshow_roles_write_audit(self):
        for value in ([], {}, True, 7, None):
            with self.subTest(value=value):
                brief = roadshow_brief(evidence_ids=['fig1'])
                brief['messages'][0]['role'] = value
                self.assert_rejected('message_role_required', brief=brief)

    def test_figure_requires_identifier(self):
        for value in (None, '', ' '):
            with self.subTest(value=value):
                def mutate(e):
                    if value is None:
                        e['items'][0].pop('figure')
                    else:
                        e['items'][0]['figure'] = value
                self.assert_rejected('evidence_figure_required', mutate_evidence=mutate)

    def test_invalid_research_kind_writes_audit(self):
        for value in ([], {}):
            with self.subTest(value=value):
                brief = research_brief(['fig1'])
                brief['messages'][1]['kind'] = value
                self.assert_rejected('unsupported_message_kind', brief=brief)

    def test_asset_requires_explicit_redrawn_flag(self):
        self.assert_rejected('evidence_redrawn_required',
                             mutate_evidence=lambda e: e['items'][0].pop('redrawn'))

    def test_family_must_be_declared(self):
        self.assert_rejected('design_layout_family_missing',
                             mutate_design=lambda d: d.update(layout_families=['a', 'b', 'c']))

    def long_brief(self, pages, families):
        brief = research_brief(['fig1'])
        result = brief['messages'][1]
        brief['messages'] = []
        for i in range(pages):
            message = copy.deepcopy(result)
            message.update(id=f'p{i}', layout_family=f'f{i % families}', layout_variant=f'v{i}')
            brief['messages'].append(message)
        return brief

    def test_actual_family_count_boundaries(self):
        for families in (2, 4, 8):
            with self.subTest(families=families):
                brief = self.long_brief(10, families)
                exit_code, audit = self.audit(brief=brief, strict=False)
                self.assertEqual(exit_code, 0)
                self.assertIn('layout_family_count_invalid', {w['code'] for w in audit['warnings']})
                self.assertEqual(self.audit(brief=brief)[0], 1)
        for families in (5, 7):
            with self.subTest(families=families):
                self.assertEqual(self.audit(brief=self.long_brief(10, families))[0], 0)

    def test_fifteen_pages_get_variant_guidance(self):
        brief = self.long_brief(15, 5)
        self.assertEqual(self.audit(brief=brief)[0], 0)
        for m in brief['messages']:
            m['layout_variant'] = 'single-variant'
        exit_code, audit = self.audit(brief=brief, strict=False)
        self.assertEqual(exit_code, 0)
        self.assertIn('layout_variants_required', {w['code'] for w in audit['warnings']})
        self.assertEqual(self.audit(brief=brief)[0], 1)

    def test_short_deck_and_general_stay_compatible(self):
        self.assertEqual(self.audit()[0], 0)
        brief = {'messages': [{'id': 'p1', 'kind': 'points', 'source': 'notes.md'}]}
        with tempfile.TemporaryDirectory() as folder:
            completed, audit = run_profile(Path(folder), brief)
            self.assertEqual(completed.returncode, 0)
            self.assertTrue(audit['passed'])


if __name__ == '__main__':
    unittest.main()
