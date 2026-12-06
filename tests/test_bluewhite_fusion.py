"""Tests for MIT-adapted bluewhite-ppt-skills tools, East Asian line-break typography, and decoupled research_deck."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

from docx import Document
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import notes_docx
import omml
import trim_margins
import typography
import workbench as w
from research_deck.dense_deck import build_deck


class BluewhiteFusionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_four_column_headings_have_two_renderable_lines(self):
        content = {'title':'阶段方法', 'slides': [{'style':'info', 'title':'方法', 'layout':'info_four',
                   'regions':{key:{'head':'阶段一：拓扑与分池抽样', 'items':[]} for key in 'abcd'}}]}
        source = self.root / 'four.json'
        source.write_text(json.dumps(content), encoding='utf-8')
        out = self.root / 'four.pptx'
        build_deck(source, out)
        heads = [s for s in Presentation(out).slides[0].shapes if s.name == '小标题']
        self.assertEqual(4, len(heads))
        for head in heads:
            self.assertGreaterEqual(head.height.pt - head.text_frame.margin_top.pt -
                                    head.text_frame.margin_bottom.pt, 53.7)

    def test_trim_margins_removes_white_padding_and_keeps_content(self):
        raw = self.root / 'raw.png'
        im = Image.new('RGB', (400, 300), 'white')
        draw = ImageDraw.Draw(im)
        draw.rectangle((100, 80, 300, 220), outline='navy', width=3)
        im.save(raw)
        out_dir = self.root / 'trimmed'
        rec = trim_margins.trim(raw, out_dir, thresh=10, pad_ratio=0.015, max_w=None, quality=93, dry=False)
        self.assertLess(rec['kept_ratio'], 0.45)
        self.assertTrue((out_dir / 'raw.png').is_file())
        with Image.open(out_dir / 'raw.png') as cropped:
            self.assertLess(cropped.width, 260)
            self.assertLess(cropped.height, 200)

    def test_omml_converts_latex_fraction_and_subscript(self):
        def rpr_factory(italic=False):
            el = w.X.Element(f'{{{w.A}}}rPr', sz='1600')
            if italic:
                el.set('i', '1')
            return el
        math_el, linear = omml.to_omml(r'\frac{F_{4}}{F_{2}} \le 1.05', rpr_factory)
        self.assertIn('oMath', math_el.tag)
        self.assertIn('F₄/F₂', linear)
        self.assertTrue(len(list(math_el)) >= 2)
        plain_el, plain_text = omml.plain_omml(r'F_{4} \approx 3.48\%', rpr_factory)
        self.assertIn('oMath', plain_el.tag)
        self.assertIn('3.48', plain_text)

    def test_typography_sets_ea_line_break_and_apply_subscripts(self):
        src = self.root / 'sample.pptx'
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1.5))
        box.text_frame.paragraphs[0].add_run().text = '内柱 F3、F4 与 CODMn 指标，边柱对照。'
        prs.save(src)

        plan_path = self.root / 'typo.json'
        shape_id = str(box.shape_id)
        plan_path.write_text(json.dumps({
            'source_sha256': w.sha(src),
            'shapes': [{
                'slide': 1,
                'shape_id': shape_id,
                'align': 'l',
                'latin_font': 'Times New Roman',
                'ea_font': '微软雅黑',
                'cs_font': 'Times New Roman',
            }],
        }), encoding='utf-8')
        styled = self.root / 'styled.pptx'
        typography.apply(src, plan_path, styled)

        slide_ref = w.refs(styled)[0]
        with zipfile.ZipFile(styled) as zf:
            root = w.xml(zf.read(slide_ref.part_name))
        ppr = root.xpath('.//a:pPr', namespaces=w.NS)[0]
        self.assertEqual(ppr.get('eaLnBrk'), '1')
        self.assertEqual(ppr.get('hangingPunct'), '1')
        self.assertEqual(ppr.get('algn'), 'l')

        sub_out = self.root / 'sub.pptx'
        res = typography.apply_subscripts(styled, [('F3', 'F', '3'), ('F4', 'F', '4'), ('CODMn', 'CODM', 'n')], sub_out)
        self.assertEqual(res['replacements'], 3)
        with zipfile.ZipFile(sub_out) as zf:
            sub_root = w.xml(zf.read(slide_ref.part_name))
        baselines = [el.get('baseline') for el in sub_root.xpath('.//a:rPr[@baseline]', namespaces=w.NS)]
        self.assertEqual(baselines.count('-25000'), 3)

    def test_research_deck_builds_clean_pptx_and_exports_notes_docx(self):
        fig = self.root / 'fig.png'
        Image.new('RGB', (480, 320), (30, 80, 140)).save(fig)
        content_json = self.root / 'content.json'
        content_json.write_text(json.dumps({
            'title': '测试高密度科研汇报',
            'meta': {'institution': '测试课题组', 'author': '测试作者', 'date': '2026-12'},
            'slides': [
                {
                    'type': 'cover',
                    'title': '测试高密度科研汇报',
                    'subtitle': '无第三方校徽直出验证',
                    'notes': '各位老师好，今天汇报测试高密度科研结果。',
                },
                {
                    'style': 'info',
                    'title': '1.1 关键实验结果解读',
                    'page_type': 'P04',
                    'lead': {'text': '方法在 100 组小样本下误差降至 3.48%', 'highlights': ['3.48%']},
                    'layout': 'info_big',
                    'regions': {
                        'main': {'items': [{'type': 'figure', 'file': str(fig), 'caption': '图 1 测试曲线', 'role': 'big'}]},
                        'side': {'items': [
                            {'type': 'section', 'head': '主要发现', 'items': ['误差降至 3.48%', '收敛稳定']},
                            {'type': 'section', 'head': '研究意义', 'items': ['减少试验成本']},
                        ]},
                    },
                    'summary': {'text': '结论：小样本分段预测显著降低误差', 'highlights': ['显著降低误差']},
                    'notes': '这一页展示主要发现，100 组样本下误差降低到百分之三点四八。',
                },
            ],
        }, ensure_ascii=False), encoding='utf-8')
        out_pptx = self.root / 'out.pptx'
        res = build_deck(content_json, out_pptx)
        self.assertTrue(res['passed'])
        self.assertEqual(res['slides'], 2)
        val = w.validate(out_pptx)
        self.assertTrue(val['passed'])

        out_docx = self.root / 'notes.docx'
        summary = notes_docx.export_notes(out_pptx, out_docx, rate=240)
        self.assertEqual(summary['slides'], 2)
        doc = Document(out_docx)
        full_text = '\n'.join(p.text for p in doc.paragraphs)
        self.assertIn('第 2 页', full_text)
        self.assertIn('误差降低到百分之三点四八', full_text)

    def test_no_xmu_assets_in_research_deck_package(self):
        pkg_root = Path(__file__).resolve().parents[1] / 'scripts' / 'research_deck'
        files = [p.name.lower() for p in pkg_root.rglob('*') if p.is_file()]
        self.assertFalse(any('xmu' in name for name in files))


if __name__ == '__main__':
    unittest.main()
