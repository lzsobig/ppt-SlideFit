#!/usr/bin/env python3
"""Hash-bound template regions and controlled native layout repair; no font or size changes."""
from __future__ import annotations

import argparse
import copy
from fractions import Fraction as F
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile

from PIL import Image, ImageDraw
import workbench as w
from cover_art import publish_new

SCHEMA = 'ppt-slidefit-layout.v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def load(path):
    path = Path(path).resolve(); payload = path.read_bytes()
    return json.loads(payload.decode('utf-8-sig')), {'path': str(path), 'sha256': hashlib.sha256(payload).hexdigest()}


def write_new(path, value):
    publish_new(Path(path).resolve(), json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8'))


def transform(node):
    if node.tag == f'{{{w.P}}}grpSp':
        return node.find(f'{{{w.P}}}grpSpPr/{{{w.A}}}xfrm')
    if node.tag == f'{{{w.P}}}graphicFrame':
        return node.find(f'{{{w.P}}}xfrm')
    return node.find(f'{{{w.P}}}spPr/{{{w.A}}}xfrm')


def scene(payload):
    package = w.entries(io.BytesIO(payload)); refs = w.refs(io.BytesIO(payload))
    size = w.xml(package['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
    slides = []
    def walk(node, matrix, path, inherited, records):
        ident = node.xpath('./*/p:cNvPr/@id', namespaces=w.NS)
        if not ident:
            return
        ident = ident[0]; xf = transform(node); limits = list(inherited)
        record = {'shape_id': ident, 'path': path + [ident], 'parent_id': path[-1] if path else None,
                  'type': w.X.QName(node).localname, 'z_order': node.getparent().index(node),
                  'text': ''.join(node.xpath('./p:txBody//a:t/text()', namespaces=w.NS)),
                  'image': node.tag == f'{{{w.P}}}pic', 'limits': limits,
                  'parent_transform': [str(v) for v in matrix], 'box_emu': None, 'local_box_emu': None}
        records.append(record)
        next_matrix = matrix
        try:
            if xf is None:
                raise ValueError('missing_transform_or_layout_inheritance')
            if int(xf.get('rot', '0')) != 0 or any(xf.get(k, '0') not in ('0', 'false') for k in ('flipH', 'flipV')):
                limits.append('rotation_or_flip_requires_manual_handling')
            off, ext = xf.find(f'{{{w.A}}}off'), xf.find(f'{{{w.A}}}ext')
            if off is None or ext is None:
                raise ValueError('incomplete_transform')
            x, y, cx, cy = [int(n.get(k)) for n, k in [(off, 'x'), (off, 'y'), (ext, 'cx'), (ext, 'cy')]]
            if min(cx, cy) <= 0:
                raise ValueError('nonpositive_extent')
            sx, sy, tx, ty = matrix
            record['local_box_emu'] = dict(x=x, y=y, cx=cx, cy=cy)
            record['box_emu'] = dict(x=float(tx + sx*x), y=float(ty + sy*y), cx=float(sx*cx), cy=float(sy*cy))
            if node.tag == f'{{{w.P}}}grpSp':
                co, ce = xf.find(f'{{{w.A}}}chOff'), xf.find(f'{{{w.A}}}chExt')
                if co is None or ce is None or min(int(ce.get('cx')), int(ce.get('cy'))) <= 0:
                    raise ValueError('invalid_group_child_transform')
                gx, gy = F(cx, int(ce.get('cx'))), F(cy, int(ce.get('cy')))
                next_matrix = (sx*gx, sy*gy, tx + sx*(x - gx*int(co.get('x'))), ty + sy*(y - gy*int(co.get('y'))))
        except (ValueError, TypeError) as exc:
            limits.append(str(exc))
        if node.tag == f'{{{w.P}}}grpSp':
            for child in node:
                walk(child, next_matrix, path + [ident], limits, records)
    for number, ref in enumerate(refs, 1):
        root = w.xml(package[ref.part_name]); records = []
        for node in root.find(f'{{{w.P}}}cSld/{{{w.P}}}spTree'):
            walk(node, (F(1), F(1), F(0), F(0)), [], [], records)
        if len({o['shape_id'] for o in records})!=len(records):
            raise ValueError('Duplicate shape IDs in slide')
        slides.append({'slide': number, 'part': ref.part_name, 'objects': records})
    return {'schema': SCHEMA, 'source_sha256': hashlib.sha256(payload).hexdigest(),
            'canvas_emu': {'cx': int(size.get('cx')), 'cy': int(size.get('cy'))}, 'slides': slides}


def verified_render(folder, source_hash, canvas, count):
    folder = Path(folder).resolve(); report = w.read_json(folder/'render-report.json')
    if report.get('source_sha256') != source_hash or report.get('source_changed_during_render') or report.get('slides') != count or report.get('canvas_emu') != {'width': canvas['cx'], 'height': canvas['cy']}:
        raise ValueError('Stale render source or canvas')
    for i in range(1, count + 1):
        name = f'slide-{i:03d}.png'
        if report.get('slide_images', {}).get(name) != w.sha(folder/name):
            raise ValueError('Stale render PNG')
    return report


def analyze(source, output, previews=None):
    if Path(output).exists():
        raise ValueError('Use a new analysis path')
    source = Path(source).resolve(); result = scene(source.read_bytes()); result['source_pptx'] = str(source)
    if previews:
        verified_render(previews, result['source_sha256'], result['canvas_emu'], len(result['slides']))
        dest = Path(str(Path(output).resolve()) + '.previews')
        if dest.exists():
            raise ValueError('Use a new overlay directory')
        dest.mkdir(parents=True)
        for page in result['slides']:
            with Image.open(Path(previews)/f'slide-{page["slide"]:03d}.png') as image:
                overlay = image.convert('RGB'); draw = ImageDraw.Draw(overlay)
                sx, sy = image.width/result['canvas_emu']['cx'], image.height/result['canvas_emu']['cy']
                for item in page['objects']:
                    if item['box_emu'] is None or item['limits']:
                        continue
                    b=item['box_emu']; x,y=b['x']*sx,b['y']*sy
                    draw.rectangle((x,y,x+b['cx']*sx,y+b['cy']*sy), outline='#ff6600', width=1)
                    draw.text((x+2,y+2), item['shape_id'], fill='black', stroke_width=1, stroke_fill='white')
                target=dest/f'slide-{page["slide"]:03d}.png'; overlay.save(target)
                page['id_preview']={'path':str(target),'sha256':w.sha(target)}
    write_new(output, result); return result


def contained(inner, outer, tolerance=1):
    return inner is not None and outer is not None and inner['x'] >= outer['x']-tolerance and inner['y'] >= outer['y']-tolerance and inner['x']+inner['cx'] <= outer['x']+outer['cx']+tolerance and inner['y']+inner['cy'] <= outer['y']+outer['cy']+tolerance


def overlap(a,b):
    return a is not None and b is not None and min(a['x']+a['cx'],b['x']+b['cx'])-max(a['x'],b['x']) > 12700 and min(a['y']+a['cy'],b['y']+b['cy'])-max(a['y'],b['y']) > 12700


def object_map(page):
    return {o['shape_id']:o for o in page['objects']}


def safe_node(root, ident):
    objs=w.objects(root); node=objs[ident]
    reasons=[r for r in w.borrow_reasons(root,node) if r!='not_top_level_component']
    ids=set(node.xpath('.//p:cNvPr/@id',namespaces=w.NS))
    ids.update(n.xpath('./*/p:cNvPr/@id',namespaces=w.NS)[0] for n in node.iterancestors() if n.tag==f'{{{w.P}}}grpSp')
    if ids & set(root.xpath('.//p:timing//@spid',namespaces=w.NS)):
        reasons.append('animated_ancestor_or_child')
    for i in ids:
        if root.xpath('.//a:stCxn[@id=$id]|.//a:endCxn[@id=$id]',namespaces=w.NS,id=i):
            reasons.append('connected_shape')
    if node.xpath('.//a:spAutoFit|.//a:normAutofit',namespaces=w.NS):
        reasons.append('autofit_requires_manual_capacity_review')
    if reasons:
        raise ValueError('Unsafe layout target '+ident+': '+','.join(reasons))
    return node


def compile_plan(source, analysis_path, annotations_path, bindings_path):
    source=Path(source).resolve(); payload=source.read_bytes(); current=scene(payload)
    analysis, ainfo=load(analysis_path); annotations, ninfo=load(annotations_path); bindings, binfo=load(bindings_path)
    baseline_path=Path(analysis['source_pptx']).resolve(); baseline=scene(baseline_path.read_bytes())
    if baseline['canvas_emu']!=current['canvas_emu']:
        raise ValueError('Layout baseline and filled canvas differ')
    review_note=annotations.get('review_note')
    if baseline['source_sha256']!=analysis.get('source_sha256') or annotations.get('source_sha256')!=baseline['source_sha256'] or not isinstance(review_note,str) or not review_note.strip():
        raise ValueError('Stale baseline or unreviewed region annotations')
    if bindings.get('source_sha256')!=current['source_sha256']:
        raise ValueError('Stale content bindings')
    inputs=[ainfo,ninfo,binfo,{'path':str(baseline_path),'sha256':baseline['source_sha256']}]
    round_number=1; prior=Path(str(source)+'.layout.json')
    if prior.exists():
        previous,pinfo=load(prior)
        if previous.get('output_sha256')!=current['source_sha256'] or previous.get('schema')!=SCHEMA:
            raise ValueError('Stale prior layout audit')
        round_number=previous['round']+1; inputs.append(pinfo)
    if round_number>2:
        raise ValueError('Two automatic repair rounds exhausted; report unresolved pages')
    annotated={p['slide']:p for p in annotations['slides']}
    if len(annotated)!=len(annotations['slides']):
        raise ValueError('Duplicate annotated slide')
    actions=[]; slots=[]; protections=[]; overlaps=[]; seen_pages=set()
    package=w.entries(io.BytesIO(payload))
    for page_binding in bindings['slides']:
        number=page_binding['slide']; template_number=page_binding['template_slide']
        if type(number) is not int or type(template_number) is not int or not 1<=number<=len(current['slides']) or not 1<=template_number<=len(baseline['slides']) or number in seen_pages:
            raise ValueError('Invalid or duplicate slide binding')
        seen_pages.add(number); page=current['slides'][number-1]; original=baseline['slides'][template_number-1]
        cm,bm=object_map(page),object_map(original); annotation=annotated[template_number]
        root=w.xml(package[page['part']]); regions={}; spec={}
        for region in annotation['regions']:
            if region['id'] in regions:
                raise ValueError('Duplicate region')
            anchor=bm[str(region['anchor_shape_id'])]
            if anchor['limits'] or anchor['box_emu'] is None:
                raise ValueError('Unsupported region geometry')
            if not contained(anchor['box_emu'],dict(x=0,y=0,**current['canvas_emu'])):
                raise ValueError('Region is outside the page')
            regions[region['id']]=anchor['box_emu']
            for slot in region['slots']:
                if slot['id'] in spec or slot.get('role') not in {'title','body','image','component'}:
                    raise ValueError('Invalid or duplicate slot')
                spec[slot['id']]=(region,slot)
        assigned={}; selected=[]
        for assignment in page_binding['assignments']:
            sid=assignment['slot_id']; ident=str(assignment['shape_id'])
            if sid not in spec or sid in assigned or ident in selected or ident not in cm:
                raise ValueError('Unknown slot/object, duplicate occupancy or reused object')
            assigned[sid]=ident; selected.append(ident)
        if any(slot.get('required',True) and sid not in assigned for sid,(_,slot) in spec.items()):
            raise ValueError('Missing required slot binding')
        protected=[str(i) for i in annotation.get('protected_shape_ids',[])]
        for ident in protected:
            if ident not in cm:
                raise ValueError('Missing protected object')
            if cm[ident]['limits'] or cm[ident]['box_emu'] is None:
                raise ValueError('Protected object geometry cannot be verified')
            protections.append({'slide':number,'shape_id':ident})
        for sid,ident in assigned.items():
            item=cm[ident]; region,slot=spec[sid]; original_item=bm[str(slot['content_shape_id'])]
            anchor=bm[str(slot.get('anchor_shape_id',slot['content_shape_id']))]
            if item['limits'] or original_item['limits'] or anchor['limits'] or not item['box_emu'] or not anchor['box_emu']:
                raise ValueError('Unsupported slot transform')
            if any(p in selected for p in item['path'][:-1]) or any(p in protected for p in item['path']) or any(ident in cm[p]['path'] for p in protected):
                raise ValueError('Ancestor/child repair conflict or protected target')
            node=safe_node(root,ident)
            if slot['role']=='image' and not item['image'] or slot['role'] in {'title','body'} and not item['text'].strip():
                raise ValueError('Wrong content type or empty required text')
            b=item['box_emu']; destination=dict(b)
            placement=slot.get('placement','center' if slot['role']=='title' else 'baseline')
            if placement=='center':
                ab=anchor['box_emu']; destination.update(x=ab['x']+(ab['cx']-b['cx'])/2,y=ab['y']+(ab['cy']-b['cy'])/2)
            elif placement=='baseline':
                destination.update(x=original_item['box_emu']['x'],y=original_item['box_emu']['y'])
            else:
                raise ValueError('Unknown placement')
            if not contained(destination,anchor['box_emu']) or not contained(destination,regions[region['id']]):
                raise ValueError('Content cannot fit original slot; simplify or split the page')
            sx,sy,tx,ty=map(F,item['parent_transform'])
            local={'x':round((F(str(destination['x']))-tx)/sx),'y':round((F(str(destination['y']))-ty)/sy)}
            if any(abs(v)>2147483647 for v in local.values()):
                raise ValueError('Inverse group coordinate exceeds supported range')
            align=slot.get('align','ctr' if slot['role']=='title' else None); valign=slot.get('valign','ctr' if slot['role']=='title' else None)
            wrap=slot.get('wrap',True if slot['role'] in {'title','body'} else None)
            if align not in {None,'l','ctr','r','just'} or valign not in {None,'t','ctr','b'} or wrap is not None and type(wrap) is not bool:
                raise ValueError('Invalid alignment or wrap')
            if any(v is not None for v in (align,valign,wrap)) and node.tag!=f'{{{w.P}}}sp':
                raise ValueError('Groups/images accept translation only; bind text children for alignment')
            actions.append({'slide':number,'shape_id':ident,'local_off':local,'align':align,'valign':valign,'wrap':wrap,'reason':f'{region["id"]}/{sid}: {placement}'})
            slots.append({'slide':number,'shape_id':ident,'slot_id':sid,'role':slot['role'],'destination':destination,
                          'anchor_box':anchor['box_emu'],'region_box':regions[region['id']]})
        for pair in annotation.get('allowed_overlap_pairs',[]):
            if len(pair)!=2 or any(str(i) not in cm for i in pair):
                raise ValueError('Unknown intentional overlap pair')
            overlaps.append({'slide':number,'ids':sorted(map(str,pair))})
    if not actions:
        raise ValueError('No reviewed slot assignments')
    result={'schema':SCHEMA,'source_sha256':current['source_sha256'],'inputs':inputs,'round':round_number,
            'actions':actions,'slots':slots,'protected_objects':protections,'allowed_overlaps':overlaps,
            'compiler_inputs':list(map(lambda p:str(Path(p).resolve()),(analysis_path,annotations_path,bindings_path)))}
    result['plan_sha256']=digest(result); return result


def patch_node(node, action):
    transform(node).find(f'{{{w.A}}}off').attrib.update({k:str(v) for k,v in action['local_off'].items()})
    body=node.find(f'{{{w.P}}}txBody')
    if body is None:
        return
    bp=body.find(f'{{{w.A}}}bodyPr')
    if action['valign'] is not None:
        bp.set('anchor',action['valign']); bp.set('anchorCtr','0')
    if action['wrap'] is not None:
        bp.set('wrap','square' if action['wrap'] else 'none')
    if action['align'] is not None:
        for para in body.findall(f'{{{w.A}}}p'):
            prop=para.find(f'{{{w.A}}}pPr')
            if prop is None:
                prop=w.X.Element(f'{{{w.A}}}pPr'); para.insert(0,prop)
            prop.set('algn',action['align'])
            if action['align']=='ctr':
                prop.attrib.update({'marL':'0','marR':'0','indent':'0'})


def layout_fingerprint(root, actions):
    """Mask only declared attributes, independently of the mutation implementation."""
    root=copy.deepcopy(root); objects=w.objects(root)
    for action in actions:
        node=objects[action['shape_id']]; off=transform(node).find(f'{{{w.A}}}off')
        for key in ('x','y'): off.attrib.pop(key,None)
        body=node.find(f'{{{w.P}}}txBody')
        if body is None: continue
        bp=body.find(f'{{{w.A}}}bodyPr')
        if action['valign'] is not None:
            for key in ('anchor','anchorCtr'): bp.attrib.pop(key,None)
        if action['wrap'] is not None: bp.attrib.pop('wrap',None)
        if action['align'] is not None:
            for para in body.findall(f'{{{w.A}}}p'):
                pp=para.find(f'{{{w.A}}}pPr')
                if pp is None: continue
                pp.attrib.pop('algn',None)
                if action['align']=='ctr':
                    for key in ('marL','marR','indent'): pp.attrib.pop(key,None)
                if not pp.attrib and len(pp)==0 and not pp.text: para.remove(pp)
    return w.X.tostring(root,method='c14n')


def apply(source, plan_path, output):
    source,output=Path(source).resolve(),Path(output).resolve(); audit=Path(str(output)+'.layout.json')
    if output.exists() or audit.exists():
        raise ValueError('Use new output and audit paths')
    plan,_=load(plan_path)
    for info in plan['inputs']:
        if w.sha(info['path'])!=info['sha256']:
            raise ValueError('Stale layout input')
    expected=compile_plan(source,*plan['compiler_inputs'])
    if plan!=expected:
        raise ValueError('Tampered or stale compiled layout plan')
    payload=source.read_bytes()
    if hashlib.sha256(payload).hexdigest()!=plan['source_sha256']:
        raise ValueError('Source changed during layout planning')
    package=w.entries(io.BytesIO(payload)); refs=w.refs(io.BytesIO(payload)); changed=[]
    for number in sorted({a['slide'] for a in plan['actions']}):
        part=refs[number-1].part_name; root=w.xml(package[part]); before=copy.deepcopy(root)
        local=[a for a in plan['actions'] if a['slide']==number]
        for action in local:
            patch_node(safe_node(root,action['shape_id']),action)
        if layout_fingerprint(root,local)!=layout_fingerprint(before,local):
            raise ValueError('Change outside declared layout attributes')
        package[part]=w.dump_xml(root); changed.append(part)
    result={'schema':SCHEMA,'source_sha256':plan['source_sha256'],'plan_sha256':plan['plan_sha256'],
            'round':plan['round'],'changed_parts':changed,'allowed_changes':'off x/y, paragraph algn and center indents, body anchor/anchorCtr/wrap',
            'fonts_sizes_text_and_other_parts_preserved':True,'visual_review':'pending'}
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='.layout-') as tmp:
        path=Path(tmp)/'result.pptx'; w.save_package(path,package); result['output_sha256']=w.sha(path)
        os.link(path,output)
        try:
            write_new(audit,result)
        except Exception:
            if output.exists() and os.path.samefile(path,output):
                output.unlink()
            raise
    return result


def check(source, plan_path, output, previews=None):
    source=Path(source).resolve(); payload=source.read_bytes(); current=scene(payload); plan,_=load(plan_path)
    unsigned={k:v for k,v in plan.items() if k!='plan_sha256'}
    if digest(unsigned)!=plan['plan_sha256']:
        raise ValueError('Tampered layout plan')
    if current['source_sha256']!=plan['source_sha256']:
        audit=w.read_json(str(source)+'.layout.json')
        if audit.get('output_sha256')!=current['source_sha256'] or audit.get('plan_sha256')!=plan['plan_sha256']:
            raise ValueError('Check source does not match plan or repair audit')
    for info in plan['inputs']:
        if w.sha(info['path'])!=info['sha256']:
            raise ValueError('Stale layout check input')
    issues=[]; inspected=[]; density=[]
    package=w.entries(io.BytesIO(payload))
    for slot in plan['slots']:
        item=object_map(current['slides'][slot['slide']-1])[slot['shape_id']]; b=item['box_emu']
        if item['limits']:
            issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='unsupported_transform'))
        elif not contained(b,slot['anchor_box']) or not contained(b,slot['region_box']):
            issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='outside_assigned_slot'))
        if slot['role'] in {'title','body'} and not item['text'].strip():
            issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='empty_required_slot'))
        if b and any(abs(b[k]-slot['destination'][k])>max(1,*[float(F(v)) for v in item['parent_transform'][:2]]) for k in ('x','y','cx','cy')):
            issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='not_at_planned_position'))
        inspected.append((slot,item))
    for action in plan['actions']:
        page=current['slides'][action['slide']-1]; node=w.objects(w.xml(package[page['part']]))[action['shape_id']]
        body=node.find(f'{{{w.P}}}txBody')
        if body is not None:
            bp=body.find(f'{{{w.A}}}bodyPr'); valid=True
            if action['valign'] is not None:
                valid=bp.get('anchor')==action['valign'] and bp.get('anchorCtr')=='0'
            if action['wrap'] is not None:
                valid=valid and bp.get('wrap')==('square' if action['wrap'] else 'none')
            for para in body.findall(f'{{{w.A}}}p'):
                pp=para.find(f'{{{w.A}}}pPr')
                if action['align'] is not None:
                    valid=valid and pp is not None and pp.get('algn')==action['align']
                    if action['align']=='ctr':
                        valid=valid and pp is not None and all(pp.get(k)=='0' for k in ('marL','marR','indent'))
            if not valid:
                issues.append(dict(slide=action['slide'],shape_id=action['shape_id'],kind='alignment_or_wrap_not_applied'))
    for index,(a,ai) in enumerate(inspected):
        for b,bi in inspected[index+1:]:
            pair={'slide':a['slide'],'ids':sorted([a['shape_id'],b['shape_id']])}
            if a['slide']==b['slide'] and pair not in plan['allowed_overlaps'] and overlap(ai['box_emu'],bi['box_emu']):
                issues.append(dict(slide=a['slide'],kind='content_overlap',shape_ids=pair['ids']))
        for protected in plan['protected_objects']:
            if a['slide']!=protected['slide']:
                continue
            other=object_map(current['slides'][a['slide']-1])[protected['shape_id']]
            pair={'slide':a['slide'],'ids':sorted([a['shape_id'],other['shape_id']])}
            if other['limits'] or other['box_emu'] is None:
                issues.append(dict(slide=a['slide'],shape_id=other['shape_id'],kind='protected_geometry_unverifiable'))
            elif pair not in plan['allowed_overlaps'] and overlap(ai['box_emu'],other['box_emu']):
                issues.append(dict(slide=a['slide'],kind='protected_object_overlap',shape_ids=pair['ids']))
    render=None
    if previews:
        render=verified_render(previews,current['source_sha256'],current['canvas_emu'],len(current['slides']))
        measure_slots=[]; assigned=set()
        for slot in plan['slots']:
            page=current['slides'][slot['slide']-1]
            for obj in page['objects']:
                if slot['shape_id'] in obj['path']:
                    assigned.add((slot['slide'],obj['shape_id']))
                    if obj['text'].strip():
                        measured=dict(slot,shape_id=obj['shape_id'])
                        if obj['shape_id']!=slot['shape_id']:
                            measured['role']='component_text'
                        measure_slots.append(measured)
        issues.extend(i for i in render.get('issues',[]) if (i.get('slide'),str(i.get('shape_id'))) in assigned and i.get('kind') in {'possible_text_overflow','inspection_unavailable'})
        metrics={(m['slide'],str(m['shape_id'])):m for m in render.get('object_metrics',[])}
        for slot in measure_slots:
            metric=metrics.get((slot['slide'],slot['shape_id']))
            if not metric or metric.get('text_bounds_status')!='available':
                issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='text_measurement_unavailable'))
            elif metric.get('coordinate_space')!='slide_points':
                issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='text_position_measurement_unverified'))
            else:
                bounds={k:v*12700 for k,v in metric['text_bounds_points'].items()}
                if not contained(bounds,slot['anchor_box'],25400):
                    issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='rendered_text_outside_slot'))
                if slot['role']=='title':
                    expected=slot['destination']
                    action=next(a for a in plan['actions'] if a['slide']==slot['slide'] and a['shape_id']==slot['shape_id'])
                    axes=[('x','cx')] if action['align']=='ctr' else []
                    if action['valign']=='ctr': axes.append(('y','cy'))
                    # COM glyph bounds include font bearings; this is a placement heuristic.
                    if any(abs(bounds[k]+bounds[extent]/2-expected[k]-expected[extent]/2)>max(25400,expected[extent]*.025) for k,extent in axes):
                        issues.append(dict(slide=slot['slide'],shape_id=slot['shape_id'],kind='rendered_title_center_mismatch'))
                if slot['role']=='body':
                    available=metric.get('available_text_size_points',{}).get('cy',0)
                    if available>0:
                        density.append({'slide':slot['slide'],'shape_id':slot['shape_id'],'occupancy':metric['text_bounds_points']['cy']/available})
    density_warnings=[]
    for number in sorted({d['slide'] for d in density}):
        values=[d for d in density if d['slide']==number]
        if len(values)>1 and max(d['occupancy'] for d in values)>.65 and min(d['occupancy'] for d in values)<.3:
            density_warnings.append({'slide':number,'kind':'uneven_body_density_review','measurements':values})
    unassigned=[]
    for number in sorted({s['slide'] for s in plan['slots']}):
        covered={s['shape_id'] for s in plan['slots'] if s['slide']==number}|{s['shape_id'] for s in plan['protected_objects'] if s['slide']==number}
        unassigned.extend({'slide':number,'shape_id':o['shape_id'],'text':o['text'],'box_emu':o['box_emu']} for o in current['slides'][number-1]['objects'] if o['text'].strip() and not covered.intersection(o['path']))
    result={'schema':SCHEMA,'source_sha256':current['source_sha256'],'plan_sha256':plan['plan_sha256'],
            'round':plan['round'],'issues':issues,'density_warnings':density_warnings,'unassigned_text_review':unassigned,
            'geometry_passed':not any(i['kind'] in {'outside_assigned_slot','not_at_planned_position','content_overlap','protected_object_overlap','protected_geometry_unverifiable','unsupported_transform'} for i in issues),
            'layout_passed':not issues and not unassigned and not density_warnings if render else None,'visual_review':'pending_model_or_human',
            'next_action':'review_unassigned_or_density' if unassigned or density_warnings else ('review_render' if not issues and render else 'repair_or_report_unresolved'),
            'automatic_rounds_remaining':max(0,2-plan['round'])}
    write_new(output,result); return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='command',required=True)
    a=sub.add_parser('analyze'); a.add_argument('source'); a.add_argument('--previews'); a.add_argument('-o','--output',required=True)
    p=sub.add_parser('plan'); p.add_argument('source'); p.add_argument('analysis'); p.add_argument('annotations'); p.add_argument('bindings'); p.add_argument('-o','--output',required=True)
    a=sub.add_parser('apply'); a.add_argument('source'); a.add_argument('plan'); a.add_argument('-o','--output',required=True)
    c=sub.add_parser('check'); c.add_argument('source'); c.add_argument('plan'); c.add_argument('--previews'); c.add_argument('-o','--output',required=True)
    args=parser.parse_args()
    if args.command=='analyze': result=analyze(args.source,args.output,args.previews)
    elif args.command=='plan': result=compile_plan(args.source,args.analysis,args.annotations,args.bindings); write_new(args.output,result)
    elif args.command=='apply': result=apply(args.source,args.plan,args.output)
    else: result=check(args.source,args.plan,args.output,args.previews)
    print({'schema':SCHEMA,'command':args.command,'issues':len(result.get('issues',[])),'visual_review':result.get('visual_review','not_performed')})
