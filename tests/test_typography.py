"""Regression checks for semantic typography and DrawingML element ordering."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import typography as t


class TypographyTests(unittest.TestCase):
    def scaled_shape(self):
        return t.w.xml(f'''<p:sp xmlns:p="{t.w.P}" xmlns:a="{t.w.A}"><p:txBody>
        <a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr sz="3000" b="1"><a:ea typeface="A"/></a:rPr><a:t>重点</a:t></a:r>
        <a:r><a:rPr sz="2400"><a:ea typeface="B"/></a:rPr><a:t>正文</a:t></a:r></a:p></p:txBody></p:sp>'''.encode())

    def test_proportional_scale_preserves_font_pairing(self):
        shape = self.scaled_shape()
        t.style_shape(shape, {'scale': .9, 'role': 'body'})
        runs = shape.xpath('./p:txBody/a:p/a:r/a:rPr', namespaces=t.w.NS)
        self.assertEqual([r.get('sz') for r in runs], ['2700', '2160'])
        self.assertEqual([r.find(f'{{{t.w.A}}}ea').get('typeface') for r in runs], ['A', 'B'])
        self.assertEqual(runs[0].get('b'), '1')
        self.assertTrue(shape.xpath('./p:txBody/a:bodyPr/a:noAutofit', namespaces=t.w.NS))

    def test_tiny_text_and_large_scale_are_rejected(self):
        for rule in ({'scale': .5, 'role': 'body'}, {'scale': .85, 'role': 'title'},
                     {'scale': .9, 'role': 'body', 'minimum_size_pt': 10},
                     {'scale': .9}, {'scale': .9, 'role': 'body', 'size': 20}):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                t.style_shape(self.scaled_shape(), rule)

    def test_unresolved_size_is_not_guessed_for_scaling(self):
        shape = self.scaled_shape()
        shape.xpath('./p:txBody/a:p/a:r/a:rPr', namespaces=t.w.NS)[1].attrib.pop('sz')
        with self.assertRaises(ValueError):
            t.style_shape(shape, {'scale': .9, 'role': 'body'})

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
