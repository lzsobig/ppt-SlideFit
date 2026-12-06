import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import library_discovery as ld
import registry as reg
from trim_margins import prepare_figure


class TemplateSelectionAndPrepTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def _make_pptx(self, name, box_inches):
        path = self.folder / name
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        img_path = self.folder / f'{name}.png'
        Image.new('RGB', (400, 400), '#1d384a').save(img_path)
        w_in, h_in = box_inches
        slide.shapes.add_picture(str(img_path), Inches(1), Inches(1), Inches(w_in), Inches(h_in))
        prs.save(path)
        return path

    def test_select_template_profile_donor_branding_and_ratios(self):
        lib = self.folder / 'lib'
        p_clean = self._make_pptx('clean.pptx', (6.8, 4.0))
        p_crest = self._make_pptx('crest.pptx', (3.0, 3.0))
        p_donor = self._make_pptx('donor.pptx', (5.0, 3.0))
        p_career = self._make_pptx('career.pptx', (5.0, 3.0))

        id_clean = reg.ingest(p_clean, library=lib)['template_id']
        id_crest = reg.ingest(p_crest, library=lib)['template_id']
        id_donor = reg.ingest(p_donor, library=lib)['template_id']
        id_career = reg.ingest(p_career, library=lib)['template_id']

        labels = {
            id_clean: {'name': 'Clean Gray', 'family': 'Gray', 'purpose': '学术研究汇报',
                       'profiles': ['research', 'defense'], 'tone': 'gray', 'density': 'high',
                       'clean_branding': True, 'donor_only': False},
            id_crest: {'name': 'Crest Blue', 'family': 'Blue', 'purpose': '毕业答辩',
                       'profiles': ['research', 'defense'], 'tone': 'blue', 'density': 'high',
                       'clean_branding': False, 'donor_only': False},
            id_donor: {'name': 'Flowchart Donor', 'family': 'Flow', 'purpose': '科研流程图',
                       'profiles': ['research'], 'tone': 'blue', 'density': 'standard',
                       'clean_branding': True, 'donor_only': True},
            id_career: {'name': 'Career Deck', 'family': 'Career', 'purpose': '职业规划',
                        'profiles': ['career'], 'tone': 'blue-gold', 'density': 'standard',
                        'clean_branding': True, 'donor_only': False},
        }
        (lib / 'template-labels.json').write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding='utf-8')

        res_research = ld.select_template(lib, profile='research', image_ratios=[1.7])
        self.assertEqual('Clean Gray', res_research['selected']['name'])
        self.assertEqual([id_donor], [d['template_id'] for d in res_research['donor_libraries']])
        self.assertNotIn(id_donor, [c['template_id'] for c in res_research['candidates']])

        res_tone = ld.select_template(lib, profile='research', tone='blue', allow_third_party_crest=True)
        self.assertEqual('Crest Blue', res_tone['selected']['name'])

        res_career = ld.select_template(lib, profile='career')
        self.assertEqual('Career Deck', res_career['selected']['name'])

    def test_library_admission_and_doctor(self):
        import subprocess
        lib = self.folder / 'lib'
        ids = [reg.ingest(self._make_pptx(f'{n}.pptx', (n+2, 2)), library=lib)['template_id']
               for n in range(4)]
        labels = {ids[0]: {'name': 'main'}, ids[1]: {'archived': True}, ids[2]: {'donor_only': True}}
        (lib / 'template-labels.json').write_text(json.dumps(labels), encoding='utf-8')
        result = ld.select_template(lib)
        self.assertEqual([ids[0]], [r['template_id'] for r in result['candidates']])
        self.assertIn(ids[3], [r['template_id'] for r in result['warnings']])
        self.assertEqual({ids[0], ids[3]}, {r['template_id'] for r in ld.select_template(
            lib, include_unlabeled=True)['candidates']})
        output = subprocess.check_output([sys.executable, str(Path(ld.__file__).with_name('workbench.py')),
                                          'doctor', '--check-library', '--library', str(lib)])
        self.assertEqual(json.loads(output)['library'], dict(total=4, main_templates=1, donor_libraries=1,
                                                            archived=1, unlabeled=[ids[3]]))

    def test_three_stacked_panels_and_unhelpful_restack(self):
        for count in (2, 3):
            path = self.folder / f'{count}.png'
            image = Image.new('RGB', (330, 540), 'white')
            draw = ImageDraw.Draw(image)
            for i in range(count):
                top = 10 + i * (520 // count)
                draw.rectangle((10, top, 319, top + 95), outline='black', width=3)
            image.save(path)
            # Each panel is deliberately wide; joining them worsens a modest landscape target.
            target = 1.3
            result = prepare_figure(path, self.folder / 'figures', target_ratio=target)
            if count == 3:
                self.assertEqual('keep_vertical_multi_panel', result['action'])
            else:
                self.assertNotEqual('restack_horizontal', result['action'])

    def test_prepare_figure_branches(self):
        stacked = self.folder / 'stacked.png'
        img = Image.new('RGB', (600, 840), 'white')
        draw = ImageDraw.Draw(img)
        draw.rectangle((180, 30, 420, 68), fill='purple')
        for top, color in ((110, 'black'), (485, 'navy')):
            draw.line([(38, top+225), (570, top+225), (570, top+10)], fill=color, width=4)
            draw.line([(48, top+200), (260, top+140), (515, top+60)], fill=color, width=8)
        img.save(stacked)

        out_auto = self.folder / 'out_auto'
        r_auto = prepare_figure(stacked, out_auto, target_ratio=1.7, layout_mode='auto')
        self.assertEqual('restack_horizontal', r_auto['action'])
        self.assertTrue(Path(r_auto['dst']).exists())

        out_two = self.folder / 'out_two'
        r_two = prepare_figure(stacked, out_two, target_ratio=1.7, layout_mode='two_column')
        self.assertEqual('split_vertical', r_two['action'])
        self.assertEqual(2, len(r_two['panels']))

        continuous = self.folder / 'continuous.png'
        c_img = Image.new('RGB', (300, 480), 'white')
        ImageDraw.Draw(c_img).line([(9, 10), (290, 470)], fill='black', width=3)
        c_img.save(continuous)
        out_cont = self.folder / 'out_cont'
        r_cont = prepare_figure(continuous, out_cont, target_ratio=1.7, layout_mode='auto')
        self.assertEqual('keep_vertical_use_narrow_box', r_cont['action'])
        self.assertIn('窄竖图框', r_cont['recommendation'])
        self.assertFalse(list(out_cont.glob('*_horiz.png')))

        landscape = self.folder / 'landscape.png'
        l_img = Image.new('RGB', (800, 450), 'white')
        ImageDraw.Draw(l_img).rectangle((40, 40, 760, 410), fill='navy')
        l_img.save(landscape)
        out_land = self.folder / 'out_land'
        r_land = prepare_figure(landscape, out_land, target_ratio=1.7, layout_mode='auto')
        self.assertEqual('trim_only', r_land['action'])
