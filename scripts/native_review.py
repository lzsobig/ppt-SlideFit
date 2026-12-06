"""Output-page navigation, notes, and read-back for native template fill."""
from collections import defaultdict
import io
import posixpath
import re
from xml.etree import ElementTree
import zipfile

import workbench as w
from template_fill_pptx.chart_fill import _first_workbook_sheet, _find_chart_workbook_rel
from template_fill_pptx.chart_read import read_chart_data
from template_fill_pptx.ooxml import _xml_bytes
from template_fill_pptx.package import _prune_unreferenced_parts
from template_fill_pptx.selectors import _table_cell_text
from template_fill_pptx.text_fill import _set_container_text


P, A, R, REL = w.P, w.A, w.R, w.REL
RID = f'{{{R}}}id'
PRESENTATION = 'ppt/presentation.xml'
CONTENT_TYPES = '[Content_Types].xml'
PLACEHOLDER = re.compile(r'\b(?:lorem ipsum|click to (?:add|edit) (?:title|text|subtitle))\b|\{\{[^{}]+\}\}|单击此处(?:添加|编辑)(?:标题|文本|副标题)', re.I)


def rels(data, part):
    name = w.rels_name(part)
    if name in data:
        return w.xml(data[name])
    return w.X.Element(f'{{{REL}}}Relationships', nsmap={None: REL})


def relation(root, kind):
    return next((r for r in root if r.get('Type', '') == f'{R}/{kind}'), None)


def add_relation(root, owner, target, kind):
    used = {r.get('Id') for r in root}
    index = 1
    while f'rId{index}' in used:
        index += 1
    rid = f'rId{index}'
    w.X.SubElement(root, f'{{{REL}}}Relationship', Id=rid, Type=f'{R}/{kind}',
                   Target=posixpath.relpath(target, posixpath.dirname(owner)))
    return rid


def link_nodes(root):
    return root.xpath('.//a:hlinkClick[@r:id] | .//a:hlinkMouseOver[@r:id]', namespaces=w.NS)


def slide_targets(root, links, part):
    active = {n.get(RID) for n in link_nodes(root)}
    targets = {r.get('Id'): w.resolve(part, r.get('Target')) for r in links
               if r.get('Id') in active and r.get('Type') == f'{R}/slide'
               and r.get('TargetMode') != 'External'}
    for node in link_nodes(root):
        if node.get('action', '').casefold() == 'ppaction://hlinksldjump' and node.get(RID) not in targets:
            raise ValueError(f'Invalid slide jump in {part}: {node.get(RID)}')
    return targets


def navigation_plan(source, source_refs, slides):
    """Resolve each inherited jump against final page numbers, before cloning."""
    by_part = {ref.part_name: ref.index for ref in source_refs}
    positions = defaultdict(list)
    for number, page in enumerate(slides, 1):
        positions[int(page['source_slide'])].append(number)
    result = []
    for number, page in enumerate(slides, 1):
        original = source_refs[int(page['source_slide']) - 1]
        part = original.part_name
        targets = slide_targets(w.xml(source[part]), rels(source, part), part)
        overrides = page.get('slide_links', {})
        if not isinstance(overrides, dict) or set(overrides) - set(targets):
            raise ValueError(f'Output page {number}: slide_links must identify existing slide jump relationship IDs')
        mapped = {}
        for rid, target in targets.items():
            if rid in overrides:
                destination = overrides[rid]
                if destination is not None and (type(destination) is not int or not 1 <= destination <= len(slides)):
                    raise ValueError(f'Output page {number} {rid}: set the destination to a valid output page or null')
            else:
                choices = positions.get(by_part.get(target), [])
                if len(choices) != 1:
                    raise ValueError(f'Output page {number} {rid}: source jump target {by_part.get(target)} has '
                                     f'output pages {choices}; set slide_links[{rid!r}] to an output page or null')
                destination = choices[0]
            mapped[rid] = destination
        result.append(mapped)
    return result


def apply_navigation(data, root, part, output_refs, destinations):
    links = rels(data, part)
    for rel in list(links):
        rid = rel.get('Id')
        if rid not in destinations:
            continue
        target = destinations[rid]
        if target is None:
            for node in link_nodes(root):
                if node.get(RID) == rid:
                    node.getparent().remove(node)
            links.remove(rel)
        else:
            rel.set('Target', posixpath.relpath(output_refs[target - 1].part_name, posixpath.dirname(part)))
    data[w.rels_name(part)] = w.dump_xml(links)


