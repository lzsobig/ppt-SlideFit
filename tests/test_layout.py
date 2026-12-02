"""Synthetic four-column regression, nested transforms and bounded layout repairs."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import layout as l


def fixture(folder):
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
    deck=Presentation(); deck.slide_width=Inches(13.333); deck.slide_height=Inches(7.5)
    slide=deck.slides.add_slide(deck.slide_layouts[6]); regions=[]; assignments=[]
    band=slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,0,deck.slide_width,Inches(.65)); band.fill.solid(); band.fill.fore_color.rgb=RGBColor(0,60,160)
    def text(shape,content,size,color):
        frame=shape.text_frame; frame.clear(); frame.word_wrap=True
        for n in list(frame._txBody.bodyPr):
            if l.w.X.QName(n).localname in ('spAutoFit','normAutofit','noAutofit'): frame._txBody.bodyPr.remove(n)
        l.w.X.SubElement(frame._txBody.bodyPr,f'{{{l.w.A}}}noAutofit')
        run=frame.paragraphs[0].add_run(); run.text=content; run.font.name='微软雅黑'; run.font.size=Pt(size); run.font.color.rgb=RGBColor(*color)
        run.font.bold=True
        for channel in ('ea','cs'):
            l.w.X.SubElement(run._r.get_or_add_rPr(),f'{{{l.w.A}}}{channel}',typeface='微软雅黑')
    for i in range(4):
        x=Inches(.65+3.15*i)
        region=slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,x,Inches(1.1),Inches(2.6),Inches(5.3)); region.fill.solid(); region.fill.fore_color.rgb=RGBColor(242,246,252)
        capsule=slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,x,Inches(2.6),Inches(2.6),Inches(.65)); capsule.fill.solid(); capsule.fill.fore_color.rgb=RGBColor(0,75,175)
        title=slide.shapes.add_textbox(x+Inches(.1),Inches(2.64),Inches(2.4),Inches(.5)); text(title,['基础积累','方法训练','实践提升','研究发展'][i],22,(255,255,255))
        body=slide.shapes.add_textbox(x+Inches(.1),Inches(3.7),Inches(2.4),Inches(1.65)); text(body,'明确研究对象\n核对数据口径\n整理阶段成果',18,(20,30,50))
        # Add rich emphasis with a separate run; layout may not flatten it.
        extra=body.text_frame.paragraphs[0].add_run(); extra.text='。'; extra.font.name='等线'; extra.font.size=Pt(18); extra.font.italic=True
        l.w.X.SubElement(extra._r.get_or_add_rPr(),f'{{{l.w.A}}}ea',typeface='等线')
        regions.append({'id':f'column{i+1}','anchor_shape_id':str(region.shape_id),'slots':[
            {'id':f'title{i+1}','role':'title','anchor_shape_id':str(capsule.shape_id),'content_shape_id':str(title.shape_id)},
            {'id':f'body{i+1}','role':'body','content_shape_id':str(body.shape_id)}]})
        assignments.extend([{'slot_id':f'title{i+1}','shape_id':str(title.shape_id)},{'slot_id':f'body{i+1}','shape_id':str(body.shape_id)}])
    source=folder/'baseline.pptx'; deck.save(source)
    analysis=folder/'analysis.json'; l.analyze(source,analysis)
    annotations=folder/'regions.json'; l.w.write_json(annotations,{'source_sha256':l.w.sha(source),'review_note':'Synthetic four reviewed columns; capsules own their titles; original baseline positions own bodies.',
        'slides':[{'slide':1,'regions':regions,'protected_shape_ids':[str(band.shape_id)],'allowed_overlap_pairs':[]}]})
    damaged=folder/'stacked.pptx'; package=l.w.entries(source); part=l.w.refs(source)[0].part_name; root=l.w.xml(package[part]); objects=l.w.objects(root)
    first=objects[assignments[0]['shape_id']]; off=l.transform(first).find(f'{{{l.w.A}}}off')
    for item in assignments[::2]:
        l.transform(objects[item['shape_id']]).find(f'{{{l.w.A}}}off').attrib.update(off.attrib)
    package[part]=l.w.dump_xml(root); l.w.save_package(damaged,package)
    bindings=folder/'bindings.json'; l.w.write_json(bindings,{'source_sha256':l.w.sha(damaged),'slides':[{'slide':1,'template_slide':1,'assignments':assignments}]})
    return source,damaged,analysis,annotations,bindings


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        self.source,self.damaged,self.analysis,self.annotations,self.bindings=fixture(self.root)

    def tearDown(self): self.temp.cleanup()

    def plan(self): return l.compile_plan(self.damaged,self.analysis,self.annotations,self.bindings)

    def test_four_stacked_titles_repaired_without_style_or_other_parts_changes(self):
        plan=self.plan(); path=self.root/'plan.json'; l.write_new(path,plan)
        before=l.check(self.damaged,path,self.root/'before.json')
        self.assertTrue(any(i['kind']=='content_overlap' for i in before['issues']))
        output=self.root/'fixed.pptx'; result=l.apply(self.damaged,path,output)
        after=l.check(output,path,self.root/'after.json'); self.assertTrue(after['geometry_passed']); self.assertIsNone(after['layout_passed'])
        original,updated=l.w.entries(self.damaged),l.w.entries(output); part=l.w.refs(output)[0].part_name
        for name in original.keys()-{part}: self.assertEqual(original[name],updated[name])
        a,b=l.w.xml(original[part]),l.w.xml(updated[part])
        self.assertEqual(a.xpath('//a:t/text()',namespaces=l.w.NS),b.xpath('//a:t/text()',namespaces=l.w.NS))
        self.assertEqual([l.w.X.tostring(n) for n in a.xpath('//a:rPr',namespaces=l.w.NS)],[l.w.X.tostring(n) for n in b.xpath('//a:rPr',namespaces=l.w.NS)])
        self.assertTrue(result['fonts_sizes_text_and_other_parts_preserved'])

    def test_nested_group_offsets_and_inverse_mapping(self):
        w=l.w; data=w.entries(self.source); part=w.refs(self.source)[0].part_name; root=w.xml(data[part]); tree=root.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree')
        ident=w.read_json(self.bindings)['slides'][0]['assignments'][0]['shape_id']; node=w.objects(root)[ident]; tree.remove(node)
        parent=tree
        for gid,x,y,cx,cy,ox,oy,ex,ey in [('800',100000,200000,4000000,2000000,50,100,2000000,1000000),('801',1000,2000,1000000,500000,10,20,500000,250000)]:
            group=w.X.SubElement(parent,f'{{{w.P}}}grpSp'); nv=w.X.SubElement(group,f'{{{w.P}}}nvGrpSpPr'); w.X.SubElement(nv,f'{{{w.P}}}cNvPr',id=gid,name=gid); w.X.SubElement(nv,f'{{{w.P}}}cNvGrpSpPr'); w.X.SubElement(nv,f'{{{w.P}}}nvPr')
            xf=w.X.SubElement(w.X.SubElement(group,f'{{{w.P}}}grpSpPr'),f'{{{w.A}}}xfrm')
            for tag,attrs in [('off',dict(x=x,y=y)),('ext',dict(cx=cx,cy=cy)),('chOff',dict(x=ox,y=oy)),('chExt',dict(cx=ex,cy=ey))]: w.X.SubElement(xf,f'{{{w.A}}}{tag}',**{k:str(v) for k,v in attrs.items()})
            parent=group
        parent.append(node); xf=l.transform(node); xf.find(f'{{{w.A}}}off').attrib.update({'x':'100','y':'200'}); xf.find(f'{{{w.A}}}ext').attrib.update({'cx':'10000','cy':'5000'})
        data[part]=w.dump_xml(root); path=self.root/'nested.pptx'; w.save_package(path,data)
        item=l.object_map(l.scene(path.read_bytes())['slides'][0])[ident]
        self.assertEqual(item['path'],['800','801',ident]); self.assertEqual(item['box_emu'],dict(x=102260.,y=204520.,cx=40000.,cy=20000.))
        sx,sy,tx,ty=map(l.F,item['parent_transform']); self.assertEqual((l.F(str(item['box_emu']['x']))-tx)/sx,100)
        xf.set('flipH','1'); data[part]=w.dump_xml(root); w.save_package(path,data)
        self.assertTrue(l.object_map(l.scene(path.read_bytes())['slides'][0])[ident]['limits'])

    def test_missing_duplicate_and_unknown_bindings_refused(self):
        bindings=l.w.read_json(self.bindings); original=copy.deepcopy(bindings)
        bindings['slides'][0]['assignments'].pop(); l.w.write_json(self.bindings,bindings)
        with self.assertRaisesRegex(ValueError,'Missing required'): self.plan()
        bindings=copy.deepcopy(original); bindings['slides'][0]['assignments'][1]['shape_id']=bindings['slides'][0]['assignments'][0]['shape_id']; l.w.write_json(self.bindings,bindings)
        with self.assertRaisesRegex(ValueError,'duplicate occupancy'): self.plan()
        bindings=copy.deepcopy(original); bindings['slides'][0]['assignments'][0]['shape_id']='unknown'; l.w.write_json(self.bindings,bindings)
        with self.assertRaisesRegex(ValueError,'Unknown'): self.plan()

    def test_stale_annotations_and_tampered_plan_refused(self):
        plan=self.plan(); plan['actions'][0]['local_off']['x']+=123
        path=self.root/'bad.json'; l.write_new(path,plan)
        with self.assertRaisesRegex(ValueError,'Tampered'): l.apply(self.damaged,path,self.root/'out.pptx')
        ann=l.w.read_json(self.annotations); ann['source_sha256']='old'; l.w.write_json(self.annotations,ann)
        with self.assertRaisesRegex(ValueError,'Stale'): self.plan()

    def test_common_animation_is_preserved_but_motion_path_and_protection_are_refused(self):
        w=l.w; data=w.entries(self.damaged); part=w.refs(self.damaged)[0].part_name; root=w.xml(data[part]); ident=w.read_json(self.bindings)['slides'][0]['assignments'][0]['shape_id']
        timing=w.X.SubElement(root,f'{{{w.P}}}timing'); w.X.SubElement(timing,f'{{{w.P}}}spTgt',spid=ident); data[part]=w.dump_xml(root); w.save_package(self.damaged,data)
        bindings=w.read_json(self.bindings); bindings['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,bindings)
        plan=self.plan()
        self.assertIn('object_animation_preserved',plan['warnings'])
        path=self.root/'animated-plan.json'; l.write_new(path,plan); out=self.root/'animated-fixed.pptx'; l.apply(self.damaged,path,out)
        before=w.xml(w.entries(self.damaged)[part]).xpath('//p:timing',namespaces=w.NS)
        after=w.xml(w.entries(out)[part]).xpath('//p:timing',namespaces=w.NS)
        self.assertEqual([w.X.tostring(n) for n in before],[w.X.tostring(n) for n in after])
        motion=w.X.SubElement(timing,f'{{{w.P}}}animMotion'); cbhvr=w.X.SubElement(motion,f'{{{w.P}}}cBhvr'); target=w.X.SubElement(cbhvr,f'{{{w.P}}}tgtEl'); w.X.SubElement(target,f'{{{w.P}}}spTgt',spid=ident)
        data[part]=w.dump_xml(root); w.save_package(self.damaged,data); bindings['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,bindings)
        with self.assertRaisesRegex(ValueError,'motion_path'): self.plan()
        root.remove(timing); data[part]=w.dump_xml(root); w.save_package(self.damaged,data); bindings['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,bindings)
        ann=w.read_json(self.annotations); ann['slides'][0]['protected_shape_ids'].append(ident); w.write_json(self.annotations,ann)
        with self.assertRaisesRegex(ValueError,'protected'): self.plan()

    def test_autofit_text_translates_without_changing_autofit_or_runs(self):
        w=l.w; data=w.entries(self.damaged); part=w.refs(self.damaged)[0].part_name; root=w.xml(data[part]); assignments=w.read_json(self.bindings)['slides'][0]['assignments']
        objects=w.objects(root)
        for index,assignment in enumerate(assignments):
            bodyPr=objects[assignment['shape_id']].find(f'{{{w.P}}}txBody/{{{w.A}}}bodyPr')
            for old in bodyPr.xpath('./a:spAutoFit|./a:normAutofit|./a:noAutofit',namespaces=w.NS):
                bodyPr.remove(old)
            w.X.SubElement(bodyPr,f'{{{w.A}}}spAutoFit' if index % 2 == 0 else f'{{{w.A}}}normAutofit')
        data[part]=w.dump_xml(root); w.save_package(self.damaged,data)
        bindings=w.read_json(self.bindings); bindings['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,bindings)
        plan=self.plan(); self.assertIn('spAutoFit_preserved_review_text_bounds',plan['warnings']); self.assertIn('normAutofit_preserved_review_renderer_font_scale',plan['warnings'])
        path=self.root/'autofit-plan.json'; l.write_new(path,plan); out=self.root/'autofit-fixed.pptx'; l.apply(self.damaged,path,out)
        before=w.xml(data[part]); after=w.xml(w.entries(out)[part])
        self.assertEqual(before.xpath('//a:rPr',namespaces=w.NS) and [w.X.tostring(n) for n in before.xpath('//a:rPr',namespaces=w.NS)],
                         after.xpath('//a:rPr',namespaces=w.NS) and [w.X.tostring(n) for n in after.xpath('//a:rPr',namespaces=w.NS)])
        self.assertEqual(len(after.xpath('//a:spAutoFit',namespaces=w.NS)),len(assignments)//2)
        self.assertEqual(len(after.xpath('//a:normAutofit',namespaces=w.NS)),len(assignments)-len(assignments)//2)

    def test_placeholder_geometry_is_resolved_from_layout_and_materialized_on_apply(self):
        w=l.w; deck=Presentation(); slide=deck.slides.add_slide(deck.slide_layouts[1])
        title=slide.shapes.title; body=slide.placeholders[1]
        title.text='Inherited title'; body.text='Inherited body'
        source=self.root/'placeholders.pptx'; deck.save(source)
        source_data=w.entries(source); part=w.refs(source)[0].part_name; source_root=w.xml(source_data[part])
        title_id=str(title.shape_id); body_id=str(body.shape_id)
        self.assertIsNone(l.transform(w.objects(source_root)[title_id]))
        self.assertIsNone(l.transform(w.objects(source_root)[body_id]))
        analysis=self.root/'placeholder-analysis.json'; l.analyze(source,analysis)
        scene=l.scene(source.read_bytes()); objects=l.object_map(scene['slides'][0])
        self.assertIn(objects[title_id]['geometry_source'],{'slide_layout','slide_master'})
        self.assertIn(objects[body_id]['geometry_source'],{'slide_layout','slide_master'})
        self.assertFalse(objects[title_id]['limits']); self.assertFalse(objects[body_id]['limits'])
        annotations=self.root/'placeholder-regions.json'
        l.w.write_json(annotations,{'source_sha256':w.sha(source),'review_note':'Reviewed inherited title and body placeholders',
            'slides':[{'slide':1,'regions':[
                {'id':'title-region','anchor_shape_id':title_id,'slots':[{'id':'title','role':'title','content_shape_id':title_id}]},
                {'id':'body-region','anchor_shape_id':body_id,'slots':[{'id':'body','role':'body','content_shape_id':body_id,'placement':'baseline'}]},
            ]}]})
        bindings=self.root/'placeholder-bindings.json'; l.w.write_json(bindings,{'source_sha256':w.sha(source),'slides':[{'slide':1,'template_slide':1,'assignments':[
            {'slot_id':'title','shape_id':title_id},{'slot_id':'body','shape_id':body_id}]}]})
        plan=l.compile_plan(source,analysis,annotations,bindings)
        self.assertIn('placeholder_geometry_override_written',plan['warnings'])
        self.assertIn('inherited_placeholder_geometry_materialized',plan['warnings'])
        path=self.root/'placeholder-plan.json'; l.write_new(path,plan)
        out=self.root/'placeholder-fixed.pptx'; l.apply(source,path,out)
        after=w.objects(w.xml(w.entries(out)[part]))
        for ident in (title_id,body_id):
            self.assertIsNotNone(l.transform(after[ident]))
            self.assertIsNotNone(after[ident].xpath('./p:nvSpPr/p:nvPr/p:ph',namespaces=w.NS))
        report=l.check(out,path,self.root/'placeholder-check.json')
        self.assertTrue(report['geometry_passed']); self.assertFalse(report['issues'])

    def test_two_round_limit_and_no_measurements_is_not_pass(self):
        current=self.damaged
        for number in (1,2):
            binding=l.w.read_json(self.bindings); binding['source_sha256']=l.w.sha(current); l.w.write_json(self.bindings,binding)
            plan=l.compile_plan(current,self.analysis,self.annotations,self.bindings); self.assertEqual(plan['round'],number)
            path=self.root/f'plan{number}.json'; l.write_new(path,plan); out=self.root/f'fixed{number}.pptx'; l.apply(current,path,out); current=out
        binding=l.w.read_json(self.bindings); binding['source_sha256']=l.w.sha(current); l.w.write_json(self.bindings,binding)
        with self.assertRaisesRegex(ValueError,'exhausted'): l.compile_plan(current,self.analysis,self.annotations,self.bindings)

    def fake_render(self,source,metrics=None,issues=None):
        folder=self.root/'render'; folder.mkdir(exist_ok=True)
        image=folder/'slide-001.png'; Image.new('RGB',(400,225),'white').save(image)
        canvas=l.scene(Path(source).read_bytes())['canvas_emu']
        l.w.write_json(folder/'render-report.json',{'source_sha256':l.w.sha(source),'source_changed_during_render':False,'slides':1,
            'canvas_emu':{'width':canvas['cx'],'height':canvas['cy']},'slide_images':{'slide-001.png':l.w.sha(image)},'issues':issues or [],'object_metrics':metrics or []})
        return folder

    def test_no_metrics_stale_png_and_unapplied_alignment_never_pass(self):
        plan=self.plan(); path=self.root/'plan.json'; l.write_new(path,plan)
        folder=self.fake_render(self.damaged)
        report=l.check(self.damaged,path,self.root/'check.json',folder)
        self.assertFalse(report['layout_passed'])
        self.assertTrue(any(i['kind']=='alignment_or_wrap_not_applied' for i in report['issues']))
        self.assertTrue(any(i['kind']=='text_measurement_unavailable' for i in report['issues']))
        Image.new('RGB',(400,225),'blue').save(folder/'slide-001.png')
        with self.assertRaisesRegex(ValueError,'PNG'): l.check(self.damaged,path,self.root/'stale.json',folder)

    def test_analyze_overlay_defaults_to_top_level_review_candidates(self):
        folder=self.fake_render(self.source)
        output=self.root/'focused-analysis.json'
        result=l.analyze(self.source,output,folder,focus='top')
        self.assertEqual(result['overlay_selection'],{'focus':'top','shape_ids':None})
        candidates=result['review_candidates'][0]['objects']
        self.assertTrue(candidates)
        self.assertTrue(all(item['path']==[item['shape_id']] for item in candidates))
        overlay=Path(result['slides'][0]['id_preview']['path'])
        self.assertTrue(overlay.is_file())

    def test_protected_table_geometry_and_canvas_mismatch(self):
        w=l.w; deck=Presentation(self.damaged)
        table=deck.slides[0].shapes.add_table(1,1,Inches(1),Inches(2.7),Inches(1),Inches(.3))
        tid=str(table.shape_id); deck.save(self.damaged)
        binding=w.read_json(self.bindings); binding['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,binding)
        ann=w.read_json(self.annotations); ann['slides'][0]['protected_shape_ids'].append(tid); w.write_json(self.annotations,ann)
        plan=self.plan(); path=self.root/'plan.json'; l.write_new(path,plan)
        report=l.check(self.damaged,path,self.root/'check.json')
        self.assertTrue(any(i['kind']=='protected_object_overlap' for i in report['issues']))
        data=w.entries(self.damaged); part=w.refs(self.damaged)[0].part_name; root=w.xml(data[part]); l.transform(w.objects(root)[tid]).set('rot','60000')
        data[part]=w.dump_xml(root); w.save_package(self.damaged,data)
        binding['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,binding)
        with self.assertRaisesRegex(ValueError,'Protected object geometry'): self.plan()
        pres=w.xml(data['ppt/presentation.xml']); pres.find(f'{{{w.P}}}sldSz').set('cx','1000000'); data['ppt/presentation.xml']=w.dump_xml(pres); w.save_package(self.damaged,data)
        binding['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,binding)
        with self.assertRaisesRegex(ValueError,'canvas differ'): self.plan()

    def test_component_group_child_overflow_is_reported(self):
        # The group itself is valid; only its descendant has a renderer error.
        deck=Presentation(self.source); slide=deck.slides[0]
        binding=l.w.read_json(self.bindings); chosen=binding['slides'][0]['assignments'][0]['shape_id']
        title=next(s for s in slide.shapes if str(s.shape_id)==chosen); group=slide.shapes.add_group_shape([title]); gid=str(group.shape_id)
        deck.save(self.source); deck.save(self.damaged)
        self.analysis.unlink(); l.analyze(self.source,self.analysis)
        ann={'source_sha256':l.w.sha(self.source),'review_note':'Whole title group reviewed','slides':[{'slide':1,'regions':[{'id':'one','anchor_shape_id':gid,'slots':[{'id':'group','role':'component','content_shape_id':gid}]}]}]}
        l.w.write_json(self.annotations,ann); l.w.write_json(self.bindings,{'source_sha256':l.w.sha(self.damaged),'slides':[{'slide':1,'template_slide':1,'assignments':[{'slot_id':'group','shape_id':gid}]}]})
        plan=self.plan(); path=self.root/'plan.json'; l.write_new(path,plan)
        folder=self.fake_render(self.damaged,issues=[{'slide':1,'shape_id':chosen,'kind':'possible_text_overflow'}])
        report=l.check(self.damaged,path,self.root/'group-check.json',folder)
        self.assertFalse(report['layout_passed'])
        self.assertTrue(any(i['kind']=='possible_text_overflow' and i['shape_id']==chosen for i in report['issues']))
        self.assertTrue(any(i['kind']=='text_measurement_unavailable' and i['shape_id']==chosen for i in report['issues']))

    def test_alignment_only_typography_keeps_font_channels(self):
        import typography
        ident=l.w.read_json(self.bindings)['slides'][0]['assignments'][0]['shape_id']
        path=self.root/'alignment.json'; l.w.write_json(path,{'source_sha256':l.w.sha(self.source),'shapes':[{'slide':1,'shape_id':ident,'align':'ctr','valign':'ctr'}]})
        out=self.root/'aligned.pptx'; typography.apply(self.source,path,out)
        part=l.w.refs(self.source)[0].part_name
        before=l.w.objects(l.w.xml(l.w.entries(self.source)[part]))[ident]
        after=l.w.objects(l.w.xml(l.w.entries(out)[part]))[ident]
        self.assertEqual(before.xpath('.//*[@typeface]/@typeface'),after.xpath('.//*[@typeface]/@typeface'))

    def test_nested_group_repair_roundtrip_preserves_sizes_and_runs(self):
        w=l.w; deck=Presentation(self.source); slide=deck.slides[0]
        chosen=w.read_json(self.bindings)['slides'][0]['assignments'][0]['shape_id']
        title=next(s for s in slide.shapes if str(s.shape_id)==chosen)
        inner=slide.shapes.add_group_shape([title]); outer=slide.shapes.add_group_shape([inner]); deck.save(self.source)
        data=w.entries(self.source); part=w.refs(self.source)[0].part_name; root=w.xml(data[part]); objects=w.objects(root)
        outer_xf=l.transform(objects[str(outer.shape_id)]); inner_xf=l.transform(objects[str(inner.shape_id)]); title_xf=l.transform(objects[chosen])
        ext=outer_xf.find(f'{{{w.A}}}ext'); cx,cy=int(ext.get('cx')),int(ext.get('cy'))
        outer_xf.find(f'{{{w.A}}}chOff').attrib.update({'x':'1000','y':'2000'})
        outer_xf.find(f'{{{w.A}}}chExt').attrib.update({'cx':str(cx//2),'cy':str(cy//2)})
        inner_xf.find(f'{{{w.A}}}off').attrib.update({'x':'1000','y':'2000'})
        inner_xf.find(f'{{{w.A}}}ext').attrib.update({'cx':str(cx//2),'cy':str(cy//2)})
        inner_xf.find(f'{{{w.A}}}chOff').attrib.update({'x':'300','y':'400'})
        inner_xf.find(f'{{{w.A}}}chExt').attrib.update({'cx':str(cx//6),'cy':str(cy//6)})
        title_xf.find(f'{{{w.A}}}off').attrib.update({'x':'300','y':'400'})
        title_xf.find(f'{{{w.A}}}ext').attrib.update({'cx':str(cx//6),'cy':str(cy//6)})
        data[part]=w.dump_xml(root); w.save_package(self.source,data)
        self.analysis.unlink(); l.analyze(self.source,self.analysis)
        ann=w.read_json(self.annotations); ann['source_sha256']=w.sha(self.source); w.write_json(self.annotations,ann)
        title_xf.find(f'{{{w.A}}}off').set('x','50300'); data[part]=w.dump_xml(root); w.save_package(self.damaged,data)
        binding=w.read_json(self.bindings); binding['source_sha256']=w.sha(self.damaged); w.write_json(self.bindings,binding)
        plan=self.plan(); path=self.root/'nested-plan.json'; l.write_new(path,plan); out=self.root/'fixed.pptx'; l.apply(self.damaged,path,out)
        report=l.check(out,path,self.root/'nested-check.json'); self.assertTrue(report['geometry_passed'])
        final=w.objects(w.xml(w.entries(out)[part]))[chosen]
        self.assertEqual(l.transform(final).find(f'{{{w.A}}}off').get('x'),'300')
        self.assertEqual(l.transform(final).find(f'{{{w.A}}}ext').get('cx'),str(cx//6))

    def test_rendered_overflow_and_center_mismatch_do_not_pass(self):
        plan=self.plan(); path=self.root/'plan.json'; l.write_new(path,plan); out=self.root/'fixed.pptx'; l.apply(self.damaged,path,out)
        metrics=[]
        for slot in plan['slots']:
            b=slot['destination']; metric={'slide':1,'shape_id':slot['shape_id'],'text_bounds_status':'available','coordinate_space':'slide_points',
                'text_bounds_points':{k:v/12700 for k,v in b.items()},'available_text_size_points':{'cy':b['cy']/12700}}
            metrics.append(metric)
        folder=self.fake_render(out,metrics); passed=l.check(out,path,self.root/'pass.json',folder); self.assertTrue(passed['layout_passed'])
        metrics[0]['text_bounds_points']['x']+=15
        folder=self.fake_render(out,metrics,[{'slide':1,'shape_id':metrics[1]['shape_id'],'kind':'possible_text_overflow'}])
        report=l.check(out,path,self.root/'fail.json',folder)
        self.assertFalse(report['layout_passed']); self.assertTrue(any(i['kind']=='rendered_title_center_mismatch' for i in report['issues']))
        self.assertTrue(any(i['kind']=='possible_text_overflow' for i in report['issues']))

    def test_inside_slot_misposition_fails_geometry_and_font_guard_is_independent(self):
        plan=self.plan(); path=self.root/'plan.json'; l.write_new(path,plan)
        # Column 1 is still inside its capsule but slightly above its target center.
        result=l.check(self.damaged,path,self.root/'before.json')
        self.assertTrue(any(i['kind']=='not_at_planned_position' and i['shape_id']==plan['slots'][0]['shape_id'] for i in result['issues']))
        self.assertFalse(result['geometry_passed'])
        package=l.w.entries(self.damaged); root=l.w.xml(package[l.w.refs(self.damaged)[0].part_name]); changed=copy.deepcopy(root)
        changed.xpath('//a:rPr',namespaces=l.w.NS)[0].set('sz','100')
        self.assertNotEqual(l.layout_fingerprint(root,plan['actions']),l.layout_fingerprint(changed,plan['actions']))

    def test_cover_art_picture_connects_to_baseline_slot(self):
        import cover_art
        w=l.w; ident=w.read_json(self.bindings)['slides'][0]['assignments'][0]['shape_id']
        asset=self.root/'title.png'; image=Image.new('RGBA',(400,100)); image.putpixel((10,10),(255,255,255,255)); image.save(asset)
        box=l.object_map(l.scene(self.source.read_bytes())['slides'][0])[ident]['box_emu']
        art_plan=self.root/'art.json'; w.write_json(art_plan,{'source_sha256':w.sha(self.source),'slide':1,'title_text':'Synthetic title',
            'image':{'path':str(asset),'sha256':w.sha(asset)},'box_emu':{k:int(v) for k,v in box.items()},'replace_shape_ids':[ident]})
        art_source=self.root/'art.pptx'; audit=cover_art.apply(self.source,art_plan,art_source)
        ann=w.read_json(self.annotations); ann['slides'][0]['regions'][0]['slots'][0].update(role='image',placement='center'); w.write_json(self.annotations,ann)
        binding=w.read_json(self.bindings); binding['source_sha256']=w.sha(art_source); binding['slides'][0]['assignments'][0]['shape_id']=audit['picture_shape_id']; w.write_json(self.bindings,binding)
        plan=l.compile_plan(art_source,self.analysis,self.annotations,self.bindings); path=self.root/'plan.json'; l.write_new(path,plan)
        out=self.root/'art-fixed.pptx'; l.apply(art_source,path,out)
        report=l.check(out,path,self.root/'art-check.json'); self.assertTrue(report['geometry_passed'])
        before,after=w.entries(art_source),w.entries(out)
        for name in before:
            if name.startswith('ppt/media/'):
                self.assertEqual(before[name],after[name])

    def test_density_warning_blocks_automatic_pass(self):
        plan=self.plan(); path=self.root/'plan.json'; l.write_new(path,plan); out=self.root/'fixed.pptx'; l.apply(self.damaged,path,out)
        metrics=[]; body_number=0
        for slot in plan['slots']:
            box=slot['destination']; bounds={k:v/12700 for k,v in box.items()}
            if slot['role']=='body':
                body_number+=1; bounds['cy']*=.8 if body_number==1 else .1
            metrics.append({'slide':1,'shape_id':slot['shape_id'],'text_bounds_status':'available','coordinate_space':'slide_points',
                'text_bounds_points':bounds,'available_text_size_points':{'cy':box['cy']/12700}})
        folder=self.fake_render(out,metrics); report=l.check(out,path,self.root/'density.json',folder)
        self.assertTrue(report['geometry_passed']); self.assertTrue(report['density_warnings']); self.assertFalse(report['layout_passed'])


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--fixture':
        print([str(p) for p in fixture(sys.argv[2])])
    else: unittest.main()
