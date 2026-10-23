"""Cover title insertion preserves everything except explicitly selected native title objects."""
import io
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw
from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cover_art as art


class CoverArtTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        deck = Presentation(); slide = deck.slides.add_slide(deck.slide_layouts[6])
        title = slide.shapes.add_textbox(100000, 100000, 3000000, 1000000); title.text = 'Original title'
        other = slide.shapes.add_textbox(100000, 2200000, 3000000, 1000000); other.text = 'Keep this subtitle'
        self.title, self.other = str(title.shape_id), str(other.shape_id)
        self.source = self.root / 'source.pptx'; deck.save(self.source)
        self.asset = self.root / 'title.png'
        image = Image.new('RGBA', (400, 100)); ImageDraw.Draw(image).rectangle((10, 10, 390, 90), fill='silver'); image.save(self.asset)
        self.plan_path = self.root / 'plan.json'; self.out = self.root / 'output.pptx'
        self.plan = {'source_sha256': art.w.sha(self.source), 'slide': 1, 'title_text': 'Target title',
                     'image': {'path': self.asset.name, 'sha256': art.w.sha(self.asset)},
                     'box_emu': dict(x=100000, y=100000, cx=3000000, cy=1000000), 'replace_shape_ids': [self.title]}

    def tearDown(self):
        self.temp.cleanup()

    def apply(self):
        art.w.write_json(self.plan_path, self.plan)
        return art.apply(self.source, self.plan_path, self.out)

    def test_contain_preserves_other_objects_and_original_asset(self):
        before = art.w.entries(self.source); part = art.w.refs(self.source)[0].part_name
        result = self.apply(); after = art.w.entries(self.out)
        self.assertEqual(result['actual_box_emu'], dict(x=100000, y=225000, cx=3000000, cy=750000))
        media = [n for n in after if n.startswith('ppt/media/slidefit_art_')][0]
        self.assertEqual(after[media], self.asset.read_bytes())
        self.assertNotIn(self.title, art.w.objects(art.w.xml(after[part])))
        a = art.w.objects(art.w.xml(before[part]))[self.other]; b = art.w.objects(art.w.xml(after[part]))[self.other]
        self.assertEqual(art.w.X.tostring(a), art.w.X.tostring(b))
        for name in before.keys() - {part, art.w.rels_name(part), '[Content_Types].xml'}:
            self.assertEqual(before[name], after[name])
        self.assertEqual(art.w.sha(self.source), self.plan['source_sha256'])
        with self.assertRaisesRegex(ValueError, 'new output'):
            self.apply()

    def test_requires_actual_transparency_and_visible_pixels(self):
        for mode, fill in [('RGB', 'white'), ('RGBA', (0, 0, 0, 0)), ('RGBA', (0, 0, 0, 255))]:
            buffer = io.BytesIO(); Image.new(mode, (10, 10), fill).save(buffer, format='PNG')
            with self.assertRaises(ValueError):
                art.inspect_bytes(buffer.getvalue())
        report = art.inspect_bytes(self.asset.read_bytes())
        self.assertFalse(report['edge_contact'])
        self.assertEqual(report['alpha_extrema'], [0, 255])

    def test_changed_asset_and_stale_plan_fail_before_writing(self):
        self.plan['image']['sha256'] = 'stale'
        with self.assertRaisesRegex(ValueError, 'image changed'):
            self.apply()
        self.plan['source_sha256'] = 'stale'
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.apply()
        self.assertFalse(self.out.exists())

    def test_rejects_invalid_box_duplicate_ids_and_unknown_fields(self):
        self.plan['box_emu']['cx'] = 999999999
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.apply()
        self.plan['box_emu']['cx'] = 3000000; self.plan['replace_shape_ids'] *= 2
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.apply()
        self.plan['unknown'] = 1
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            self.apply()

    def test_animated_or_connected_titles_are_not_silently_removed(self):
        w = art.w; package = w.entries(self.source); part = w.refs(self.source)[0].part_name
        root = w.xml(package[part]); timing = w.X.SubElement(root, f'{{{w.P}}}timing')
        w.X.SubElement(timing, f'{{{w.P}}}spTgt', spid=self.title)
        package[part] = w.dump_xml(root); w.save_package(self.source, package)
        self.plan['source_sha256'] = w.sha(self.source)
        with self.assertRaisesRegex(ValueError, 'animated'):
            self.apply()
        root.remove(timing)
        w.X.SubElement(root.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree'), f'{{{w.A}}}stCxn', id=self.title, idx='0')
        package[part] = w.dump_xml(root); w.save_package(self.source, package)
        self.plan['source_sha256'] = w.sha(self.source)
        with self.assertRaisesRegex(ValueError, 'connected'):
            self.apply()
        self.assertFalse(self.out.exists())

    def test_explicit_png_type_even_with_unusual_default(self):
        w=art.w; data=w.entries(self.source); root=w.xml(data['[Content_Types].xml'])
        w.X.SubElement(root,f'{{{w.CT}}}Default',Extension='png',ContentType='application/octet-stream')
        data['[Content_Types].xml']=w.dump_xml(root); w.save_package(self.source,data)
        self.plan['source_sha256']=w.sha(self.source)
        self.apply(); result=w.entries(self.out); ct=w.xml(result['[Content_Types].xml'])
        part=next(n for n in result if n.startswith('ppt/media/slidefit_art_'))
        self.assertTrue(any(n.get('PartName')=='/'+part and n.get('ContentType')=='image/png' for n in ct))

    def test_concurrent_publication_does_not_overwrite(self):
        art.w.write_json(self.plan_path,self.plan)
        def run():
            try:
                art.apply(self.source,self.plan_path,self.out); return 'ok'
            except ValueError:
                return 'rejected'
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:run(),range(2)))
        self.assertEqual(sorted(results),['ok','rejected'])
        audit=art.w.read_json(str(self.out)+'.art.json')
        self.assertEqual(audit['output_sha256'],art.w.sha(self.out))

    def test_simple_title_group_and_child_reference_protection(self):
        deck=Presentation(self.source); slide=deck.slides[0]
        title=next(s for s in slide.shapes if str(s.shape_id)==self.title)
        group=slide.shapes.add_group_shape([title]); ident=str(group.shape_id); deck.save(self.source)
        self.plan['replace_shape_ids']=[ident]; self.plan['source_sha256']=art.w.sha(self.source)
        self.apply()
        self.out.unlink(); Path(str(self.out)+'.art.json').unlink()
        w=art.w; data=w.entries(self.source); part=w.refs(self.source)[0].part_name; root=w.xml(data[part])
        w.X.SubElement(root.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree'),f'{{{w.A}}}endCxn',id=self.title,idx='0')
        data[part]=w.dump_xml(root); w.save_package(self.source,data); self.plan['source_sha256']=w.sha(self.source)
        with self.assertRaisesRegex(ValueError,'connected'):
            self.apply()


if __name__ == '__main__':
    unittest.main()