def new_part(data, prefix):
    index = 1
    while f'{prefix}{index}.xml' in data or w.rels_name(f'{prefix}{index}.xml') in data:
        index += 1
    return f'{prefix}{index}.xml'


def add_override(data, part, kind):
    root = w.xml(data[CONTENT_TYPES])
    w.X.SubElement(root, f'{{{w.CT}}}Override', PartName=f'/{part}',
                   ContentType=f'application/vnd.openxmlformats-officedocument.presentationml.{kind}+xml')
    data[CONTENT_TYPES] = w.dump_xml(root)


def element(parent, qualified_name, **attributes):
    ns, name = qualified_name.split(':')
    return w.X.SubElement(parent, f'{{{w.NS[ns]}}}{name}', **attributes)


def notes_root(kind):
    root = w.X.Element(f'{{{P}}}{kind}', nsmap={'p': P, 'a': A, 'r': R})
    tree = element(element(root, 'p:cSld'), 'p:spTree')
    nv = element(tree, 'p:nvGrpSpPr')
    element(nv, 'p:cNvPr', id='1', name='')
    element(nv, 'p:cNvGrpSpPr')
    element(nv, 'p:nvPr')
    element(tree, 'p:grpSpPr')
    return root, tree


def notes_master(data):
    pres_rels = rels(data, PRESENTATION)
    existing = relation(pres_rels, 'notesMaster')
    if existing is not None:
        master = w.resolve(PRESENTATION, existing.get('Target'))
        if master not in data:
            raise ValueError('Missing existing notes master')
        return master
    themes = sorted(n for n in data if n.startswith('ppt/theme/') and n.endswith('.xml') and '/_rels/' not in n)
    if not themes:
        raise ValueError('A package theme is required to create speaker notes')
    part = new_part(data, 'ppt/notesMasters/notesMaster')
    root, _ = notes_root('notesMaster')
    element(root, 'p:clrMap', bg1='lt1', tx1='dk1', bg2='lt2', tx2='dk2', hlink='hlink', folHlink='folHlink',
            **{f'accent{i}': f'accent{i}' for i in range(1, 7)})
    data[part] = w.dump_xml(root)
    links = rels(data, part)
    add_relation(links, part, themes[0], 'theme')
    data[w.rels_name(part)] = w.dump_xml(links)
    rid = add_relation(pres_rels, PRESENTATION, part, 'notesMaster')
    data[w.rels_name(PRESENTATION)] = w.dump_xml(pres_rels)
    pres = w.xml(data[PRESENTATION])
    ids = w.X.Element(f'{{{P}}}notesMasterIdLst')
    element(ids, 'p:notesMasterId', **{RID: rid})
    anchor = pres.find(f'{{{P}}}sldMasterIdLst')
    pres.insert(pres.index(anchor) + 1 if anchor is not None else 0, ids)
    data[PRESENTATION] = w.dump_xml(pres)
    add_override(data, part, 'notesMaster')
    return part


