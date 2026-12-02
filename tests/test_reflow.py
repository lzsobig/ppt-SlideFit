"""Native replay moves only declared objects, with deterministic package contents."""
from pathlib import Path
import tempfile
import unittest

from test_workbench import make_template
import reflow
import workbench as w


class ReflowTests(unittest.TestCase):
    def test_replay_keeps_assets_and_other_parts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, ids = make_template(root)
            plan = root / 'plan.json'
            picture = {'shape_id': ids['picture'], 'box': [400, 100, 300, 300], 'fit': 'contain'}
            w.write_json(plan, {'schema': 'ppt-slidefit-reflow.v1', 'source_sha256': w.sha(source),
                               'pages': [{'slide': 1, 'placements': [picture,
                                 {'shape_id': ids['body'], 'box': [40, 100, 300, 100],
                                  'text': '说明更新\nOriginal English detail'}]}]})
            first = root / 'first.pptx'
            second = root / 'second.pptx'
            report = reflow.apply(source, plan, first)
            reflow.apply(source, plan, second)
            original, after = w.entries(source), w.entries(first)
            self.assertEqual(w.entries(second), after)
            self.assertEqual([k for k in original if original[k] != after[k]], report['changed_parts'])
            box = report['pages'][1][ids['picture']]['box_pt']
            self.assertAlmostEqual(box[2] / box[3], 5.2 / 3.25, places=4)
            self.assertGreater(box[1], 100)

            invalid = w.read_json(plan)
            invalid['pages'][0]['placements'][0]['box'] = [900, 0, 300, 100]
            w.write_json(plan, invalid)
            with self.assertRaisesRegex(ValueError, 'outside the slide'):
                reflow.apply(source, plan, root / 'invalid.pptx')
            self.assertFalse((root / 'invalid.pptx').exists())
