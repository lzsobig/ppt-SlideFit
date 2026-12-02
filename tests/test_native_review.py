"""Regression coverage for PPTX edits and independent read-back."""
import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from pptx import Presentation

from test_workbench import make_template
import workbench as w
from native_review import readback


class NativeReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source, self.ids = make_template(self.folder)

    def run_plan(self, pages, name='filled'):
        plan = {'source_sha256': w.sha(self.source), 'slides': pages}
        plan_path = self.folder / f'{name}.json'
        w.write_json(plan_path, plan)
        output = self.folder / f'{name}.pptx'
        audit = w.apply(self.source, plan_path, output)
        self.assertTrue(audit['readback']['passed'])
        self.assertEqual(audit['readback']['sha256'], w.sha(output))
        return plan, output

    def test_repeat_can_preserve_replace_and_clear_notes(self):
        deck = Presentation(str(self.source))
        deck.slides[0].notes_slide.notes_text_frame.text = '旧备注'
        deck.save(str(self.source))
        _, output = self.run_plan([
            {'source_slide': 1}, {'source_slide': 1, 'notes': '新备注\r\n#1 讨论'},
            {'source_slide': 1, 'notes': ''},
        ])
        slides = Presentation(str(output)).slides
        self.assertEqual(slides[0].notes_slide.notes_text_frame.text, '旧备注')
        self.assertEqual(slides[1].notes_slide.notes_text_frame.text, '新备注\n#1 讨论')
        self.assertFalse(slides[2].has_notes_slide)

    def test_create_notes_for_deck_without_notes_master(self):
        deck = Presentation()
        deck.slides.add_slide(deck.slide_layouts[6])
        deck.save(str(self.source))
        self.assertFalse(any(k.startswith('ppt/notesMasters/') for k in w.entries(self.source)))
        _, output = self.run_plan([{'source_slide': 1, 'notes': 'First line\n\n末行'}])
        slide = Presentation(str(output)).slides[0]
        self.assertEqual(slide.notes_slide.notes_text_frame.text, 'First line\n\n末行')

    def test_missing_or_duplicate_destination_requires_explicit_choice(self):
        deck = Presentation(str(self.source))
        shape = deck.slides[0].shapes[0]
        shape.click_action.target_slide = deck.slides[1]
        rid = shape._element.xpath('.//a:hlinkClick')[0].get(f'{{{w.R}}}id')
        deck.save(str(self.source))
        for pages in [[{'source_slide': 1}], [{'source_slide': 1}, {'source_slide': 2}, {'source_slide': 2}]]:
            with self.assertRaisesRegex(ValueError, 'slide_links'):
                self.run_plan(pages, 'invalid')
        _, output = self.run_plan([{'source_slide': 2}, {'source_slide': 1}])
        slides = Presentation(str(output)).slides
        self.assertEqual(slides[1].shapes[0].click_action.target_slide.slide_id, slides[0].slide_id)
        _, output = self.run_plan([
            {'source_slide': 1, 'slide_links': {rid: 3}}, {'source_slide': 2}, {'source_slide': 2},
        ], 'retargeted')
        slides = Presentation(str(output)).slides
        self.assertEqual(slides[0].shapes[0].click_action.target_slide.slide_id, slides[2].slide_id)
        _, output = self.run_plan([{'source_slide': 1, 'slide_links': {rid: None}}], 'removed')
        self.assertIsNone(Presentation(str(output)).slides[0].shapes[0].click_action.target_slide)
        self.assertEqual(len(w.refs(output)), 1)

    def test_contain_keeps_both_edges_and_clears_template_crop(self):
        deck = Presentation(str(self.source))
        picture = next(s for s in deck.slides[0].shapes if str(s.shape_id) == self.ids['picture'])
        picture.crop_left = .15
        picture.crop_right = .2
        deck.save(str(self.source))
        image_path = self.folder / 'wide.png'
        figure = Image.new('RGB', (360, 60), 'black')
        figure.paste('red', (0, 0, 25, 60))
        figure.paste('blue', (335, 0, 360, 60))
        figure.save(image_path)
        plan, output = self.run_plan([{'source_slide': 1, 'image_edits': [
            {'shape_id': self.ids['picture'], 'path': str(image_path), 'fit': 'contain'},
        ]}])
        slide = Presentation(str(output)).slides[0]
        result = next(s for s in slide.shapes if str(s.shape_id) == self.ids['picture'])
        self.assertEqual((result.crop_left, result.crop_right), (0, 0))
        self.assertEqual((result.left, result.top, result.width, result.height),
                         (picture.left, picture.top, picture.width, picture.height))
        with Image.open(io.BytesIO(result.image.blob)) as rendered:
            self.assertEqual(rendered.getpixel((2, rendered.height // 2)), (255, 0, 0, 255))
            self.assertEqual(rendered.getpixel((rendered.width - 3, rendered.height // 2)), (0, 0, 255, 255))
            self.assertEqual(rendered.getpixel((2, 0))[3], 0)
        result.crop_left = .4
        damaged = self.folder / 'damaged.pptx'
        slide.part.package.save(str(damaged))
        audit = readback(damaged, plan, self.source, plan_dir=self.folder)
        self.assertEqual(audit['errors'][0]['kind'], 'picture_mismatch')

    def test_readback_reports_stale_text_and_changed_planned_runs(self):
        plan, output = self.run_plan([{'source_slide': 1, 'replacements': [
            {'shape_id': self.ids['title'], 'node_texts': ['Lorem ipsum ', '旧项目']},
        ]}])
        result = readback(output, plan, self.source, ['旧项目'])
        self.assertEqual({e['kind'] for e in result['errors']}, {'stale_text', 'template_placeholder'})
        self.assertEqual({e['page'] for e in result['errors']}, {1})
        data = w.entries(output)
        part = w.refs(output)[0].part_name
        root = w.xml(data[part])
        w.replace_text(w.objects(root)[self.ids['title']], {'node_texts': ['Unexpected ', 'edit']})
        data[part] = w.dump_xml(root)
        tampered = self.folder / 'tampered.pptx'
        w.save_package(tampered, data)
        self.assertEqual(readback(tampered, plan, self.source)['errors'][0]['kind'], 'text_mismatch')

    def test_shape_ids_in_exclusive_compatibility_branches(self):
        root = w.xml(f'''<p:sld xmlns:p="{w.P}" xmlns:mc="{w.MC}">
          <mc:AlternateContent>
            <mc:Choice Requires="p"><p:cNvPr id="12"/><p:cNvPr id="13"/><p:cNvPr id="13"/></mc:Choice>
            <mc:Fallback><p:cNvPr id="12"/><p:cNvPr id="14"/></mc:Fallback>
          </mc:AlternateContent>
          <p:cNvPr id="14"/>
        </p:sld>'''.encode())
        self.assertEqual(w.duplicate_shape_ids(root), ['13', '14'])

    def test_readback_honors_existing_table_edit_inputs(self):
        deck = Presentation(str(self.source))
        deck.slides[1].shapes[0].table.cell(0, 0).text = '旧\n第二行'
        deck.save(str(self.source))
        for index, cell in enumerate([{'text': '新'}, {'paragraphs': ['新', '改']}]):
            self.run_plan([{'source_slide': 2, 'table_edits': [
                {'table_id': f's02_tbl{self.ids["table"]}', 'cells': [{'row': '0', 'col': '0', **cell}]},
            ]}], f'table-{index}')
