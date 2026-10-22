"""Same-deck component discovery, semantic shortlist and native grouped reuse."""
import argparse
import copy
import sys
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import workbench as w
from components import build, query
from import_objects import visual_signature


def run(folder):
    folder = Path(folder).resolve()
    if folder.exists():
        raise ValueError('Use a fresh test output directory')
    folder.mkdir(parents=True)
    photo = folder / 'synthetic.png'; Image.new('RGB', (320, 180), '#316375').save(photo)
    deck = Presentation(); deck.slide_width = Inches(13.333); deck.slide_height = Inches(7.5)
    page = deck.slides.add_slide(deck.slide_layouts[6])
    title = page.shapes.add_textbox(Inches(.5), Inches(.4), Inches(8), Inches(.8))
    title.text = 'Original page remains primary'
    group_page = deck.slides.add_slide(deck.slide_layouts[6]); group = group_page.shapes.add_group_shape()
    background = group.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(.5), Inches(1.5), Inches(4), Inches(3))
    background.text = ''
    label = group.shapes.add_textbox(Inches(.8), Inches(1.6), Inches(3.4), Inches(.6))
    para = label.text_frame.paragraphs[0]
    for text, bold in [('Result ', False), ('emphasis', True)]:
        run = para.add_run(); run.text = text; run.font.name = 'Microsoft YaHei'; run.font.size = Pt(20); run.font.bold = bold
    para.add_run().text = ''  # Empty a:t must keep its place in the replacement contract.
    body = group.shapes.add_textbox(Inches(.8), Inches(2.3), Inches(3.4), Inches(.5)); body.text = 'Synthetic observation'
    group.shapes.add_picture(str(photo), Inches(.8), Inches(3), Inches(3.2), Inches(1.2))
    source = folder / 'template.pptx'; deck.save(source)
    package = w.entries(source); content_types = w.xml(package['[Content_Types].xml'])
    for entry in list(content_types):
        if entry.tag == f'{{{w.CT}}}Default' and entry.get('Extension') == 'png':
            content_types.remove(entry)
    for name in package:
        if name.startswith('ppt/media/') and name.endswith('.png'):
            w.X.SubElement(content_types, f'{{{w.CT}}}Override', PartName='/' + name, ContentType='image/png')
    package['[Content_Types].xml'] = w.dump_xml(content_types); w.save_package(source, package)
    source_hash = w.sha(source)
    gid, lid = str(group.shape_id), str(label.shape_id)
    cid = f's02_sh{gid}'
    annotations = {'source_sha256': source_hash, 'components': [{'component_id': cid, 'name': 'Synthetic result card',
                   'content_shapes': ['result', 'image_caption'], 'item_count': 1, 'review_note': 'Known synthetic fixture: heading, body and one figure.'}]}
    ann = folder / 'annotations.json'; w.write_json(ann, annotations)
    previews = folder / 'previews'; previews.mkdir()
    for i in [1, 2]:
        Image.new('RGB', (1600, 900), '#e8eff5').save(previews / f'slide-{i:03d}.png')
    report = {'source_sha256': source_hash, 'canvas_emu': {'width': deck.slide_width, 'height': deck.slide_height}, 'slides': 2,
              'slide_images': {p.name: w.sha(p) for p in previews.glob('slide-*.png')}}
    w.write_json(previews / 'render-report.json', report)
    catalog_path = folder / 'catalog.json'; catalog = build(source, catalog_path, previews, ann)
    selected = next(c for c in catalog['components'] if c['component_id'] == cid)
    assert selected['borrow_candidate'] and selected['picture_count'] == 1
    assert selected['semantic_review'] == 'model_or_human_annotated'
    assert selected['text_slots'][0]['node_texts'] == ['Result ', 'emphasis', '']
    assert (folder / selected['preview']).is_file()
    request = {'source_sha256': source_hash, 'material_source': 'Synthetic fixture, no empirical claim',
               'destination_slide': 1, 'content_shape': 'result', 'item_count': 1, 'texts': ['A result', 'A finding']}
    req = folder / 'request.json'; w.write_json(req, request)
    shortlisted = query(catalog_path, req, folder / 'shortlist.json')
    assert shortlisted['candidates'][0]['component_id'] == cid and not shortlisted['automatic_selection']
    plan = {'source_sha256': source_hash, 'slides': [{'source_slide': 1, 'borrow_objects': [{
        'source_slide': 2, 'shape_id': gid, 'position_emu': {'x': Inches(6), 'y': Inches(2)},
        'replacements': [{'shape_id': lid, 'node_texts': ['Our ', 'conclusion', '']}]}]}]}
    plan_path = folder / 'plan.json'; w.write_json(plan_path, plan)
    output = folder / 'composed.pptx'; audit = w.apply(source, plan_path, output)
    assert audit['validation']['passed'] and w.sha(source) == source_hash
    data, originals = w.entries(output), w.entries(source)
    root = w.xml(data[w.refs(output)[0].part_name]); before = w.xml(originals[w.refs(source)[0].part_name])
    for ident, node in w.objects(before).items():
        assert w.fingerprint(node) == w.fingerprint(w.objects(root)[ident])
    new_group = root.xpath('./p:cSld/p:spTree/p:grpSp', namespaces=w.NS)[0]
    assert new_group.xpath('.//a:t/text()', namespaces=w.NS) == ['Our ', 'conclusion', 'Synthetic observation']
    ids = root.xpath('.//p:cNvPr/@id', namespaces=w.NS); assert len(ids) == len(set(ids))
    source_group = w.objects(w.xml(originals[w.refs(source)[1].part_name]))[gid]
    normalized = copy.deepcopy(new_group)
    xf = normalized.find(f'{{{w.P}}}grpSpPr/{{{w.A}}}xfrm')
    old_off = source_group.find(f'{{{w.P}}}grpSpPr/{{{w.A}}}xfrm/{{{w.A}}}off')
    xf.find(f'{{{w.A}}}off').attrib.update(old_off.attrib)
    assert visual_signature(normalized) == visual_signature(source_group), 'Group appearance/relative geometry must survive'
    assert any(p.startswith('ppt/media/') and v == photo.read_bytes() for p, v in data.items())
    assert w.xml(data['[Content_Types].xml']).xpath('./ct:Override[@ContentType="image/png"]', namespaces={'ct': w.CT}), 'Borrowed image content type must be restored'
    collision_data = copy.deepcopy(originals)
    image_part = next(name for name in originals if name.startswith('ppt/media/') and name.endswith('.png'))
    collision_data[image_part] = b'pre-existing destination resource'
    destination_ref = w.refs(source)[0]
    collision_root = w.xml(collision_data[destination_ref.part_name])
    borrowed_id = w.borrow_object(collision_data, originals, w.refs(source), collision_root, destination_ref.part_name,
                                  {'source_slide': 2, 'shape_id': gid})
    image_ref = w.objects(collision_root)[borrowed_id].xpath('.//a:blip/@r:embed', namespaces=w.NS)[0]
    relation = next(r for r in w.xml(collision_data[w.rels_name(destination_ref.part_name)]) if r.get('Id') == image_ref)
    new_image_part = w.resolve(destination_ref.part_name, relation.get('Target'))
    assert new_image_part != image_part and collision_data[image_part] == b'pre-existing destination resource'
    assert collision_data[new_image_part] == originals[image_part]
    negative = []
    def reject(name, action):
        try:
            action()
        except ValueError:
            negative.append(name)
        else:
            raise AssertionError('Not rejected: ' + name)
    reject('existing_catalog', lambda: build(source, catalog_path))
    reject('existing_pptx', lambda: w.apply(source, plan_path, output))
    bad = copy.deepcopy(plan); bad['slides'][0]['borrow_objects'][0]['position_emu']['x'] = deck.slide_width
    w.write_json(folder / 'bad-position.json', bad)
    reject('outside_page', lambda: w.apply(source, folder / 'bad-position.json', folder / 'bad.pptx'))
    assert not (folder / 'bad.pptx').exists()
    bad_annotation = copy.deepcopy(annotations); bad_annotation['components'][0]['component_id'] = 's02_sh99999'
    w.write_json(folder / 'bad-ann.json', bad_annotation)
    reject('unknown_annotation', lambda: build(source, folder / 'bad-catalog.json', annotation_path=folder / 'bad-ann.json'))
    (previews / 'slide-001.png').write_bytes(b'tampered')
    reject('stale_image', lambda: build(source, folder / 'bad-preview-catalog.json', previews))
    animated = copy.deepcopy(originals); ar = w.xml(animated[w.refs(source)[1].part_name])
    timing = w.X.SubElement(ar, f'{{{w.P}}}timing'); target = w.X.SubElement(timing, f'{{{w.P}}}spTgt', spid=lid)
    animated[w.refs(source)[1].part_name] = w.dump_xml(ar)
    animated_path = folder / 'animated.pptx'; w.save_package(animated_path, animated)
    bad = copy.deepcopy(plan); bad['source_sha256'] = w.sha(animated_path); w.write_json(folder / 'animated-plan.json', bad)
    reject('animated_child', lambda: w.apply(animated_path, folder / 'animated-plan.json', folder / 'bad-animated.pptx'))
    bad_req = copy.deepcopy(request); bad_req['material_source'] = ''; w.write_json(folder / 'bad-request.json', bad_req)
    reject('missing_fact_source', lambda: query(catalog_path, folder / 'bad-request.json', folder / 'bad-shortlist.json'))
    stale = copy.deepcopy(request); stale['source_sha256'] = 'stale'; w.write_json(folder / 'stale-request.json', stale)
    reject('stale_request', lambda: query(catalog_path, folder / 'stale-request.json', folder / 'stale-shortlist.json'))
    summary = {'passed': True, 'negative_cases': negative,
               'checks': ['same-deck semantic shortlist', 'hash-bound context atlas', 'native group, text emphasis and image preservation',
                          'explicit translation without resizing', 'all group IDs unique', 'base page unchanged', 'source unchanged', 'image path collision isolation'],
               'output': str(output)}
    w.write_json(folder / 'test-results.json', summary); print(summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--output', required=True)
    run(parser.parse_args().output)
