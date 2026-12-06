"""Unknown decks can supply their own evidence-bound page inventory."""
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

from test_workbench import make_template
import media_assets
import deck_audit
import delivery
import page_selection
import recommend
import storyboard
import template_portrait as portrait
import workbench as w
from layout import relationship_target


def textbox(slide, text, x, y, width, height=0.4, size=16):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height))
    run = shape.text_frame.paragraphs[0].add_run()
    run.text = text
    run.font.size = Pt(size)
    return shape


class TemplatePortraitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def make_deck(self):
        badge = self.root / 'badge.png'
        figure = self.root / 'figure.png'
        Image.new('RGB', (60, 60), 'purple').save(badge)
        Image.new('RGB', (120, 60), 'blue').save(figure)
        source = self.root / 'unknown.pptx'
        presentation = Presentation()
        cover = presentation.slides.add_slide(presentation.slide_layouts[6])
        textbox(cover, '研究工作汇报', 2, 2, 6, size=36)
        for active in (0, 1, 2):
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            textbox(slide, '可编辑研究标题和关键数据', 2.1, .45, 6, size=30)
            for index, label in enumerate(('主要问题', '实验结果', '应用范围')):
                nav = textbox(slide, label, .25, 1.4 + index * .6, 1.6)
                if index == active:
                    nav.fill.solid()
                    nav.fill.fore_color.rgb = RGBColor.from_string('245DAC')
                defaults = w.X.SubElement(nav._element.find('p:txBody/a:lstStyle', w.NS), f'{{{w.A}}}lvl1pPr')
                props = w.X.SubElement(defaults, f'{{{w.A}}}defRPr', b=str(int(index == active)))
                fill = w.X.SubElement(props, f'{{{w.A}}}solidFill')
                w.X.SubElement(fill, f'{{{w.A}}}srgbClr', val='FFFFFF' if index == active else '202830')
            slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1.85), Inches(1.4 + active * .6), Inches(.08), Inches(.4))
            textbox(slide, '多个理由可用于正文解释与比较', 6.4, 2.1, 3.1, 2)
            slide.shapes.add_picture(str(figure), Inches(2.1), Inches(2), Inches(4), Inches(2))
            image = slide.shapes.add_picture(str(badge), Inches(.35), Inches(6.2), Inches(.6), Inches(.6))
            image.name = '校徽'
            group = slide.shapes.add_group_shape()
            group.name = '矢量院徽'
            group.shapes.add_shape(MSO_SHAPE.OVAL, Inches(8.9), Inches(.2), Inches(.7), Inches(.7))
            group.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(9.05), Inches(.35), Inches(.4), Inches(.4))
        closing = presentation.slides.add_slide(presentation.slide_layouts[6])
        textbox(closing, '汇报完毕，恳请批评指正', 1.5, 3, 7, size=34)
        presentation.save(source)
        return source, figure

    def test_unregistered_portrait_excludes_navigation_and_brand_from_fit(self):
        source, figure = self.make_deck()
        result = portrait.inspect(source)
        self.assertEqual([page['role'] for page in result['pages']], ['cover', 'content', 'content', 'content', 'ending'])
        content = result['pages'][1:4]
        self.assertEqual([page['navigation']['active_index'] for page in content], [0, 1, 2])
        self.assertTrue(all(page['navigation']['indicator_shape_id'] for page in content))
        self.assertEqual({group['kind'] for group in result['brand_groups']}, {'picture', 'vector_group'})
        for page in content:
            self.assertEqual(page['main_image']['aspect_ratio'], 2)
            self.assertEqual(len(page['pictures']), 1)
            self.assertEqual(len(page['text_capacity']), 2)
            self.assertFalse(page['reviewed'])
        catalog = self.root / 'assets' / 'index.json'
        media_assets.extract([figure], catalog)
        brief = self.root / 'brief.json'
        w.write_json(brief, {'messages': [dict(id='result', kind='image-text', title='实验结果', images=1, source='本地材料'),
                                         dict(id='end', kind='section', title='谢谢', role='closing', source='本地材料')]})
        inventory = self.root / 'portrait.json'
        w.write_json(inventory, result)
        shortlist = recommend.recommend(inventory, brief)
        self.assertEqual(shortlist['matches'][0]['primary_candidates'][0]['capacity']['pictures'], 1)
        self.assertEqual(shortlist['matches'][1]['primary_candidates'][0]['source_slide'], 5)
        draft = storyboard.draft(inventory, brief, catalog, self.root / 'draft.json', library=self.root / 'not-a-registry')
        self.assertEqual(draft['pages'][0]['candidates'][0]['inferred_page_role'], 'content')
        self.assertFalse(draft['pages'][0]['reviewed'])

    def test_master_spacing_bold_variable_font_and_extension_findings(self):
        source, ids = make_template(self.root)
        package = w.entries(source)
        part = w.refs(source)[0].part_name
        layout = relationship_target(package, part, 'slideLayout')
        master = relationship_target(package, layout, 'slideMaster')
        root = w.xml(package[master])
        for style in root.xpath('./p:txStyles/*/a:lvl1pPr/a:defRPr', namespaces=w.NS):
            style.set('spc', '180')
        package[master] = w.dump_xml(root)
        root = w.xml(package[part]); title = w.objects(root)[ids['title']]
        properties = title.xpath('.//a:rPr', namespaces=w.NS)[0]
        properties.set('b', '1')
        font = properties.find('a:latin', w.NS)
        if font is None:
            font = w.X.SubElement(properties, f'{{{w.A}}}latin')
        font.set('typeface', 'Example-VF.ttf')
        frame = title.find('p:spPr', w.NS)
        extension = w.X.SubElement(w.X.SubElement(frame, f'{{{w.A}}}extLst'), f'{{{w.A}}}ext', uri='example')
        w.X.SubElement(extension, '{urn:example}shapeRepresentation')
        package[part] = w.dump_xml(root)
        edited = self.root / 'traps.pptx'
        w.save_package(edited, package)
        warnings = portrait.inspect(edited)['pages'][0]['findings']
        self.assertTrue(any(item['kind'] == 'wide_letter_spacing' and item['source'] == master for item in warnings))
        self.assertTrue(any(item['kind'] == 'variable_font_bold' and item['shape_id'] == ids['title'] for item in warnings))
        self.assertTrue(any(item.get('extension') == 'shapeRepresentation' for item in warnings))

    def test_apply_normalizes_navigation_and_logos_and_keeps_editable_text(self):
        source, brand = self.make_deck()
        inventory = portrait.inspect(source)
        final = self.root / 'normalized.pptx'
        plan = self.root / 'fill.json'
        original = w.sha(source)
        labels = ['研究背景', '实验发现', '工程应用']
        items = [dict(source_slide=number) for number in range(1, 6)]
        w.write_json(plan, dict(source_sha256=original, slides=items, consistency={
            'navigation': {'labels': labels, 'active_by_slide': [None, 2, 0, 1, None]},
            'brand': [dict(fingerprint=group['fingerprint'], image=brand.name, image_sha256=w.sha(brand))
                      for group in inventory['brand_groups']],
            'typography': dict(latin_font='Times New Roman', ea_font='Microsoft YaHei')}))
        receipt = w.apply(source, plan, final)
        self.assertTrue(w.validate(final)['passed'])
        self.assertEqual(w.sha(source), original)
        audit = w.read_json(final.with_suffix('.audit.json'))
        readback = audit['readback'] if 'readback' in audit else receipt.get('readback', {})
        if not readback:
            from native_review import readback as verify
            readback = verify(final, w.read_json(plan), source, plan_dir=plan.parent)
        self.assertTrue(readback['passed'], repr(readback))
        self.assertEqual(sum(item['reason'] == 'planned_brand_replacement' for item in readback['object_audit']), 6)
        pages = portrait.inspect(final)['pages'][1:4]
        self.assertEqual([page['navigation']['active_index'] for page in pages], [2, 0, 1])
        self.assertTrue(all(page['navigation']['labels'] == labels for page in pages))
        self.assertEqual([page['navigation']['indicator_shape_id'] for page in pages],
                         [page['navigation']['indicator_shape_id'] for page in inventory['pages'][1:4]])
        package = w.entries(final)
        for ref, base, page, active in zip(w.refs(final)[1:4], inventory['pages'][1:4], pages, (2, 0, 1)):
            root = w.xml(package[ref.part_name]); nodes = w.objects(root)
            for item in base['brand_candidates']:
                self.assertEqual(w.X.QName(nodes[item['shape_id']]).localname, 'pic')
            self.assertIn('可编辑研究标题和关键数据', root.xpath('//a:t/text()', namespaces=w.NS))
            self.assertTrue(root.xpath('//a:rPr/a:latin[@typeface="Times New Roman"]', namespaces=w.NS))
            self.assertTrue(root.xpath('//a:rPr/a:ea[@typeface="Microsoft YaHei"]', namespaces=w.NS))
            for index, slot in enumerate(page['navigation']['slots']):
                rgba = nodes[slot['shape_id']].xpath('./p:txBody/a:p/a:r/a:rPr/a:solidFill/a:srgbClr/@val', namespaces=w.NS)
                self.assertEqual(rgba, ['FFFFFF' if index == active else '202830'] if index in (active, base['navigation']['active_index']) else [])

    def test_recognizes_topbar_without_mistaking_a_body_title_for_navigation(self):
        source = self.root / 'topbar.pptx'
        presentation = Presentation()
        for active in range(3):
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            for index, label in enumerate(('研究问题', '研究模型', '实验观察')):
                nav = textbox(slide, label, 2.6 + index * 2, .4, 1.7)
                if index == active:
                    nav.fill.solid()
                    nav.fill.fore_color.rgb = RGBColor.from_string('245DAC')
            textbox(slide, '真正的实证页标题', 2.5, 1.4, 6, size=30)
        presentation.save(source)
        pages = portrait.inspect(source)['pages']
        self.assertEqual([page['navigation']['kind'] for page in pages], ['topbar'] * 3)
        self.assertEqual([page['navigation']['active_index'] for page in pages], [0, 1, 2])
        self.assertTrue(all(len(page['navigation']['slots']) == 3 for page in pages))

    def test_academic_gate_reports_residue_but_normal_attribution_is_safe(self):
        source, figure = self.make_deck()
        deck = Presentation(source)
        second, third = deck.slides[1], deck.slides[2]
        second.shapes[2].text_frame.paragraphs[0].runs[0].text = '数据发现'
        textbox(second, '来源：稿件 §4.1', 6.5, 5.7, 3)
        textbox(second, '输入标题文字', 6.5, 6.2, 3)
        textbox(third, '图片来源：中国邮政；100 组误差下降 3.48%', 6.3, 5.3, 3)
        for slide in (second, third):
            slide.shapes.add_picture(str(figure), Inches(2.1), Inches(4), Inches(4), Inches(2))
        draft = self.root / 'academic.pptx'
        deck.save(draft)
        items = [dict(source_slide=i, role='result') for i in range(1, 6)]
        findings = deck_audit.academic_findings(draft, profile='research', slides=items)
        pairs = {(row['kind'], row['slide']) for row in findings}
        self.assertIn(('academic_internal_note', 2), pairs)
        self.assertIn(('academic_placeholder', 2), pairs)
        self.assertIn(('consecutive_navigation_mismatch', 3), pairs)
        self.assertIn(('two_large_figures_without_quantitative_reading', 2), pairs)
        self.assertNotIn(('two_large_figures_without_quantitative_reading', 3), pairs)
        self.assertFalse(any(row['severity'] == 'error' and row['slide'] == 3 for row in findings))
        self.assertFalse(any(row['severity'] == 'error' for row in deck_audit.academic_findings(draft)))
        plan = self.root / 'academic-fill.json'
        w.write_json(plan, dict(source_sha256=w.sha(draft), profile='research', slides=[dict(source_slide=i) for i in range(1, 6)]))
        report = delivery.assess(draft, draft, plan, self.root / 'delivery', check_only=True)
        self.assertEqual(report['stages']['academic_hygiene'], 'fail')
        self.assertFalse(report['passed'])

    def test_storyboard_binds_reusable_consecutive_narrative_arcs(self):
        source, asset = self.make_deck()
        inventory = self.root / 'portrait.json'; w.write_json(inventory, portrait.inspect(source))
        catalog = self.root / 'assets' / 'index.json'; media_assets.extract([asset], catalog)
        brief = self.root / 'arc-brief.json'
        ids = ['gain', 'cause', 'limit', 'person', 'data', 'meaning']
        content = {'messages': [dict(id=ident, kind='points', title=ident, source='本地材料') for ident in ids],
                   'narrative_arcs': [{'type': 'research', 'messages': ids[:3]}, {'type': 'general', 'messages': ids[3:]}]}
        w.write_json(brief, content)
        draft = storyboard.draft(inventory, brief, catalog, self.root / 'arc-board.json', plan_global=True,
                                 library=self.root / 'not-a-registry')
        arcs = draft['narrative_arcs']
        self.assertEqual(arcs, draft['outline_proposal']['narrative_arcs'])
        self.assertEqual([step['stage'] for step in arcs[0]['steps']], ['improvement', 'mechanism', 'boundary'])
        self.assertEqual([step['stage'] for step in arcs[1]['steps']], ['scene', 'evidence', 'implication'])
        with self.assertRaisesRegex(ValueError, 'consecutive'):
            page_selection.narrative_arcs(content, [ids[0], ids[2], ids[1], *ids[3:]])
