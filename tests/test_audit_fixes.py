import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import workbench as w
import layout
import media_assets
from test_workbench import make_template
from pptx import Presentation
from pptx.util import Inches


class AuditFixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_partial_placeholder_keeps_local_position(self):
        deck = Presentation(); slide = deck.slides.add_slide(deck.slide_layouts[0])
        slide.shapes.title.left = Inches(2); slide.shapes.title.top = Inches(2)
        path = self.root/'partial.pptx'; deck.save(path)
        obj = layout.object_map(layout.scene(path.read_bytes())['slides'][0])[str(slide.shapes.title.shape_id)]
        self.assertEqual(obj['box_emu']['x'], Inches(2))
        self.assertEqual(obj['box_emu']['y'], Inches(2))

    def test_core_rejects_invalid_chart_values(self):
        source, ids = make_template(self.root)
        for index, values in enumerate(([None, True], [1, float('inf')], [1, '2'])):
            plan = self.root/f'plan{index}.json'
            w.write_json(plan, {'source_sha256':w.sha(source),'slides':[{'source_slide':2,
                'chart_edits':[{'chart_id':'s02_ch'+ids['chart'],'categories':['A','B'],
                                'series':[{'name':'X','values':values}]}]}]})
            with self.subTest(values=values), self.assertRaises(ValueError):
                w.apply(source,plan,self.root/f'out{index}.pptx')

    def test_bad_asset_manifest_is_a_validation_error(self):
        path = self.root/'assets.json'; w.write_json(path, [])
        with self.assertRaises(ValueError): media_assets.verify(path)

    def test_finite_duration(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('audit_profile_module',Path(w.__file__).with_name('profile.py'))
        p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
        from test_profile import design_brief
        for value in (float('nan'),float('inf'),10**1000):
            errors=[];design=design_brief();design['duration_minutes']=value
            p.validate_design(design,'research',set(),errors)
            self.assertIn('design_duration_invalid',{e['code'] for e in errors})

    def test_empty_or_invalid_install_manifest_fails_closed(self):
        fake=self.root/'skill';(fake/'scripts').mkdir(parents=True)
        for manifest in ({'files':[]},{'files':[None]}):
            w.write_json(fake/'.install-manifest.json',manifest)
            with patch.object(w,'__file__',str(fake/'scripts/workbench.py')):
                health=w.install_health()
            self.assertFalse(health['manifest_verified'])

    def test_publish_does_not_replace_concurrent_output(self):
        target=self.root/'out.pptx'; original=w.os.link
        def competing_link(source,dest):
            Path(dest).write_bytes(b'other writer')
            return original(source,dest)
        with patch.object(w.os,'link',side_effect=competing_link), self.assertRaises(FileExistsError):
            w.publish_package(target, {'content.txt': b'test'})
        self.assertEqual(target.read_bytes(), b'other writer')

    def test_assembly_materializes_source_default_table_style(self):
        from assemble import assemble
        base=Presentation();base.slides.add_slide(base.slide_layouts[6]);a=self.root/'a.pptx';base.save(a)
        donor=Presentation();slide=donor.slides.add_slide(donor.slide_layouts[6])
        slide.shapes.add_table(2,2,Inches(1),Inches(1),Inches(4),Inches(2));b=self.root/'b.pptx';donor.save(b)
        data=w.entries(b);part=w.refs(b)[0].part_name;root=w.xml(data[part])
        for node in root.xpath('//a:tableStyleId',namespaces=w.NS):node.getparent().remove(node)
        data[part]=w.dump_xml(root);styles=w.xml(data['ppt/tableStyles.xml']);guid='{5940675A-B579-460E-94D1-54222C63F5DA}'
        styles.set('def',guid);data['ppt/tableStyles.xml']=w.dump_xml(styles);w.save_package(b,data)
        out=self.root/'joined.pptx';assemble([a,b],out)
        output=w.entries(out);root=w.xml(output[w.refs(out)[1].part_name])
        self.assertEqual(root.xpath('//a:tableStyleId/text()',namespaces=w.NS),[guid])

    def test_symbol_font_must_cover_symbol_characters(self):
        import fonts
        from test_fonts import make_font
        font=self.root/'font.ttf';make_font(font)
        deck=Presentation();slide=deck.slides.add_slide(deck.slide_layouts[6]);shape=slide.shapes.add_textbox(0,0,1000000,1000000)
        run=shape.text_frame.paragraphs[0].add_run();run.text='\uf041';rp=run._r.get_or_add_rPr()
        for channel in ('latin','ea','cs'):w.X.SubElement(rp,f'{{{w.A}}}{channel}',typeface='Other')
        w.X.SubElement(rp,f'{{{w.A}}}sym',typeface='OldSymbol');source=self.root/'symbol.pptx';deck.save(source)
        plan=self.root/'map.json';w.write_json(plan,{'source_sha256':w.sha(source),'mappings':[{'from':'OldSymbol','to':'SlideFit Synthetic','font_file':str(font)}]})
        with patch.object(fonts,'installed_paths',return_value=[font]),self.assertRaises(ValueError):
            fonts.remap(source,plan,self.root/'remapped.pptx')

    def test_import_preserves_conflicting_media_and_audit(self):
        import hashlib
        from test_registry import fixture
        from import_objects import import_objects
        source,_,_,_,replacement=fixture(self.root/'inputs')
        data=w.entries(source);refs=w.refs(source);donor=w.xml(data[refs[1].part_name])
        rid=donor.xpath('.//p:pic/p:blipFill/a:blip/@r:embed',namespaces=w.NS)[0]
        rel=next(r for r in w.xml(data[w.rels_name(refs[1].part_name)]) if r.get('Id')==rid)
        payload=data[w.resolve(refs[1].part_name,rel.get('Target'))]
        collision='ppt/media/object_'+hashlib.sha256(payload).hexdigest()+'.png';data[collision]=replacement.read_bytes()
        rels=w.xml(data[w.rels_name(refs[0].part_name)])
        root=w.xml(data[refs[0].part_name]);oldrid=root.xpath('.//p:pic/p:blipFill/a:blip/@r:embed',namespaces=w.NS)[0]
        next(r for r in rels if r.get('Id')==oldrid).set('Target','../media/'+collision.split('/')[-1])
        data[w.rels_name(refs[0].part_name)]=w.dump_xml(rels);target=self.root/'target.pptx';w.save_package(target,data)
        plan=self.root/'import.json';w.write_json(plan,{'source_sha256':w.sha(target),'imports':[{'from_pptx':str(source),'source_sha256':w.sha(source),'source_slide':2,'shape_id':'2','destination_slide':1,'purpose':'collision regression'}]})
        output=self.root/'imported.pptx';import_objects(target,plan,output)
        self.assertEqual(w.entries(output)[collision],replacement.read_bytes())
        blocked=self.root/'blocked.pptx';audit=blocked.with_suffix('.imports.json');audit.write_text('existing',encoding='utf-8')
        with self.assertRaises(ValueError):import_objects(target,plan,blocked)
        self.assertEqual(audit.read_text(encoding='utf-8'),'existing')


if __name__=='__main__': unittest.main()
