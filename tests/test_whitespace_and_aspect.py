import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import deck_audit
import page_design
from trim_margins import restack_horizontal_panels, split_vertical_panels


class WhitespaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_aspect_and_padded_contain(self):
        vertical = self.folder / 'vertical.png'
        transparent = self.folder / 'contained.png'
        solid = self.folder / 'opaque-pad.png'
        Image.new('RGB', (500, 900), 'navy').save(vertical)
        padded = Image.new('RGBA', (900, 450), (0, 0, 0, 0))
        ImageDraw.Draw(padded).rectangle((325, 0, 574, 449), fill='navy')
        padded.save(transparent)
        backing = Image.new('RGB', padded.size, '#fafafa')
        backing.paste(padded, mask=padded.getchannel('A'))
        backing.save(solid)
        pptx = Presentation()
        for picture, width, height in [(vertical, 6, 3), (vertical, 2, 3.6), (transparent, 6, 3), (solid, 6, 3)]:
            slide = pptx.slides.add_slide(pptx.slide_layouts[6])
            slide.shapes.add_picture(str(picture), Inches(2), Inches(2), Inches(width), Inches(height))
        file = self.folder / 'test.pptx'
        pptx.save(file)
        results = deck_audit.audit(file)['findings']
        underfilled = [item for item in results if item['kind'] == 'picture_box_underfilled']
        self.assertEqual([1, 3, 4], [item['slide'] for item in underfilled])
        self.assertTrue(all(row['orientation_conflict'] for row in underfilled))
        self.assertAlmostEqual(0.278, underfilled[1]['fill_ratio'], places=3)

    def test_visible_occupancy_roles_and_matched_canvas(self):
        for number, box in enumerate(((380, 105, 620, 510), (52, 88, 947, 320), (50, 82, 954, 548)), 1):
            image = Image.new('RGB', (1000, 600), '#ede6db')
            ImageDraw.Draw(image).rectangle(box, fill='#1d384a')
            image.save(self.folder / f'slide-{number:03}.png')
        report = page_design.visual_occupancy_report(self.folder)
        self.assertEqual([1, 2], [row['slide'] for row in report['whitespace_candidates']])
        self.assertIn('left_right_empty', report['whitespace_candidates'][0]['empty_directions'])
        self.assertIn('bottom_empty', report['whitespace_candidates'][1]['empty_directions'])
        self.assertFalse(page_design.visual_occupancy_report(self.folder, {1: 'cover', 2: 'section'})['whitespace_candidates'])

    def test_split_keeps_labels_axes_and_shared_legend(self):
        source = self.folder / 'curves.png'
        image = Image.new('RGB', (600, 840), 'white')
        draw = ImageDraw.Draw(image)
        draw.rectangle((180, 30, 420, 68), fill='purple')
        for top, color in ((110, 'black'), (485, 'navy')):
            draw.text((25, top), '(a)' if top == 110 else '(b)', fill=color)
            draw.line([(38, top+225), (570, top+225), (570, top+10)], fill=color, width=4)
            draw.line([(48, top+200), (260, top+140), (515, top+60)], fill=color, width=8)
            draw.text((260, top+260), 'x axis [mm]', fill=color)
        image.save(source)
        result = split_vertical_panels(source, self.folder)
        self.assertTrue(result['legend']['duplicated'])
        self.assertGreater(result['gap'][1]-result['gap'][0], 80)
        for index, panel in enumerate(result['panels']):
            self.assertGreater(panel['aspect_ratio'], 1)
            self.assertLessEqual(panel['source_box'][0], 25)
            self.assertGreater(panel['source_box'][3], 110+260+375*index)
            with Image.open(panel['dst']) as rendered:
                self.assertIn((128, 0, 128), [color for _, color in rendered.getcolors(rendered.width*rendered.height)])

    def test_split_refuses_to_cut_connected_figure(self):
        source = self.folder / 'continuous.png'
        image = Image.new('RGB', (300, 480), 'white')
        ImageDraw.Draw(image).line([(9, 10), (290, 470)], fill='black', width=3)
        image.save(source)
        with self.assertRaisesRegex(ValueError, 'No uninterrupted white band'):
            split_vertical_panels(source, self.folder)
        self.assertFalse(list(self.folder.glob('*_p?.png')))

    def test_restack_horizontal_preserves_single_legend_and_fills_wide_box(self):
        source = self.folder / 'curves.png'
        image = Image.new('RGB', (600, 840), 'white')
        draw = ImageDraw.Draw(image)
        draw.rectangle((180, 30, 420, 68), fill='purple')
        for top, color in ((110, 'black'), (485, 'navy')):
            draw.text((25, top), '(a)' if top == 110 else '(b)', fill=color)
            draw.line([(38, top+225), (570, top+225), (570, top+10)], fill=color, width=4)
            draw.line([(48, top+200), (260, top+140), (515, top+60)], fill=color, width=8)
            draw.text((260, top+260), 'x axis [mm]', fill=color)
        image.save(source)
        result = restack_horizontal_panels(source, self.folder)
        self.assertTrue(result['legend_shared'])
        self.assertGreater(result['aspect_ratio'], 1.5)
        horiz_path = Path(result['dst'])
        self.assertTrue(horiz_path.exists())
        with Image.open(horiz_path) as rendered:
            top_strip = rendered.crop((0, 0, rendered.width, 60))
            self.assertIn((128, 0, 128), [color for _, color in top_strip.getcolors(top_strip.width*top_strip.height)])
        pptx = Presentation()
        slide = pptx.slides.add_slide(pptx.slide_layouts[6])
        slide.shapes.add_picture(str(horiz_path), Inches(0.8), Inches(1.5),
                                 Inches(6.8), Inches(6.8 / result['aspect_ratio']))
        file = self.folder / 'horiz.pptx'
        pptx.save(file)
        findings = [item for item in deck_audit.audit(file)['findings'] if item['kind'] == 'picture_box_underfilled']
        self.assertEqual([], findings)

    def test_restack_horizontal_refuses_continuous_figure(self):
        source = self.folder / 'continuous.png'
        image = Image.new('RGB', (300, 480), 'white')
        ImageDraw.Draw(image).line([(9, 10), (290, 470)], fill='black', width=3)
        image.save(source)
        with self.assertRaisesRegex(ValueError, 'No uninterrupted white band'):
            restack_horizontal_panels(source, self.folder)
        self.assertFalse(list(self.folder.glob('*_horiz.png')))

    def test_interior_horizontal_gap_catches_lone_bottom_line_gaming(self):
        gaming = Image.new('RGB', (1000, 600), '#ede6db')
        draw = ImageDraw.Draw(gaming)
        draw.rectangle((60, 90, 940, 210), fill='#1d384a')
        draw.rectangle((60, 520, 940, 550), fill='#1d384a')
        gaming.save(self.folder / 'slide-001.png')

        dense = Image.new('RGB', (1000, 600), '#ede6db')
        d2 = ImageDraw.Draw(dense)
        d2.rectangle((60, 90, 940, 320), fill='#1d384a')
        d2.rectangle((60, 350, 940, 550), fill='#1d384a')
        dense.save(self.folder / 'slide-002.png')

        report = page_design.visual_occupancy_report(self.folder)
        self.assertEqual([1], [row['slide'] for row in report['whitespace_candidates']])
        self.assertIn('interior_horizontal_gap', report['whitespace_candidates'][0]['empty_directions'])
        self.assertGreater(report['whitespace_candidates'][0]['interior_gap_ratio'], 0.24)
