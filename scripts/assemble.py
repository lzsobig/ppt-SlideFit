#!/usr/bin/env python3
"""Combine already-filled decks, recursively retaining each source master/theme."""
from __future__ import annotations
import argparse
import copy
import posixpath
from pathlib import Path
from lxml import etree as X
from workbench import CT, NS, P, R, REL, dump_xml, entries, refs, rels_name, resolve, save_package, validate, write_json, sha


def assemble(inputs, output):
    output = Path(output).resolve()
    inputs = [Path(p).resolve() for p in inputs]
    if not inputs or output.exists() or output in inputs:
        raise ValueError('Provide source decks and a new output path')
    data = entries(inputs[0])
    pres = X.fromstring(data['ppt/presentation.xml'])
    rels = X.fromstring(data['ppt/_rels/presentation.xml.rels'])
    types = X.fromstring(data['[Content_Types].xml'])
    size = pres.find(f'{{{P}}}sldSz')
    slist = pres.find(f'{{{P}}}sldIdLst')
    if slist is None:
        raise ValueError('Base deck has no slide list')
    mlist = pres.find(f'{{{P}}}sldMasterIdLst')
    if mlist is None:
        mlist = X.Element(f'{{{P}}}sldMasterIdLst'); pres.insert(0, mlist)
    next_slide_id = max((int(n.get('id')) for n in slist), default=255) + 1
    # PowerPoint shares one ID space across masters AND their layout IDs.
    # Duplicate IDs here can pass XML/relationship checks yet make Office reject the file.
    master_layout_ids = [int(n.get('id')) for n in mlist]
    for part, payload in data.items():
        if part.startswith('ppt/slideMasters/') and part.endswith('.xml'):
            master_layout_ids.extend(int(n.get('id')) for n in X.fromstring(payload).findall(f'{{{P}}}sldLayoutIdLst/{{{P}}}sldLayoutId'))
    next_master_id = max(master_layout_ids, default=2147483647) + 1
    mapping = [{'source': str(inputs[0]), 'slide': r.index} for r in refs(inputs[0])]
    for deck_index, path in enumerate(inputs[1:], 1):
        source = entries(path)
        spres = X.fromstring(source['ppt/presentation.xml'])
        if spres.find(f'{{{P}}}embeddedFontLst') is not None:
            raise ValueError('Source embeds fonts at presentation level; merge in PowerPoint with font verification')
        ssize = spres.find(f'{{{P}}}sldSz')
        if ssize is None or size is None or any(ssize.get(k) != size.get(k) for k in ['cx', 'cy']):
            raise ValueError('Cross-template decks must have identical slide dimensions; no automatic rescaling')
        # Global section/show graphs are not safely portable through a slide-only merge.
        if spres.find(f'{{{P}}}custShowLst') is not None or spres.find(f'{{{P}}}extLst') is not None:
            raise ValueError('Source has custom shows/presentation extensions; use PowerPoint with explicit verification')
        for name in source:
            if name.startswith(('ppt/comments/', 'ppt/commentAuthors', 'ppt/persons/')):
                raise ValueError('Comment/person metadata requires explicit handling before merging')
        stypes = X.fromstring(source['[Content_Types].xml'])
        overrides = {n.get('PartName').lstrip('/'): n.get('ContentType') for n in stypes if X.QName(n).localname == 'Override'}
        defaults = {n.get('Extension'): n.get('ContentType') for n in stypes if X.QName(n).localname == 'Default'}
        imported = {}

        def add_type(old, new):
            content_type = overrides.get(old) or defaults.get(old.rsplit('.', 1)[-1])
            if not content_type:
                raise ValueError(f'Missing content type: {old}')
            X.SubElement(types, f'{{{CT}}}Override', PartName='/' + new, ContentType=content_type)

        def import_part(old):
            nonlocal next_master_id
            if old in imported:
                return imported[old]
            if old not in source:
                raise ValueError(f'Missing source part {old}')
            directory, filename = posixpath.split(old)
            new = posixpath.join(directory, f'wb{deck_index}_{filename}')
            if new in data:
                raise ValueError(f'Part collision: {new}')
            imported[old] = new
            data[new] = source[old]
            if overrides.get(old, '').endswith('slideMaster+xml'):
                master = X.fromstring(data[new])
                for layout_id in master.findall(f'{{{P}}}sldLayoutIdLst/{{{P}}}sldLayoutId'):
                    layout_id.set('id', str(next_master_id))
                    next_master_id += 1
                data[new] = dump_xml(master)
            add_type(old, new)
            old_rels = rels_name(old)
            if old_rels in source:
                rr = X.fromstring(source[old_rels])
                for rel in rr:
                    if rel.get('TargetMode') == 'External':
                        continue
                    target = resolve(old, rel.get('Target'))
                    mapped = import_part(target)
                    rel.set('Target', posixpath.relpath(mapped, posixpath.dirname(new)))
                data[rels_name(new)] = dump_xml(rr)
            return new

        def add_presentation_rel(part, kind):
            rid = f'rIdWorkbench{len(rels) + 1}'
            while any(r.get('Id') == rid for r in rels):
                rid += 'x'
            X.SubElement(rels, f'{{{REL}}}Relationship', Id=rid, Type=R + '/' + kind, Target=posixpath.relpath(part, 'ppt'))
            return rid

        # Custom table styles are presentation-global, not reachable from slides.
        src_pres_rels = X.fromstring(source['ppt/_rels/presentation.xml.rels'])
        table_rel = next((r for r in src_pres_rels if r.get('Type', '').endswith('/tableStyles')), None)
        if table_rel is not None:
            old_table_part = resolve('ppt/presentation.xml', table_rel.get('Target'))
            old_styles = X.fromstring(source[old_table_part])
            base_rel = next((r for r in rels if r.get('Type', '').endswith('/tableStyles')), None)
            if base_rel is None:
                new_styles = import_part(old_table_part)
                add_presentation_rel(new_styles, 'tableStyles')
            else:
                base_part = resolve('ppt/presentation.xml', base_rel.get('Target'))
                base_styles = X.fromstring(data[base_part])
                for style in old_styles:
                    ident = style.get('styleId')
                    existing = next((s for s in base_styles if s.get('styleId') == ident), None)
                    if existing is not None:
                        # Compare semantic trees, ignoring namespace prefixes.
                        from workbench import fingerprint
                        if fingerprint(existing) != fingerprint(style):
                            raise ValueError(f'Conflicting global table style {ident}; do not silently replace it')
                    else:
                        base_styles.append(copy.deepcopy(style))
                data[base_part] = dump_xml(base_styles)

        source_slides = refs(path)
        visible_parts = {r.part_name for r in source_slides}
        for ref in source_slides:
            new = import_part(ref.part_name)
            if table_rel is not None and old_styles.get('def'):
                imported_slide = X.fromstring(data[new])
                for table in imported_slide.xpath('//a:tbl', namespaces=NS):
                    props = table.find(f'{{{NS["a"]}}}tblPr')
                    if props is None:
                        props = X.Element(f'{{{NS["a"]}}}tblPr')
                        table.insert(0, props)
                    style_id = props.find(f'{{{NS["a"]}}}tableStyleId')
                    if style_id is None:
                        style_id = X.SubElement(props, f'{{{NS["a"]}}}tableStyleId')
                    if not style_id.text or not style_id.text.strip():
                        style_id.text = old_styles.get('def')
                data[new] = dump_xml(imported_slide)
            rid = add_presentation_rel(new, 'slide')
            X.SubElement(slist, f'{{{P}}}sldId', id=str(next_slide_id), attrib={f'{{{R}}}id': rid})
            next_slide_id += 1
            mapping.append({'source': str(path), 'slide': ref.index})
        for old, new in imported.items():
            ctype = overrides.get(old, '')
            if ctype.endswith('slideMaster+xml'):
                rid = add_presentation_rel(new, 'slideMaster')
                X.SubElement(mlist, f'{{{P}}}sldMasterId', id=str(next_master_id), attrib={f'{{{R}}}id': rid})
                next_master_id += 1
            if ctype.endswith('slide+xml') and old not in visible_parts:
                raise ValueError('Imported links refer to unselected slides; resolve the links explicitly')
    # Sections/custom shows in the base are index-sensitive after assembly.
    if len(inputs) > 1 and (pres.find(f'{{{P}}}custShowLst') is not None or pres.find(f'{{{P}}}extLst') is not None):
        raise ValueError('Base has custom shows/presentation extensions; use PowerPoint with explicit verification')
    data['ppt/presentation.xml'] = dump_xml(pres)
    data['ppt/_rels/presentation.xml.rels'] = dump_xml(rels)
    data['[Content_Types].xml'] = dump_xml(types)
    # Do not publish a structurally invalid file.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / 'assembled.pptx'; save_package(candidate, data)
        check = validate(candidate)
        if not check['passed']:
            raise ValueError(str(check['errors']))
        if output.with_suffix('.assembly.json').exists():
            raise ValueError('Assembly audit output already exists')
        from workbench import publish_package
        publish_package(output, data)
    report = {'output': str(output), 'sha256': sha(output), 'mapping': mapping, 'validation': validate(output), 'visual_review': 'required; source themes retained separately'}
    from workbench import write_new_json
    write_new_json(output.with_suffix('.assembly.json'), report)
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs', nargs='+'); p.add_argument('-o', '--output', required=True)
    args = p.parse_args()
    print(__import__('json').dumps(assemble(args.inputs, args.output), ensure_ascii=False, indent=2))
