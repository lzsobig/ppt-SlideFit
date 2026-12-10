"""Tests for preflight gate, deterministic auto-polish, and delivery aesthetic gate."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Inches, Pt

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / 'scripts'
sys.path.insert(0, str(SCRIPTS))

import auto_polish
import delivery
import preflight
import workbench as w


def _make_template(path: Path):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank)

    # Box 1: small fixed-size body box (22pt) that can overflow and scale within 18pt body floor
    tb1 = slide.shapes.add_textbox(Inches(0.6), Inches(0.6), Inches(3.0), Inches(0.75))
    tb1.text_frame.auto_size = MSO_AUTO_SIZE.NONE
    tb1.text_frame.word_wrap = True
    p1 = tb1.text_frame.paragraphs[0]
    p1.text = '原占位标题'
    p1.runs[0].font.size = Pt(22)

    # Box 2: tight fixed-size 12pt box at floor (cannot shrink below 12pt)
    tb2 = slide.shapes.add_textbox(Inches(0.6), Inches(1.8), Inches(2.5), Inches(0.45))
    tb2.text_frame.auto_size = MSO_AUTO_SIZE.NONE
    tb2.text_frame.word_wrap = True
    p2 = tb2.text_frame.paragraphs[0]
    p2.text = '小字原占位'
    p2.runs[0].font.size = Pt(12)

    # Box 3: protected box
    tb3 = slide.shapes.add_textbox(Inches(0.6), Inches(2.8), Inches(2.5), Inches(0.5))
    tb3.text_frame.auto_size = MSO_AUTO_SIZE.NONE
    tb3.text_frame.word_wrap = True
    p3 = tb3.text_frame.paragraphs[0]
    p3.text = '受保护文本'
    p3.runs[0].font.size = Pt(20)

    # Picture: wide frame (6x3 inches, ratio 2.0)
    seed_img = path.parent / 'seed.png'
    Image.new('RGB', (400, 200), (40, 80, 140)).save(seed_img)
    slide.shapes.add_picture(str(seed_img), Inches(5.0), Inches(0.8), Inches(6.0), Inches(3.0))

    prs.save(path)
    return {
        'box1': str(tb1.shape_id),
        'box2': str(tb2.shape_id),
        'box3': str(tb3.shape_id),
        'pic': str(slide.shapes[-1].shape_id),
    }


def _make_portrait_white_margin_image(path: Path):
    im = Image.new('RGB', (400, 800), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle((100, 180, 300, 620), fill=(30, 90, 160))
    im.save(path)


class QualityLoopTests(unittest.TestCase):
    def test_preflight_catches_overflow_hygiene_and_image_issues(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = root / 'template.pptx'
            ids = _make_template(tpl)
            bad_img = root / 'portrait_padded.png'
            _make_portrait_white_margin_image(bad_img)

            plan = {
                'source_sha256': w.sha(tpl),
                'slides': [{
                    'source_slide': 1,
                    'replacements': [
                        {'shape_id': ids['box1'], 'text': '图片来源：内部实验拍摄。旧项目名称的这段文字非常长，一定会严重超出文本框高度限制需要拦截。'},
                    ],
                    'image_edits': [
                        {'shape_id': ids['pic'], 'path': bad_img.name, 'fit': 'contain'},
                    ],
                }],
            }
            plan_path = root / 'plan.json'
            w.write_json(plan_path, plan)
            trim_dir = root / 'trimmed'

            report = preflight.run_preflight(
                tpl, plan_path, stale_terms=['旧项目名称'], auto_trim_dir=trim_dir, strict=True
            )
            self.assertFalse(report['passed'])
            kinds = {f['kind'] for f in report['findings']}
            self.assertIn('disallowed_source_caption', kinds)
            self.assertIn('stale_term_hit', kinds)
            self.assertIn('text_overflow_risk', kinds)
            self.assertIn('white_margin_detected', kinds)
            self.assertIn('portrait_in_wide_box', kinds)
            self.assertTrue(report['trimmed_outputs'])
            self.assertTrue(Path(report['trimmed_outputs'][0]['dst']).is_file())

    def test_auto_polish_normalizes_scales_and_respects_floor_and_protected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = root / 'template.pptx'
            ids = _make_template(tpl)

            # Build a filled deck with overflow in box1 (20pt) and box2 (12pt), plus wide spc
            plan = {
                'source_sha256': w.sha(tpl),
                'slides': [{
                    'source_slide': 1,
                    'protected_ids': [ids['box3']],
                    'replacements': [
                        {'shape_id': ids['box1'], 'text': '这是一段略微超出三英寸框高的二十磅正文需要适度缩放以贴合框体'},
                        {'shape_id': ids['box2'], 'text': '这是一段已经处于十二磅底线且依然超出的文字必须报人工重写而不能继续缩字'},
                        {'shape_id': ids['box3'], 'text': '受保护对象即使很长也不会被自动缩放或修改'},
                    ],
                }],
            }
            plan_path = root / 'plan.json'
            w.write_json(plan_path, plan)
            filled = root / 'filled.pptx'
            w.apply(tpl, plan_path, filled)

            # Inject wide spc="300" on box1 to verify tighten_wide_spacing
            data = w.entries(filled)
            part = w.refs(filled)[0].part_name
            slide_xml = w.xml(data[part])
            box1_node = w.objects(slide_xml)[ids['box1']]
            for rPr in box1_node.xpath('.//a:rPr|.//a:defRPr', namespaces=w.NS):
                rPr.set('spc', '300')
            data[part] = w.dump_xml(slide_xml)
            spaced = root / 'spaced.pptx'
            w.publish_package(spaced, data)

            polished = root / 'polished.pptx'
            res = auto_polish.auto_polish(spaced, polished, plan_path=plan_path, min_body_pt=12.0)
            self.assertTrue(res['passed'])
            self.assertTrue((polished.with_suffix('.polish.json')).is_file())

            act_kinds = {(a['shape_id'], a['action']) for a in res['actions']}
            self.assertIn((ids['box1'], 'normalize_cjk'), act_kinds)
            self.assertIn((ids['box1'], 'tighten_wide_spacing'), act_kinds)
            self.assertIn((ids['box1'], 'scale_overflow_text'), act_kinds)
            self.assertNotIn(ids['box3'], {a['shape_id'] for a in res['actions']})
            self.assertIn(ids['box2'], {s['shape_id'] for s in res['skipped_manual_required']})

            # Verify spc="0" and eaLnBrk="1" on box1
            p_xml = w.xml(w.entries(polished)[part])
            p_box1 = w.objects(p_xml)[ids['box1']]
            self.assertEqual(p_box1.xpath('.//a:pPr/@eaLnBrk', namespaces=w.NS)[0], '1')
            self.assertEqual(p_box1.xpath('.//a:rPr/@spc', namespaces=w.NS)[0], '0')

    def test_delivery_embeds_deck_audit_and_aesthetic_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = root / 'template.pptx'
            ids = _make_template(tpl)
            plan = {
                'source_sha256': w.sha(tpl),
                'slides': [{
                    'source_slide': 1,
                    'replacements': [
                        {'shape_id': ids['box1'], 'text': '这是一段故意写得很长以触发静态溢出审计的二十磅正文内容测试门禁拦截效果'},
                    ],
                }],
            }
            plan_path = root / 'plan.json'
            w.write_json(plan_path, plan)
            filled = root / 'filled.pptx'
            w.apply(tpl, plan_path, filled)

            out_dir = root / 'delivery_gate'
            report = delivery.assess(filled, tpl, plan_path, out_dir, check_only=True, aesthetic_gate=True)
            self.assertIsNotNone(report['deck_audit'])
            self.assertEqual(report['stages'].get('aesthetic_audit'), 'fail')
            self.assertFalse(report['passed'])

    def test_cli_preflight_and_auto_polish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = root / 'template.pptx'
            ids = _make_template(tpl)
            plan_path = root / 'plan.json'
            w.write_json(plan_path, {
                'source_sha256': w.sha(tpl),
                'slides': [{
                    'source_slide': 1,
                    'replacements': [{'shape_id': ids['box1'], 'text': '正常短标题'}],
                }],
            })
            pre_json = root / 'pre.json'
            c1 = subprocess.run(
                [sys.executable, str(SCRIPTS / 'workbench.py'), 'preflight', str(tpl), str(plan_path), '-o', str(pre_json)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(c1.returncode, 0, c1.stderr)
            self.assertTrue(json.loads(pre_json.read_text(encoding='utf-8'))['passed'])

            filled = root / 'filled.pptx'
            w.apply(tpl, plan_path, filled)
            polished = root / 'polished.pptx'
            c2 = subprocess.run(
                [sys.executable, str(SCRIPTS / 'workbench.py'), 'auto-polish', str(filled), '-o', str(polished)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(c2.returncode, 0, c2.stderr)
            self.assertTrue(polished.is_file())


if __name__ == '__main__':
    unittest.main()
