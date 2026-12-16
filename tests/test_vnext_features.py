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

    def test_solid_group_fill_and_line_are_resolved_from_the_imported_group(self):
        import import_objects as importer

        source, _ = make_template(self.folder)
        package = w.entries(source)
        part = w.refs(source)[0].part_name
        group = w.xml(f"""<p:grpSp xmlns:p="{w.P}" xmlns:a="{w.A}">
          <p:grpSpPr><a:solidFill><a:srgbClr val="029676"/></a:solidFill></p:grpSpPr>
          <p:sp><p:spPr><a:grpFill/><a:ln w="28575">
            <a:solidFill><a:schemeClr val="bg1"/></a:solidFill>
          </a:ln></p:spPr><p:style>
            <a:lnRef idx="2"><a:schemeClr val="accent1"/></a:lnRef>
            <a:fillRef idx="1"><a:schemeClr val="accent1"/></a:fillRef>
          </p:style></p:sp>
        </p:grpSp>""".encode())
        importer.materialize_styles(package, part, group, {})
        importer.explicit_native_component(package, package, group)
        props = group.find('p:sp/p:spPr', w.NS)
        self.assertEqual(len(props.findall('a:ln', w.NS)), 1)
        self.assertEqual(props.find('a:ln', w.NS).get('w'), '28575')
        self.assertEqual(props.find('a:ln/a:solidFill/a:srgbClr', w.NS).get('val'), 'FFFFFF')
        self.assertIsNone(props.find('a:noFill', w.NS))
        self.assertIsNotNone(props.find('a:grpFill', w.NS))
        with self.assertRaisesRegex(ValueError, 'parent'):
            importer.explicit_native_component(package, package, group.find('p:sp', w.NS))
        group.remove(group.find('p:grpSpPr', w.NS))
        with self.assertRaisesRegex(ValueError, 'parent'):
            importer.explicit_native_component(package, package, group)

    def test_unsupported_partial_stroke_stays_blocked(self):
        import import_objects as importer

        theme = w.xml(f'<a:ln xmlns:a="{w.A}"><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln>'.encode())
        for attributes in ('<a:ln w="9525"><a:custDash/></a:ln>', '<a:ln><a:solidFill/></a:ln>'):
            local = w.xml(f'<a:wrapper xmlns:a="{w.A}">{attributes}</a:wrapper>'.encode())[0]
            with self.assertRaisesRegex(ValueError, 'Partially inherited'):
                importer.merge_solid_outline(theme, local)

    def test_import_native_table_and_replace_target_without_node(self):
        from unittest.mock import patch

        from import_objects import import_objects

        target, donor = self.folder / 'base.pptx', self.folder / 'donor.pptx'
        for path in (target, donor):
            deck = Presentation()
            page = deck.slides.add_slide(deck.slide_layouts[6])
            page.shapes.add_textbox(Inches(1), Inches(.5), Inches(6), Inches(.6)).text = 'Keep title'
            frame = page.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(2))
            for row in frame.table.rows:
                for cell in row.cells:
                    cell.text = 'Old example'
            deck.slides.add_slide(deck.slide_layouts[6])
            deck.save(path)
        values = [['区间方法', '覆盖率'], ['混合尺度', '95.0%']]
        edits = [{'row': r, 'col': c, 'text': value} for r, row in enumerate(values) for c, value in enumerate(row)]
        item = dict(from_pptx=donor.name, source_sha256=w.sha(donor), source_slide=1,
                    shape_id=str(frame.shape_id), destination_slide=1, protect_shape_ids=['2'],
                    position_emu=dict(x=int(Inches(1)), y=int(Inches(2))), remove_shapes=[str(frame.shape_id)],
                    table=dict(cells=edits, column_widths_emu=[int(Inches(3)), int(Inches(2))]))
        plan = self.folder / 'table-import.json'
        w.write_json(plan, dict(source_sha256=w.sha(target), imports=[item]))
        output = self.folder / 'result.pptx'
        with patch('import_objects.stage_object', side_effect=AssertionError('Native table must bypass Node')):
            result = import_objects(target, plan, output)
        self.assertTrue(result['validation']['passed'])
        receipt, = result['imports']
        self.assertEqual(receipt['kind'], 'table')
        self.assertEqual(receipt['removed_shape_ids'], [str(frame.shape_id)])
        result_page = Presentation(output).slides[0]
        title, new_table = result_page.shapes
        self.assertEqual(title.text, 'Keep title')
        self.assertTrue(new_table.has_table)
        self.assertEqual(new_table.width, Inches(5))
        self.assertEqual([[cell.text for cell in row.cells] for row in new_table.table.rows], values)
        before, after = w.entries(target), w.entries(output)
        self.assertEqual([name for name in before if before[name] != after[name]], [w.refs(target)[0].part_name])
        for bad in (dict(table={'cells': edits[:2]}), dict(remove_shapes=['2']), dict(source_sha256='stale')):
            with self.subTest(bad=bad):
                w.write_json(plan, dict(source_sha256=w.sha(target), imports=[dict(item, **bad)]))
                rejected = self.folder / 'rejected.pptx'
                with self.assertRaises(ValueError):
                    import_objects(target, plan, rejected)
                self.assertFalse(rejected.exists())

    def test_native_table_catalog_shows_editable_grid(self):
        import components
        import registry

        donor = self.folder / 'table-donor.pptx'
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        frame = slide.shapes.add_table(2, 3, Inches(1), Inches(1), Inches(6), Inches(2))
        deck.save(donor)
        catalog = components.build(donor, self.folder / 'component-catalog.json')
        record, = registry.compile_registry(catalog)['components']
        self.assertEqual(record['shape_id'], str(frame.shape_id))
        self.assertEqual(record['table_grid'], [2, 3])
        self.assertTrue(record['usable'])
        self.assertFalse(record['reviewed'])

    def test_cross_theme_table_ignores_conflicting_target_style_with_explicit_cells(self):
        from native_table import NO_STYLE_NO_GRID, freeze_style_id, table_element

        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        frame = slide.shapes.add_table(1, 1, Inches(1), Inches(1), Inches(6), Inches(2))
        donor = self.folder / 'native-table.pptx'
        deck.save(donor)
        package = w.entries(donor)
        root = w.xml(package[w.refs(donor)[0].part_name])
        table = table_element(w.objects(root)[str(frame.shape_id)])
        style_id = table.findtext('a:tblPr/a:tableStyleId', namespaces=w.NS)
        target_style_list = w.xml(package['ppt/tableStyles.xml'])
        w.X.SubElement(target_style_list, f'{{{w.A}}}tblStyle', styleId=style_id, styleName='Different target style')
        target = {**package, 'ppt/tableStyles.xml': w.dump_xml(target_style_list)}
        with self.assertRaisesRegex(ValueError, 'differs in the target'):
            freeze_style_id(table, target, package)
        with self.assertRaisesRegex(ValueError, 'explicit fills and four borders'):
            freeze_style_id(table, target, package, explicit_native=True)
        cell = table.find('a:tr/a:tc/a:tcPr', w.NS)
        for side in ('L', 'R', 'T', 'B'):
            border = w.X.SubElement(cell, f'{{{w.A}}}ln{side}')
            w.X.SubElement(border, f'{{{w.A}}}noFill')
        fill = w.X.SubElement(cell, f'{{{w.A}}}solidFill')
        w.X.SubElement(fill, f'{{{w.A}}}srgbClr', val='1A2B3C')
        freeze_style_id(table, target, package, explicit_native=True)
        self.assertEqual(table.findtext('a:tblPr/a:tableStyleId', namespaces=w.NS), NO_STYLE_NO_GRID)
        self.assertEqual(cell.find('a:solidFill/a:srgbClr', w.NS).get('val'), '1A2B3C')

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
