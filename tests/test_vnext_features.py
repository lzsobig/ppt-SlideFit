"""Regression coverage for native refinement and preflight."""
import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Inches, Pt

from test_workbench import make_template
import deck_audit
import layout
import media_gc
import render_powerpoint as renderer
import workbench as w
import workspace
from native_review import picture_bytes


class VNextTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_materialize_donor_theme_color_and_fonts(self):
        import import_objects as importer
        source, _ = make_template(self.folder)
        package = w.entries(source)
        part = w.refs(source)[0].part_name
        node = w.xml(f'<p:sp xmlns:p="{w.P}" xmlns:a="{w.A}"><p:spPr><a:solidFill><a:schemeClr val="tx1"><a:lumMod val="75000"/></a:schemeClr></a:solidFill></p:spPr><p:txBody><a:p><a:r><a:rPr lang="zh-CN"><a:latin typeface="+mj-lt"/><a:ea typeface="+mn-ea"/></a:rPr><a:t>校准</a:t></a:r></a:p></p:txBody></p:sp>'.encode())
        importer.materialize_styles(package, part, node, {})
        rgb = node.find('.//a:srgbClr', w.NS)
        self.assertEqual(rgb.get('val'), '000000')
        self.assertEqual(rgb[0].get('val'), '75000')
        for channel in ('latin', 'ea'):
            face = node.find('.//a:' + channel, w.NS).get('typeface')
            self.assertTrue(face and not face.startswith('+'))
        importer.materialize_styles(package, part, node, dict(latin_font='Times New Roman', ea_font='微软雅黑'))
        self.assertEqual(node.find('.//a:ea', w.NS).get('typeface'), '微软雅黑')

    def test_native_shape_fill_preserves_effect_and_readback(self):
        source, ids = make_template(self.folder)
        data = w.entries(source)
        slide = w.refs(source)[0].part_name
        root = w.xml(data[slide])
        picture = w.objects(root)[ids['picture']]
        shape = next(n for n in w.objects(root).values() if n.tag == f'{{{w.P}}}sp'
                     and n.xpath('./p:spPr/a:prstGeom[@prst="roundRect"]', namespaces=w.NS))
        ident = shape.xpath('./*/p:cNvPr/@id', namespaces=w.NS)[0]
        props = shape.find(f'{{{w.P}}}spPr')
        fill = w.blip_fill_node(picture)
        fill.tag = f'{{{w.A}}}blipFill'
        props.replace(props.find(f'{{{w.A}}}solidFill'), fill)
        effects = w.X.SubElement(props, f'{{{w.A}}}effectLst')
        w.X.SubElement(effects, f'{{{w.A}}}reflection', blurRad='100')
        data[slide] = w.dump_xml(root)
        w.save_package(source, data)
        self.assertEqual(next(o for o in w.analyze(source)['slides'][0]['objects']
                              if o['shape_id'] == ident)['image_fill_kind'], 'shape_fill')
        image = self.folder / 'replacement.png'
        Image.new('RGBA', (120, 120), (240, 0, 0, 128)).save(image)
        for mode in ('contain', 'cover', 'stretch'):
            with self.subTest(mode=mode):
                plan = self.folder / f'{mode}.json'
                edit = {'path': image.name, 'shape_id': ident, 'fit': mode}
                if mode == 'contain':
                    edit['pad_color'] = '#FFFFFF'
                w.write_json(plan, {'source_sha256': w.sha(source),
                                    'slides': [{'source_slide': 1, 'image_edits': [edit]}]})
                output = plan.with_suffix('.pptx')
                result = w.apply(source, plan, output)
                self.assertTrue(result['readback']['passed'])
                out_data = w.entries(output)
                part = w.refs(output)[0].part_name
                obj = w.objects(w.xml(out_data[part]))[ident]
                self.assertEqual(obj.find(f'{{{w.P}}}spPr/{{{w.A}}}effectLst/{{{w.A}}}reflection').get('blurRad'), '100')
                self.assertEqual(obj.find(f'{{{w.P}}}spPr/{{{w.A}}}prstGeom').get('prst'), 'roundRect')
                if mode == 'contain':
                    with Image.open(io.BytesIO(picture_bytes(out_data, part, obj))) as im:
                        self.assertEqual(im.getpixel((0, 0)), (255, 255, 255, 255))
        for variant in ('link', 'tile', 'custGeom'):
            with self.subTest(variant=variant):
                scratch = w.xml(data[slide])
                obj = w.objects(scratch)[ident]
                part_fill = w.blip_fill_node(obj)
                if variant == 'link':
                    part_fill.find(f'{{{w.A}}}blip').set(f'{{{w.R}}}link', 'external')
                elif variant == 'tile':
                    w.X.SubElement(part_fill, f'{{{w.A}}}tile')
                else:
                    w.X.SubElement(obj.find(f'{{{w.P}}}spPr'), f'{{{w.A}}}custGeom')
                with self.assertRaises(ValueError):
                    w.replace_image(data.copy(), slide, scratch,
                                    {'shape_id': ident, '_source_slide': 1, 'path': image.name}, self.folder)

    def test_partial_render_evidence_and_plan_rules(self):
        self.assertEqual(renderer.parse_slide_selection('3,1-2,3', 4), [1, 2, 3])
        for spec in ('', '1,', '3-1', '0', '5'):
            with self.assertRaises(ValueError):
                renderer.parse_slide_selection(spec, 4)
        plan = {'slides': [{'source_slide': 1}, {'source_slide': 2, 'notes': ''}, {'source_slide': 3}]}
        self.assertEqual(renderer.planned_slide_selection(plan, 3, 3), ([2], None))
        self.assertEqual(renderer.planned_slide_selection(plan, 3, 4)[1], 'slide_sequence_changed')
        canvas = {'cx': 100, 'cy': 50}
        image = self.folder / 'slide-002.png'
        Image.new('RGB', (20, 10)).save(image)
        renderer.compare_slide(image, image, self.folder / 'diff.png')
        with Image.open(self.folder / 'diff.png') as comparison:
            self.assertEqual(comparison.size, (40, 42))
        w.write_json(self.folder / 'render-report.json', {'source_sha256': 'test',
                     'canvas_emu': {'width': 100, 'height': 50}, 'slides': 3, 'render_scope': 'partial',
                     'rendered_slides': [2], 'slide_images': {image.name: w.sha(image)}})
        layout.verified_render(self.folder, 'test', canvas, 3, required_pages={2})
        with self.assertRaisesRegex(ValueError, 'full render'):
            layout.verified_render(self.folder, 'test', canvas, 3)
        with self.assertRaisesRegex(ValueError, 'every page'):
            layout.verified_render(self.folder, 'test', canvas, 3, required_pages={2, 3})

    def test_cleanup_and_editable_limit(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        image = Image.effect_noise((1700, 1500), 90).convert('RGB')
        image_path = self.folder / 'oversized.png'
        image.save(image_path)
        slide.shapes.add_picture(str(image_path), 0, 0, Inches(2), Inches(2))
        slide.shapes.add_textbox(Inches(2), 0, Inches(2), Inches(1)).text = '仍可编辑'
        source = self.folder / 'source.pptx'
        deck.save(source)
        data = w.entries(source)
        data['ppt/media/orphan.png'] = image_path.read_bytes()
        w.save_package(source, data)
        cleaned = self.folder / 'gc.pptx'
        self.assertEqual(media_gc.gc_package(source, cleaned)['removed_parts'], ['ppt/media/orphan.png'])
        output = self.folder / 'smaller.pptx'
        report = media_gc.export_delivery(source, output, max_mb=.4)
        self.assertFalse(report['limit_not_met'])
        self.assertTrue(report['optimized_parts'])
        self.assertEqual(Presentation(output).slides[0].shapes[1].text, '仍可编辑')
        self.assertTrue(w.validate(output)['passed'])

    def test_sequential_revisions_and_archive(self):
        source, _ = make_template(self.folder)
        root = self.folder / '_slidefit_project'
        workspace.init(source, root)
        parent = source
        for number, notes in enumerate(('甲', '乙'), 1):
            plan = self.folder / f'plan-{number}.json'
            w.write_json(plan, {'source_sha256': w.sha(parent),
                         'slides': [{'source_slide': 1, 'notes': notes}, {'source_slide': 2}, {'source_slide': 3}]})
            receipt = workspace.revise(root, plan)
            parent = root / 'revisions' / receipt['id'] / 'output.pptx'
        self.assertEqual(len(list((root / 'sources').glob('*.pptx'))), 1)
        output = self.folder / 'delivery.pptx'
        self.assertEqual(workspace.publish(root, output)['revision'], 'r02')
        self.assertEqual(w.sha(output), w.sha(parent))
        old = self.folder / 'old.pdf'
        old.write_bytes(b'archive test')
        result = workspace.archive(self.folder, keep=[output.name, output.with_suffix('.audit.json').name, source.name])
        self.assertTrue(output.is_file())
        self.assertFalse(old.exists())
        self.assertTrue(any(item['name'] == old.name for item in result['moved']))

    def test_static_findings_keep_validation_nonblocking(self):
        deck = Presentation()
        deck.slide_width, deck.slide_height = Inches(12), Inches(7)
        image = self.folder / 'low.png'
        Image.new('RGB', (100, 60)).save(image)
        for index in range(5):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            title = slide.shapes.add_textbox(Inches(1 if index != 3 else 1.7), Inches(.2), Inches(5), Inches(.5))
            title.text_frame.auto_size = MSO_AUTO_SIZE.NONE
            title.text_frame.paragraphs[0].add_run().text = '标题'
            title.text_frame.paragraphs[0].runs[0].font.size = Pt(30)
            if 0 < index < 4:
                for x in (1, 4, 7):
                    slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(5), Inches(2), Inches(1))
            if index == 2:
                box = slide.shapes.add_textbox(Inches(1), Inches(1.1), Inches(3), Inches(.5))
                box.text = '待补充' + '中文换行检查' * 20
                box.text_frame.auto_size = MSO_AUTO_SIZE.NONE
                box.text_frame.word_wrap = True
                slide.shapes.add_picture(str(image), Inches(1), Inches(1.8), Inches(3.2), Inches(3.2))
                slide.notes_slide.notes_text_frame.text = '检查备注' * 100
        path = self.folder / 'audit.pptx'
        deck.save(path)
        structural = w.validate(path)
        self.assertTrue(structural['passed'])
        self.assertIn('potential_text_overflow', {item['kind'] for item in structural['warnings']})
        report = deck_audit.audit(path, .5)
        self.assertTrue({'anchor_drift', 'low_resolution_image', 'aspect_ratio_distortion',
                         'potential_sibling_overlap', 'repeated_card_layout', 'stale_placeholder_text',
                         'speaker_notes_pacing'}.issubset(item['kind'] for item in report['findings']))
        self.assertEqual(len(report['manual_checklist']), 4)


if __name__ == '__main__':
    unittest.main()