def make_notes_body(tree, data):
    shape = element(tree, 'p:sp')
    nv = element(shape, 'p:nvSpPr')
    ids = [int(ident) for ident in tree.xpath('.//p:cNvPr/@id', namespaces=w.NS)]
    element(nv, 'p:cNvPr', id=str(max(ids, default=0) + 1), name='Notes Placeholder')
    element(nv, 'p:cNvSpPr')
    element(element(nv, 'p:nvPr'), 'p:ph', type='body', idx='1')
    props = element(shape, 'p:spPr')
    size = w.xml(data[PRESENTATION]).find(f'{{{P}}}notesSz')
    width, height = (int(size.get('cx')), int(size.get('cy'))) if size is not None else (6858000, 9144000)
    transform = element(props, 'a:xfrm')
    element(transform, 'a:off', x=str(width // 10), y=str(height // 2))
    element(transform, 'a:ext', cx=str(width * 8 // 10), cy=str(height * 4 // 10))
    body = element(shape, 'p:txBody')
    element(body, 'a:bodyPr')
    element(body, 'a:lstStyle')
    return body


def note_text(root):
    return '\n'.join(''.join(p.xpath('.//a:t/text()', namespaces=w.NS))
                     for p in root.xpath('.//p:sp[p:nvSpPr/p:nvPr/p:ph[@type="body"]]/p:txBody/a:p', namespaces=w.NS))


def read_notes(data, part):
    rel = relation(rels(data, part), 'notesSlide')
    return note_text(w.xml(data[w.resolve(part, rel.get('Target'))])) if rel is not None else ''


def apply_notes(data, slide, text):
    links = rels(data, slide)
    existing = relation(links, 'notesSlide')
    if not text:
        if existing is not None:
            links.remove(existing)
            data[w.rels_name(slide)] = w.dump_xml(links)
        return
    if existing is None:
        master = notes_master(data)
        part = new_part(data, 'ppt/notesSlides/notesSlide')
        root, tree = notes_root('notes')
        element(element(root, 'p:clrMapOvr'), 'a:masterClrMapping')
        note_links = rels(data, part)
        add_relation(note_links, part, master, 'notesMaster')
        add_relation(note_links, part, slide, 'slide')
        data[w.rels_name(part)] = w.dump_xml(note_links)
        add_relation(links, slide, part, 'notesSlide')
        data[w.rels_name(slide)] = w.dump_xml(links)
        add_override(data, part, 'notesSlide')
    else:
        part = w.resolve(slide, existing.get('Target'))
        root = w.xml(data[part])
        tree = root.find(f'{{{P}}}cSld/{{{P}}}spTree')
    bodies = root.xpath('.//p:sp[p:nvSpPr/p:nvPr/p:ph[@type="body"]]/p:txBody', namespaces=w.NS)
    if len(bodies) > 1:
        raise ValueError('Multiple speaker-notes body placeholders')
    body = bodies[0] if bodies else make_notes_body(tree, data)
    for paragraph in body.findall(f'{{{A}}}p'):
        body.remove(paragraph)
    for line in text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        element(element(element(body, 'a:p'), 'a:r'), 'a:t').text = line
    data[part] = w.dump_xml(root)


def prune(data):
    root = ElementTree.fromstring(data[CONTENT_TYPES])
    _prune_unreferenced_parts(data, root)
    data[CONTENT_TYPES] = _xml_bytes(root)


def workbook_matches(data, chart_part, edit, required):
    rel = _find_chart_workbook_rel(ElementTree.fromstring(w.dump_xml(rels(data, chart_part))))
    if rel is None:
        # Some classic charts only have literal caches, without a linked workbook.
        return not required and not w.xml(data[chart_part]).xpath('.//c:externalData', namespaces=w.NS)
    if rel.get('TargetMode') == 'External':
        return False
    with zipfile.ZipFile(io.BytesIO(data[w.resolve(chart_part, rel.get('Target'))])) as book:
        book_data = {key: book.read(key) for key in book.namelist()}
    sheet = w.xml(book_data[_first_workbook_sheet(book_data) or 'xl/worksheets/sheet1.xml'])
    cells = sheet.xpath('./*[local-name()="sheetData"]/*[local-name()="row"]')
    actual = [[''.join(cell.xpath('.//*[local-name()="t" or local-name()="v"]/text()')) for cell in row]
              for row in cells]
    series = edit['series']
    expected = [['Category', *[str(s.get('name', f'系列{i}')) for i, s in enumerate(series, 1)]]]
    expected.extend([str(c), *[str(s['values'][i]) for s in series]] for i, c in enumerate(edit['categories']))
    return actual == expected


def picture_bytes(data, part, node):
    rid = w.blip_fill_node(node).find(f'{{{A}}}blip').get(f'{{{R}}}embed')
    rel = next(r for r in rels(data, part) if r.get('Id') == rid and r.get('Type') == f'{R}/image')
    return data[w.resolve(part, rel.get('Target'))]


def chart_part(data, slide, node):
    rid = node.xpath('.//c:chart/@r:id', namespaces=w.NS)[0]
    rel = next(r for r in rels(data, slide) if r.get('Id') == rid and r.get('Type') == f'{R}/chart')
    return w.resolve(slide, rel.get('Target'))


def has_workbook(data, part):
    return _find_chart_workbook_rel(ElementTree.fromstring(w.dump_xml(rels(data, part)))) is not None


def planned_errors(data, ref, root, item, source, original, plan_dir):
    errors = []
    source_root = w.xml(source[original.part_name])
    for edit in item.get('replacements', []):
        node = w.target_object(root, edit, int(item['source_slide']))
        actual = [n.text or '' for n in node.xpath('./p:txBody//a:t | ./a:txBody//a:t', namespaces=w.NS)]
        expected = edit['node_texts'] if 'node_texts' in edit else edit['text'].split('\n')
        if actual != expected:
            errors.append({'kind': 'text_mismatch', 'shape_id': edit.get('shape_id') or edit.get('slot_id')})
    for edit in item.get('table_edits', []):
        ident = edit.get('shape_id') or edit['table_id'].split('_tbl')[-1]
        selector = {'shape_id': ident}
        node = w.target_object(root, selector, original.index)
        template_node = w.target_object(source_root, selector, original.index)
        rows = node.xpath('.//a:tbl/a:tr', namespaces=w.NS)
        template_rows = template_node.xpath('.//a:tbl/a:tr', namespaces=w.NS)
        for cell in edit['cells']:
            row, col = int(cell['row']), int(cell['col'])
            value = rows[row].findall(f'{{{A}}}tc')[col]
            expected = ElementTree.fromstring(w.X.tostring(template_rows[row].findall(f'{{{A}}}tc')[col]))
            _set_container_text(expected, _table_cell_text(cell))
            observed_text = [n.text or '' for n in value.iter(f'{{{A}}}t')]
            if observed_text != [n.text or '' for n in expected.iter(f'{{{A}}}t')]:
                errors.append({'kind': 'table_mismatch', 'shape_id': ident, 'cell': [row, col]})
    if plan_dir is not None and item.get('image_edits'):
        scratch = source.copy()
        for edit in item['image_edits']:
            w.replace_image(scratch, original.part_name, source_root, dict(edit, _source_slide=original.index), plan_dir)
            expected_node = w.target_object(source_root, edit, original.index)
            actual_node = w.target_object(root, edit, original.index)
            boxes = './a:srcRect | ./a:stretch/a:fillRect'
            def crop_signature(node):
                return [dict(box.attrib) for box in w.blip_fill_node(node).xpath(boxes, namespaces=w.NS)]
            if (picture_bytes(scratch, original.part_name, expected_node) != picture_bytes(data, ref.part_name, actual_node)
                    or crop_signature(expected_node) != crop_signature(actual_node)):
                errors.append({'kind': 'picture_mismatch', 'shape_id': edit.get('shape_id') or edit.get('slot_id')})
    for edit in item.get('chart_edits', []):
        ident = edit.get('shape_id') or edit['chart_id'].split('_ch')[-1]
        selector = {'shape_id': ident}
        node = w.target_object(root, selector, original.index)
        template_node = w.target_object(source_root, selector, original.index)
        part = chart_part(data, ref.part_name, node)
        source_part = chart_part(source, original.part_name, template_node)
        observed = read_chart_data(ElementTree.fromstring(data[part]))
        expected = [{'name': str(s.get('name', f'系列{i}')), 'values': s['values']}
                    for i, s in enumerate(edit['series'], 1)]
        series = [{k: s[k] for k in ('name', 'values')} for s in observed['series']]
        if (observed['categories'] != list(map(str, edit['categories'])) or series != expected
                or not workbook_matches(data, part, edit, required=has_workbook(source, source_part))):
            errors.append({'kind': 'chart_data_mismatch', 'shape_id': ident})
    return errors


def stale_hits(root, terms, scan_placeholders):
    for ident, node in w.objects(root).items():
        texts = node.xpath('./p:txBody/a:p | ./a:txBody/a:p | .//a:tbl//a:txBody/a:p', namespaces=w.NS)
        for paragraph in texts:
            line = ''.join(paragraph.xpath('.//a:t/text()', namespaces=w.NS))
            for term in terms:
                if term.casefold() in line.casefold():
                    yield {'kind': 'stale_text', 'shape_id': ident, 'term': term}
            if scan_placeholders and (match := PLACEHOLDER.search(line)):
                yield {'kind': 'template_placeholder', 'shape_id': ident, 'term': match.group()}


def object_inventory(root, group_ids):
    result = {}
    for ident, node in w.objects(root).items():
        if node.xpath('ancestor-or-self::*[*/p:cNvPr[@hidden="1" or @hidden="true"]]', namespaces=w.NS):
            continue
        if node.tag == f'{{{P}}}pic':
            kind = 'picture'
        elif w.blip_fill_node(node) is not None:
            kind = 'shape_picture_fill'
        elif node.tag == f'{{{P}}}graphicFrame' and node.xpath('.//c:chart', namespaces=w.NS):
            kind = 'chart'
        elif node.tag == f'{{{P}}}graphicFrame' and node.xpath('.//a:tbl', namespaces=w.NS):
            kind = 'table'
        elif node.tag == f'{{{P}}}grpSp' and ident in group_ids:
            kind = 'group'
        else:
            continue
        parents = node.xpath('ancestor::p:grpSp/p:nvGrpSpPr/p:cNvPr/@id', namespaces=w.NS)
        result[ident] = (kind, parents + [ident])
    return result


def audit_visible_objects(original, actual, item, slide, profile=None, purpose=''):
    retained = {**item.get('retained_images', {}), **item.get('retained_data_objects', {})}
    removed = set(item.get('remove_shapes', []))
    before = object_inventory(original, retained.keys() | removed)
    after = object_inventory(actual, retained.keys() | removed)
    edits = {}
    for field, key, marker in [('image_edits', 'slot_id', '_sh'), ('chart_edits', 'chart_id', '_ch'),
                               ('table_edits', 'table_id', '_tbl')]:
        for edit in item.get(field, []):
            edits[str(edit.get('shape_id') or edit[key].split(marker)[-1])] = edit
    research = (profile or item.get('profile')) == 'research'
    result_page = research and bool(re.search(r'结果|实验数据|result|evidence', str(purpose or item.get('role') or item.get('page_use', '')), re.I))
    strict = result_page or 'retained_images' in item or 'retained_data_objects' in item
    audit, errors = [], []
    for ident, (kind, path) in (before | after).items():
        origin = 'template' if ident in before else 'new'
        if ident in item.get('_verified_brand_ids', ()) and ident in after:
            origin, status, reason = 'template', 'replaced', 'planned_brand_replacement'
        elif origin == 'new':
            node = w.objects(actual)[ident]
            names = node.xpath('ancestor-or-self::*/p:nvGrpSpPr/p:cNvPr/@name | ./*/p:cNvPr/@name', namespaces=w.NS)
            if item.get('borrow_objects') and any(n.startswith('Workbench') for n in names):
                origin = 'borrowed'
            status, reason = 'needs_review', origin + '_object'
        elif ident not in after and removed.intersection(path):
            status, reason = 'removed', 'explicit_removal'
        elif ident not in after or removed.intersection(path):
            status, reason = 'unaccounted_template_object', 'unexpected_presence_or_absence'
        elif ident in edits:
            edit = edits[ident]
            status, reason = 'replaced', 'planned_edit'
            if result_page and kind in ('picture', 'shape_picture_fill') and (
                    not edit.get('evidence_id') or not edit.get('asset_sha256') or
                    edit['asset_sha256'] != edit.get('image_sha256')):
                status, reason = 'unaccounted_template_object', 'missing_evidence_binding'
        elif any(retained.get(part) for part in path):
            status, reason = 'retained', next(retained[k] for k in reversed(path) if retained.get(k))
        else:
            status = 'unaccounted_template_object' if strict else 'needs_review'
            reason = 'original_object_without_disposition'
        record = dict(slide=slide, object_id=ident, object_path='/'.join(path), kind=kind,
                      origin=origin, status=status, reason=reason)
        audit.append(record)
        if status == 'unaccounted_template_object':
            errors.append(record)
    return audit, errors


def inherited_title_warnings(data, part, root, item, slide):
    layout_rel = relation(rels(data, part), 'slideLayout')
    if layout_rel is None:
        return []
    layout = w.resolve(part, layout_rel.get('Target'))
    master_rel = relation(rels(data, layout), 'slideMaster')
    if master_rel is None:
        return []
    master = w.xml(data[w.resolve(layout, master_rel.get('Target'))])
    warnings = []
    for ident, node in w.objects(root).items():
        title = node.xpath('./p:nvSpPr/p:nvPr/p:ph[@type="title" or @type="ctrTitle"]', namespaces=w.NS)
        if not title and ident != str(item.get('title_shape_id')):
            continue
        styles = 'titleStyle' if title else 'otherStyle'
        defaults = master.xpath(f'./p:txStyles/p:{styles}/a:lvl1pPr/a:defRPr/@spc', namespaces=w.NS)
        if not defaults or int(defaults[0]) < 200:
            continue
        for run in node.xpath('./p:txBody/a:p/a:r[a:t]', namespaces=w.NS):
            overridden = run.xpath('./a:rPr/@spc | ../a:pPr/a:defRPr/@spc | ../../a:lstStyle/a:lvl1pPr/a:defRPr/@spc', namespaces=w.NS)
            if not overridden:
                warnings.append(dict(slide=slide, object_id=ident, kind='possible_inherited_wide_spacing',
                                     master_spacing=int(defaults[0])))
                break
    return warnings


def readback(path, plan, template, stale_terms=(), *, scan_placeholders=True, plan_dir=None, brief=None):
    from deck_consistency import prepare as prepare_consistency, verify_page as verify_consistency

    structure = w.validate(path)
    data, refs = w.entries(path), w.refs(path)
    source, source_refs = w.entries(template), w.refs(template)
    if plan.get('source_sha256') != w.sha(template):
        raise ValueError('Readback template does not match the fill plan')
    errors = [{'kind': 'structure', 'detail': detail} for detail in structure['errors']]
    slides = plan['slides']
    if len(slides) != len(refs):
        errors.append({'kind': 'page_count', 'expected': len(slides), 'actual': len(refs)})
    output_by_part = {ref.part_name: ref.index for ref in refs}
    navigation = navigation_plan(source, source_refs, slides)
    consistency = prepare_consistency(source, source_refs, plan, plan_dir)
    mapping, object_audit, warnings = [], [], []
    for index, (ref, item, expected_links) in enumerate(zip(refs, slides, navigation), 1):
        root = w.xml(data[ref.part_name])
        original = source_refs[int(item['source_slide']) - 1]
        rule = consistency[index - 1]
        actual_targets = slide_targets(root, rels(data, ref.part_name), ref.part_name)
        actual_links = {rid: output_by_part.get(target, 'outside_presentation') for rid, target in actual_targets.items()}
        page_errors = list(stale_hits(root, stale_terms, scan_placeholders))
        consistency_errors = verify_consistency(data, ref.part_name, root, source, original.part_name, original.index, rule)
        page_errors.extend(consistency_errors)
        context = brief or {}
        messages = context.get('messages', context.get('pages', []))
        message = messages[index-1] if index <= len(messages) else {}
        profile = context.get('profile', plan.get('profile', item.get('profile')))
        disposition = dict(item, _verified_brand_ids=set(rule['brand']) - {error['shape_id'] for error in consistency_errors}) if rule else item
        records, issues = audit_visible_objects(w.xml(source[original.part_name]), root, disposition, index,
                                               profile, message.get('role') or message.get('page_use', ''))
        warnings.extend(inherited_title_warnings(data, ref.part_name, root, item, index))
        object_audit.extend(records)
        page_errors.extend(issues)
        if profile == 'research':
            for ident, node in w.objects(root).items():
                if re.search(r'来源[：:]\s*稿件\s*§', ''.join(node.xpath('./p:txBody//a:t/text()', namespaces=w.NS))):
                    warnings.append(dict(slide=index, object_id=ident, kind='internal_manuscript_reference'))
        source_layout = relation(rels(source, original.part_name), 'slideLayout')
        output_layout = relation(rels(data, ref.part_name), 'slideLayout')
        if (source_layout is None) != (output_layout is None) or (
                source_layout is not None and output_layout is not None
                and w.resolve(original.part_name, source_layout.get('Target'))
                != w.resolve(ref.part_name, output_layout.get('Target'))):
            page_errors.append({'kind': 'source_layout_mismatch', 'source_slide': original.index})
        if actual_links != {rid: p for rid, p in expected_links.items() if p is not None}:
            page_errors.append({'kind': 'slide_navigation_mismatch', 'actual': actual_links, 'expected': expected_links})
        if 'notes' in item:
            expected_notes = item['notes'].replace('\r\n', '\n').replace('\r', '\n')
        else:
            expected_notes = read_notes(source, original.part_name)
        if read_notes(data, ref.part_name) != expected_notes:
            page_errors.append({'kind': 'notes_mismatch'})
        try:
            page_errors.extend(planned_errors(data, ref, root, item, source, original, plan_dir))
        except (IndexError, KeyError, ValueError, StopIteration, zipfile.BadZipFile) as exc:
            page_errors.append({'kind': 'planned_content_missing', 'detail': str(exc)})
        errors.extend(dict(error, page=index) for error in page_errors)
        mapping.append({'output_slide': index, 'source_slide': original.index, 'slide_jumps': actual_links})
    return {'pptx': str(path), 'sha256': w.sha(path), 'slides': len(refs), 'errors': errors,
            'object_audit': object_audit, 'warnings': warnings, 'mapping': mapping, 'passed': not errors, 'visual_review': 'not_performed'}
