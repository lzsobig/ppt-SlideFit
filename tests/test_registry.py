"""Registry/cache contracts and native same-template filling; synthetic inputs only."""
import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import workbench as w
import components
import registry as r


def fixture(folder):
    folder.mkdir(parents=True)
    photo = folder / 'source.png'; Image.new('RGB', (300, 160), '#316375').save(photo)
    replacement = folder / 'replacement.png'; Image.new('RGB', (300, 160), '#ba531d').save(replacement)
    deck = Presentation(); deck.slide_width = Inches(13.333); deck.slide_height = Inches(7.5)
    page = deck.slides.add_slide(deck.slide_layouts[6])
    title = page.shapes.add_textbox(Inches(.5), Inches(.4), Inches(9), Inches(.6)); title.text = 'Original page remains primary'
    page.shapes.add_picture(str(photo), Inches(12), Inches(.3), Inches(.6), Inches(.4))
    labels = []
    for index, width in [(2, 4), (3, 3.6)]:
        page = deck.slides.add_slide(deck.slide_layouts[6]); group = page.shapes.add_group_shape()
        bg = group.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(.5), Inches(1), Inches(width), Inches(3.7)); bg.text = ''
        title = group.shapes.add_textbox(Inches(.7), Inches(1.2), Inches(width-.4), Inches(.5))
        para = title.text_frame.paragraphs[0]
        for text, bold in [('Original ', False), ('finding', True), ('', False)]:
            run = para.add_run(); run.text = text; run.font.name = 'Microsoft YaHei'; run.font.size = Pt(21); run.font.bold = bold
        body = group.shapes.add_textbox(Inches(.7), Inches(1.8), Inches(width-.4), Inches(.5)); body.text = 'Original observation'
        image = group.shapes.add_picture(str(photo), Inches(.7), Inches(2.5), Inches(width-.4), Inches(1.4))
        brand = group.shapes.add_textbox(Inches(.7), Inches(4.1), Inches(width-.4), Inches(.4)); brand.text = 'Static template brand'
        labels.append({'component_id': f's{index:02d}_sh{group.shape_id}', 'name': 'Result card ' + str(index),
                       'content_shapes': ['result', 'image_caption'], 'item_count': 1, 'tags': ['result', 'figure'],
                       'review_note': 'Synthetic known fixture: rich heading, body, picture and static brand.',
                       'slots': {f'text_{title.shape_id}': {'name': 'Result heading', 'role': 'title'},
                                 f'text_{body.shape_id}': {'name': 'Finding', 'role': 'body'},
                                 f'text_{brand.shape_id}': {'role': 'decoration', 'static': True, 'reason': 'Template brand is intentional decoration'}}})
        if index == 3:
            labels[-1]['slots'][f'image_{image.shape_id}'] = {'static': True, 'reason': 'This source variant explicitly retains its illustrative figure'}
    labels[0]['variants'] = [{'name': 'compact', 'component_id': labels[1]['component_id'], 'description': 'Real narrower source card'}]
    data_page = deck.slides.add_slide(deck.slide_layouts[6])
    chart_data = CategoryChartData(); chart_data.categories = ['A', 'B']; chart_data.add_series('Original', [1, 2])
    data_page.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6), Inches(1), Inches(6), Inches(4), chart_data)
    table = data_page.shapes.add_table(2, 2, Inches(.5), Inches(1), Inches(4), Inches(2)).table
    for row in range(2):
        for col in range(2): table.cell(row, col).text = f'Original {row}-{col}'
    source = folder / 'template.pptx'; deck.save(source); source_hash = w.sha(source)
    annotations = folder / 'annotations.json'; w.write_json(annotations, {'source_sha256': source_hash, 'components': labels})
    previews = folder / 'previews'; previews.mkdir()
    for i in range(1, len(deck.slides) + 1):
        Image.new('RGB', (1600, 900), '#edf1f5').save(previews / f'slide-{i:03d}.png')
    w.write_json(previews / 'render-report.json', {'source_sha256': source_hash, 'slides': len(deck.slides),
                 'canvas_emu': {'width': deck.slide_width, 'height': deck.slide_height},
                 'slide_images': {p.name: w.sha(p) for p in previews.glob('slide-*.png')}})
    return source, annotations, previews, labels, replacement


