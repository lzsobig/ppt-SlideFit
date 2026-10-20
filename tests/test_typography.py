"""Regression checks for semantic typography and DrawingML element ordering."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import typography as t


class TypographyTests(unittest.TestCase):
    def test_font_only_preserves_semantic_attributes(self):
        prop = t.w.xml(f'<a:rPr xmlns:a="{t.w.A}" b="1" i="1" baseline="30000" spc="50"><a:latin typeface="Missing"/><a:extLst/></a:rPr>'.encode())
        t.format_properties(prop, {'font': '微软雅黑'})
        self.assertEqual(dict(prop.attrib), {'b': '1', 'i': '1', 'baseline': '30000', 'spc': '50'})
        self.assertEqual([t.w.X.QName(v).localname for v in prop], ['latin', 'ea', 'cs', 'extLst'])
        self.assertTrue(all(prop.find(f'{{{t.w.A}}}{tag}').get('typeface') == '微软雅黑' for tag in ('latin', 'ea', 'cs')))

    def test_body_and_paragraph_order_and_content(self):
        shape = t.w.xml(f'''<p:sp xmlns:p="{t.w.P}" xmlns:a="{t.w.A}"><p:txBody>
        <a:bodyPr><a:flatTx/><a:extLst/></a:bodyPr><a:lstStyle/>
        <a:p><a:pPr><a:tabLst/><a:extLst/></a:pPr><a:r><a:t>保留文字</a:t></a:r></a:p>
        <a:p><a:endParaRPr/></a:p></p:txBody></p:sp>'''.encode())
        t.style_shape(shape, {'font': '微软雅黑', 'align': 'ctr', 'valign': 'ctr', 'fixed_box': True,
                              'remove_bullets': True, 'remove_empty_paragraphs': True})
        body = shape.find('p:txBody', t.w.NS)
        self.assertEqual([t.w.X.QName(v).localname for v in body[0]], ['noAutofit', 'flatTx', 'extLst'])
        para = body.find(f'{{{t.w.A}}}p')
        self.assertEqual([t.w.X.QName(v).localname for v in para[0]], ['buNone', 'tabLst', 'defRPr', 'extLst'])
        self.assertEqual(shape.xpath('.//a:t/text()', namespaces=t.w.NS), ['保留文字'])
        self.assertEqual(len(body.findall(f'{{{t.w.A}}}p')), 1)

    def test_empty_text_body_retains_required_paragraph(self):
        shape = t.w.xml(f'<p:sp xmlns:p="{t.w.P}" xmlns:a="{t.w.A}"><p:txBody><a:bodyPr/><a:lstStyle/><a:p/><a:p/></p:txBody></p:sp>'.encode())
        t.style_shape(shape, {'font': '微软雅黑', 'remove_empty_paragraphs': True})
        self.assertEqual(len(shape.xpath('./p:txBody/a:p', namespaces=t.w.NS)), 1)


if __name__ == '__main__':
    unittest.main()