def run(folder):
    folder = Path(folder).resolve()
    if folder.exists():
        raise ValueError('Use a fresh registry test directory')
    source, annotations, previews, labels, replacement = fixture(folder / 'inputs')
    library = folder / 'library'
    first = r.ingest(source, library, annotations, previews)
    template_id, registry_hash = first['template_id'], first['registry_sha256']
    assert first['reviewed_usable'] == 2
    with patch.object(w, 'analyze', side_effect=AssertionError('No repeated analysis')), patch.object(components, 'build', side_effect=AssertionError('No repeated component parsing')):
        assert r.ingest(source, library, annotations, previews)['cache_reused']
        assert r.ingest(source, library)['cache_reused']
    assert len(list((library / 'templates').glob('*/source.pptx'))) == 1
    search = r.search(library, template_id, 'Result card', 'result', 1, 1)
    assert len(search['candidates']) == 2 and not search['automatic_selection']
    request = {'source_sha256': template_id, 'destination_slide': 1, 'purpose': 'Explain a finding',
               'material_source': 'Synthetic fixture', 'content_shape': 'result', 'item_count': 1,
               'slot_roles': ['image'], 'region_pt': [400, 90, 310, 280], 'protect_shape_ids': ['2', '3']}
    request_path = folder / 'component-request.json'
    w.write_json(request_path, request)
    suggested = r.suggest(library, template_id, request_path)
    assert [c['component_id'] for c in suggested['candidates']] == [labels[0]['component_id']]
    assert Path(suggested['candidates'][0]['preview']).is_file()
    assert suggested['excluded'][0]['reason'] == 'missing_editable_slot_roles'
    w.write_json(request_path, dict(request, region_pt=[40, 40, 310, 280]))
    blocked = r.suggest(library, template_id, request_path)
    assert not blocked['candidates'] and blocked['excluded'][0]['reason'] == 'overlaps_protected_objects'
    w.write_json(request_path, dict(request, region_pt=[400, 90, 150, 150]))
    assert r.suggest(library, template_id, request_path)['excluded'][0]['reason'] == 'larger_than_region_at_native_size'

    schema = r.parameter_schema(library, template_id, labels[0]['component_id'])
    compact = r.parameter_schema(library, template_id, labels[0]['component_id'], 'compact')
    assert compact['component_id'] == labels[1]['component_id']
    assert len(schema['parameters']['required']) == 3
    assert len([s for s in schema['slots'] if s['static']]) == 1
    def props_for(contract):
        values = {}
        for slot in contract['slots']:
            if slot['static']:
                continue
            if slot['kind'] == 'image':
                values[slot['slot_id']] = {'path': str(replacement), 'crop_center': [.5, .5]}
            elif slot['accepts_plain_text']:
                values[slot['slot_id']] = 'New observation'
            else:
                values[slot['slot_id']] = {'node_texts': ['Our ', 'finding', '']}
        return values
    bindings = {'registry_sha256': registry_hash, 'material_source': 'Synthetic test; no empirical claim',
                'slides': [{'source_slide': 1, 'image_edits': [{'shape_id': '3', 'path': str(replacement)}], 'components': [
                    {'component_id': labels[0]['component_id'], 'position_emu': {'x': Inches(.5), 'y': Inches(2)}, 'props': props_for(schema)},
                    {'component_id': labels[0]['component_id'], 'variant': 'compact', 'position_emu': {'x': Inches(6.4), 'y': Inches(2)}, 'props': props_for(compact)}]}]}
    binding_path = folder / 'bindings.json'; w.write_json(binding_path, bindings)
    plan_path = folder / 'plan.json'; r.make_plan(library, template_id, binding_path, plan_path)
    source.rename(source.with_name('moved-original.pptx'))
    assert r.ingest(source.with_name('moved-original.pptx'), library)['cache_reused']
    output = folder / 'filled.pptx'; audit = w.apply(first['source_pptx'], plan_path, output)
    assert audit['validation']['passed']
    data = w.entries(output); ref = w.refs(output)[0]; root = w.xml(data[ref.part_name])
    groups = root.xpath('./p:cSld/p:spTree/p:grpSp', namespaces=w.NS); assert len(groups) == 2
    for group_index, group in enumerate(groups):
        assert 'Static template brand' in group.xpath('.//a:t/text()', namespaces=w.NS)
        image_rid = group.xpath('.//p:pic/p:blipFill/a:blip/@r:embed', namespaces=w.NS)[0]
        rel = next(v for v in w.xml(data[w.rels_name(ref.part_name)]) if v.get('Id') == image_rid)
        import io
        with Image.open(io.BytesIO(data[w.resolve(ref.part_name, rel.get('Target'))])) as image:
            assert image.convert('RGB').getpixel((0, 0)) == ((186, 83, 29) if group_index == 0 else (49, 99, 117))
    source_package = w.entries(first['source_pptx']); original_root = w.xml(source_package[w.refs(first['source_pptx'])[0].part_name])
    for ident, obj in w.objects(original_root).items():
        assert w.fingerprint(obj, ident == '3') == w.fingerprint(w.objects(root)[ident], ident == '3')
    ids = root.xpath('.//p:cNvPr/@id', namespaces=w.NS); assert len(ids) == len(set(ids))
    assert w.sha(first['source_pptx']) == template_id
    data_bindings = {'registry_sha256': registry_hash, 'material_source': 'Synthetic chart and table data', 'slides': [{
        'source_slide': 4, 'chart_edits': [{'chart_id': 's04_ch2', 'categories': ['New A', 'New B'], 'series': [{'name': 'Updated', 'values': [22, 33.5]}]}],
        'table_edits': [{'table_id': 's04_tbl3', 'cells': [{'row': 0, 'col': 0, 'text': 'New table label'}]}]}]}
    w.write_json(folder / 'data-bindings.json', data_bindings)
    r.make_plan(library, template_id, folder / 'data-bindings.json', folder / 'data-plan.json')
    data_output = folder / 'data-filled.pptx'; assert w.apply(first['source_pptx'], folder / 'data-plan.json', data_output)['validation']['passed']
    edited_package = w.entries(data_output)
    assert any(b'33.5' in payload for name, payload in edited_package.items() if name.startswith('ppt/charts/') and name.endswith('.xml'))
    negative = []
    def reject(name, action):
        try:
            action()
        except (ValueError, OSError):
            negative.append(name)
        else:
            raise AssertionError('Not rejected: ' + name)
    def bad_bindings(name, mutate):
        value = copy.deepcopy(bindings); mutate(value); path = folder / (name + '.json'); w.write_json(path, value)
        reject(name, lambda: r.make_plan(library, template_id, path, folder / (name + '-plan.json')))
        assert not (folder / (name + '-plan.json')).exists()
    bad_bindings('missing_required', lambda d: d['slides'][0]['components'][0]['props'].pop(next(iter(d['slides'][0]['components'][0]['props']))))
    bad_bindings('unknown_parameter', lambda d: d['slides'][0]['components'][0]['props'].update(unknown='x'))
    rich_key = next(s['slot_id'] for s in schema['slots'] if s['kind'] == 'text' and not s['accepts_plain_text'])
    bad_bindings('lost_empty_run', lambda d: d['slides'][0]['components'][0]['props'][rich_key].update(node_texts=['Our ', 'finding']))
    bad_bindings('stale_registry', lambda d: d.update(registry_sha256='0' * 64))
    bad_bindings('unknown_variant', lambda d: d['slides'][0]['components'][0].update(variant='invented'))
    for name, value in [('empty_variant', ''), ('array_variant', []), ('boolean_variant', False), ('numeric_variant', 0)]:
        bad_bindings(name, lambda d, v=value: d['slides'][0]['components'][0].update(variant=v))
    bad_bindings('unsupported_base_style', lambda d: d['slides'][0].update(replacements=[{'shape_id': '2', 'text': 'x', 'font': 'unwanted'}]))
    bad_bindings('unsupported_base_image_style', lambda d: d['slides'][0].update(image_edits=[{'shape_id': '2', 'path': str(replacement), 'width': 100}]))
    for name, value in [('null_chart', None), ('string_chart', '2'), ('boolean_chart', True), ('nan_chart', float('nan')), ('infinite_chart', float('inf'))]:
        bad_bindings(name, lambda d, v=value: d.update(slides=[{'source_slide': 4, 'chart_edits': [{'chart_id': 's04_ch2', 'categories': ['A'], 'series': [{'name': 'Invalid', 'values': [v]}]}]}]))
    bad_bindings('empty_chart_categories', lambda d: d.update(slides=[{'source_slide': 4, 'chart_edits': [{'chart_id': 's04_ch2', 'categories': [], 'series': [{'name': 'Invalid', 'values': []}]}]}]))
    bad_bindings('invalid_position', lambda d: d['slides'][0]['components'][0].update(position_emu={'x': -1, 'y': 0}))
    bad_bindings('unknown_component', lambda d: d['slides'][0]['components'][0].update(component_id='s01_sh999'))
    reject('existing_plan', lambda: r.make_plan(library, template_id, binding_path, plan_path))
    tampered = w.read_json(plan_path); tampered['slides'][0]['borrow_objects'][0]['replacements'][0]['node_texts'][0] = 'Changed '
    w.write_json(folder / 'tampered-plan.json', tampered)
    reject('edited_bound_plan', lambda: w.apply(first['source_pptx'], folder / 'tampered-plan.json', folder / 'tampered.pptx'))
    old_image = replacement.read_bytes(); Image.new('RGB', (300, 160), '#000000').save(replacement)
    reject('changed_replacement_image', lambda: w.apply(first['source_pptx'], plan_path, folder / 'changed-image.pptx'))
    assert not (folder / 'changed-image.pptx').exists()
    replacement.write_bytes(old_image)
    loaded = r.load(library, template_id); picture = next((loaded['root'] / 'previews').glob('slide-*.png'))
    saved = picture.read_bytes(); picture.write_bytes(b'corrupt')
    reject('corrupt_preview', lambda: r.load(library, template_id)); picture.write_bytes(saved)
    cached_source = Path(first['source_pptx']); saved = cached_source.read_bytes(); cached_source.write_bytes(b'corrupt')
    reject('corrupt_source', lambda: r.load(library, template_id)); cached_source.write_bytes(saved)
    bad_labels = w.read_json(annotations); next(iter(bad_labels['components'][0]['slots'].values())).update(static=True, reason='')
    w.write_json(folder / 'bad-labels.json', bad_labels)
    reject('static_without_reason', lambda: r.ingest(cached_source, library, folder / 'bad-labels.json', previews))
    assert r.load(library, template_id)['registry_sha256'] == registry_hash
    reject('traversal_template', lambda: r.load(library, '../escape'))
    unseen = next(c['component_id'] for c in loaded['registry']['components'] if not c['reviewed'])
    reject('unreviewed_schema', lambda: r.parameter_schema(library, template_id, unseen))
    migrated = r.ingest(cached_source, folder / 'legacy-library', previews=previews, catalog_path=loaded['root'] / 'catalog.json')
    assert migrated['registry_sha256'] == registry_hash
    # A common image extension must not be advertised as editable if the engine rejects it.
    extended = w.entries(cached_source); er = w.xml(extended[w.refs(cached_source)[1].part_name])
    blip = er.xpath('.//p:pic/p:blipFill/a:blip', namespaces=w.NS)[0]
    ext_list = w.X.SubElement(blip, f'{{{w.A}}}extLst')
    w.X.SubElement(ext_list, f'{{{w.A}}}ext', uri='{TEST-LOCAL-DPI}')
    extended[w.refs(cached_source)[1].part_name] = w.dump_xml(er)
    extended_path = folder / 'extended-template.pptx'; w.save_package(extended_path, extended)
    extended_catalog = components.build(extended_path, folder / 'extended-catalog.json')
    extended_card = next(c for c in extended_catalog['components'] if c['component_id'] == labels[0]['component_id'])
    assert extended_card['image_slots'] and not extended_card['image_slots'][0]['edit_supported']
    # Two genuine processes compete for a fresh template entry and produce one valid cache.
    concurrent_library = folder / 'concurrent-library'
    command = [sys.executable, str(Path(r.__file__)), '--library', str(concurrent_library), 'ingest', str(cached_source), '--annotations', str(annotations), '--previews', str(previews)]
    workers = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8') for _ in range(2)]
    for worker in workers:
        stdout, stderr = worker.communicate(timeout=45)
        assert worker.returncode == 0, (stdout, stderr)
    assert r.load(concurrent_library, template_id)['registry_sha256'] == registry_hash
    assert len(list((concurrent_library / 'templates' / template_id / 'revisions').iterdir())) == 1
    plan_command = [sys.executable, str(Path(r.__file__)), '--library', str(library), 'plan', template_id, str(binding_path), '-o', str(folder / 'concurrent-plan.json')]
    plan_workers = [subprocess.Popen(plan_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8') for _ in range(2)]
    for worker in plan_workers:
        worker.communicate(timeout=45)
    assert sorted(worker.returncode for worker in plan_workers) == [0, 1]
    r.verify_plan_binding(w.read_json(folder / 'concurrent-plan.json'))
    summary = {'passed': True, 'negative_cases': negative, 'output': str(output), 'template_id': template_id,
               'checks': ['deduplicated full cache', 'no repeated analysis', 'source moved', 'two-process ingestion and exclusive plan publication', 'legacy catalog migration', 'real source variant',
                          'strict required schemas and rich empty runs', 'static decoration preserved', 'group image fill', 'base page unchanged', 'bound plan integrity']}
    w.write_json(folder / 'test-results.json', summary); print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--output', required=True)
    run(parser.parse_args().output)
