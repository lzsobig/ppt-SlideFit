#!/usr/bin/env python3
"""Import compatible template objects through pptx-automizer without rebuilding the target."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import posixpath
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from lxml import etree as X
from component_style import FILL_RGB, RGB, compatibility, explicit_style
from workbench import (A, CT, NS, P, R, REL, dump_xml, entries, fingerprint, objects,
                       read_json, refs, rels_name, replace_text, resolve,
                       save_package, sha, target_object, translate_object, validate, write_json, xml)

BACKEND = Path(__file__).resolve().parents[1] / 'backends/automizer'


def relationship(data, part, suffix):
    rr = xml(data[rels_name(part)])
    matches = [r for r in rr if r.get('Type', '').endswith('/' + suffix) and r.get('TargetMode') != 'External']
    if len(matches) != 1:
        raise ValueError(f'Expected one {suffix} relationship on {part}')
    return resolve(part, matches[0].get('Target'))


def inheritance_signature(data, part):
    """Guard implicit theme, master text styles, color maps and deck defaults."""
    layout = relationship(data, part, 'slideLayout')
    master = relationship(data, layout, 'slideMaster')
    theme = relationship(data, master, 'theme')
    slide = xml(data[part]); master_root = xml(data[master]); pres = xml(data['ppt/presentation.xml'])
    # Slide/layout theme overrides cannot be assumed to match master themes.
    for owner in [part, layout, master]:
        for rel in xml(data[rels_name(owner)]):
            if rel.get('Type', '').endswith('/themeOverride'):
                raise ValueError('Per-slide theme overrides require explicit PowerPoint handling')
    def sig(node):
        return fingerprint(node) if node is not None else None
    theme_assets = []
    if rels_name(theme) in data:
        for rel in xml(data[rels_name(theme)]):
            if rel.get('TargetMode') == 'External':
                raise ValueError('External theme assets cannot be guaranteed during object import')
            asset = resolve(theme, rel.get('Target'))
            theme_assets.append((rel.get('Id'), rel.get('Type'), hashlib.sha256(data[asset]).hexdigest()))
    return (sig(xml(data[theme])), sig(master_root.find(f'{{{P}}}clrMap')),
            sig(master_root.find(f'{{{P}}}txStyles')), sig(pres.find(f'{{{P}}}defaultTextStyle')),
            sig(slide.find(f'{{{P}}}clrMapOvr')), sig(xml(data[layout]).find(f'{{{P}}}clrMapOvr')), tuple(sorted(theme_assets)))


def check_inheritance(target, target_part, source, source_part):
    donor = xml(source['ppt/presentation.xml'])
    destination = xml(target['ppt/presentation.xml'])
    if donor.find(f'{{{P}}}embeddedFontLst') is not None:
        raise ValueError('Donor embeds fonts; single-object import cannot preserve presentation font resources')
    tag = f'{{{P}}}sldSz'
    if any(donor.find(tag).get(k) != destination.find(tag).get(k) for k in ('cx', 'cy')):
        raise ValueError('Different template canvas sizes cannot be imported without rescaling')
    if inheritance_signature(target, target_part) != inheritance_signature(source, source_part):
        raise ValueError('Source theme/font/color-map inheritance differs; reuse a complete source slide instead')


def materialize_styles(package, part, node, options):
    """Resolve donor theme references in a disposable staging copy."""
    layout = relationship(package, part, 'slideLayout')
    master = relationship(package, layout, 'slideMaster')
    theme = xml(package[relationship(package, master, 'theme')])
    colors = theme.find('.//a:themeElements/a:clrScheme', NS)
    fonts = theme.find('.//a:themeElements/a:fontScheme', NS)
    mapping = xml(package[master]).find('p:clrMap', NS)
    for owner in (part, layout):
        override = xml(package[owner]).find('p:clrMapOvr', NS)
        if override is not None:
            custom = override.find('a:overrideClrMapping', NS)
            if custom is not None:
                mapping = custom
            break
    if colors is None or fonts is None or mapping is None:
        raise ValueError('Missing donor theme color/font scheme or color map')
    for clr in node.xpath('.//a:schemeClr', namespaces=NS):
        key = clr.get('val')
        entry = colors.find(f'{{{A}}}{mapping.get(key, key)}')
        if entry is None or not len(entry):
            raise ValueError(f'Unresolved donor scheme color {key}')
        base = entry[0]
        value = base.get('val') if base.tag == f'{{{A}}}srgbClr' else base.get('lastClr')
        if not value or not RGB.fullmatch(value) or len(base):
            raise ValueError(f'Unsupported donor theme color {key}')
        # DrawingML uses the same ordered tint/shade/lum/alpha children on RGB colors.
        clr.tag = f'{{{A}}}srgbClr'
        clr.set('val', value.upper())
    for channel in ('latin', 'ea'):
        override = options.get(channel + '_font')
        if override is not None and (not isinstance(override, str) or not override.strip() or override.startswith('+')):
            raise ValueError(f'Invalid explicit {channel} font')
        for prop in node.xpath('.//a:rPr | .//a:defRPr | .//a:endParaRPr', namespaces=NS):
            font = prop.find(f'{{{A}}}{channel}')
            if font is None and not override:
                continue
            if font is None:
                font = X.Element(f'{{{A}}}{channel}')
                successors = ('ea', 'cs', 'sym', 'hlinkClick', 'hlinkMouseOver', 'rtl', 'extLst') if channel == 'latin' else ('cs', 'sym', 'hlinkClick', 'hlinkMouseOver', 'rtl', 'extLst')
                pos = next((i for i, child in enumerate(prop) if X.QName(child).localname in successors), len(prop))
                prop.insert(pos, font)
            name = override or font.get('typeface', '')
            if name.startswith('+'):
                match = re.fullmatch(r'\+(mj|mn)-(lt|ea)', name)
                if not match:
                    raise ValueError(f'Unsupported donor theme font {name}')
                family = fonts.find('a:' + ('majorFont' if match[1] == 'mj' else 'minorFont'), NS)
                face = family.find('a:' + ('latin' if match[2] == 'lt' else 'ea'), NS)
                name = face.get('typeface') if face is not None else None
                if not name and match[2] == 'ea' and prop.get('lang','').lower() in ('zh-cn','zh-sg'):
                    face = family.find('a:font[@script="Hans"]', NS)
                    name = face.get('typeface') if face is not None else None
            if not name:
                raise ValueError(f'Unresolved {channel} font; specify {channel}_font')
            font.set('typeface', name)


def explicit_native_component(target, source, node):
    """Allow a self-styled text/shape group to cross theme boundaries."""
    drawings = [tuple(xml(pkg['ppt/presentation.xml']).find(f'{{{P}}}sldSz').get(k) for k in ('cx', 'cy'))
                for pkg in (target, source)]
    if drawings[0] != drawings[1]:
        raise ValueError('Explicit native import also requires the same canvas size')
    donor = xml(source['ppt/presentation.xml'])
    if donor.find(f'{{{P}}}embeddedFontLst') is not None:
        raise ValueError('Explicit native import cannot transfer embedded fonts')
    if (X.QName(node).localname not in {'sp', 'grpSp'}
            or node.xpath('.//p:pic | .//p:graphicFrame | .//p:cxnSp | .//p:contentPart | .//p:style | .//p:ph | .//a:fld | .//a:schemeClr | .//a:sysClr', namespaces=NS)
            or any(key.startswith(f'{{{R}}}') for child in node.iter() for key in child.attrib)):
        raise ValueError('Explicit native import requires a self-styled shape/group without themed values or dependencies')
    for shape in node.xpath('self::p:sp | .//p:sp', namespaces=NS):
        if not shape.xpath('./p:spPr/a:noFill | ./p:spPr/a:solidFill | ./p:spPr/a:gradFill', namespaces=NS):
            raise ValueError('Each explicit shape must specify its fill')
        for run in shape.xpath('./p:txBody//a:r[a:t]', namespaces=NS):
            prop = run.find(f'{{{A}}}rPr')
            if prop is None or int(prop.get('sz', '0')) <= 0 or not prop.xpath('./a:solidFill/a:srgbClr', namespaces=NS):
                raise ValueError('Every explicit text run must set size and RGB foreground')
            fonts = [prop.find(f'{{{A}}}{name}') for name in ('latin', 'ea')]
            if any(font is None or not font.get('typeface') or font.get('typeface').startswith('+') for font in fonts):
                raise ValueError('Every explicit text run must name Latin and East Asian fonts')


def import_text(node, item, source_slide, donor):
    edit = registered_text_edit(item, donor) if 'registered_component' in item else item
    if 'text' in edit or 'node_texts' in edit:
        replace_text(node, edit)
    children = edit.get('child_replacements', [])
    if children:
        if item.get('style_policy') != 'explicit_native' or X.QName(node).localname != 'grpSp':
            raise ValueError('Child replacements require explicit native import of a group')
        seen = set()
        for child in children:
            ident = str(child['shape_id'])
            if ident in seen or ident == str(item['shape_id']) or set(child) - {'shape_id', 'text', 'node_texts'}:
                raise ValueError('Duplicate or invalid imported child text target')
            seen.add(ident)
            replace_text(target_object(node, child, source_slide), child)


def apply_fill_colors(node, item):
    colors = item.get('fill_colors', {})
    if not colors:
        return
    if X.QName(node).localname not in {'sp', 'grpSp'} or not isinstance(colors, dict) or any(
            not isinstance(v, str) or not RGB.fullmatch(v) for pair in colors.items() for v in pair):
        raise ValueError('fill_colors needs native shapes and six-digit RGB mappings')
    mapping = {key.upper(): value.upper() for key, value in colors.items()}
    if len(mapping) != len(colors):
        raise ValueError('Repeated source colors in fill_colors')
    found = set()
    for value in node.xpath(FILL_RGB, namespaces=NS):
        old = value.get('val').upper()
        if old in mapping:
            value.set('val', mapping[old])
            found.add(old)
    if found != set(mapping):
        raise ValueError('Fill palette contains a color absent from the selected shape fills')


def check_component_style(donor, destroot, item, data, original_refs):
    variant = copy.deepcopy(donor)
    apply_fill_colors(variant, item)
    report = compatibility(explicit_style(donor), explicit_style(variant), data, destroot, original_refs)
    approval = item.get('style_review')
    if approval is not None and (not isinstance(approval, str) or not approval.strip()):
        raise ValueError('style_review must explain why the distinct accent is appropriate')
    if report['status'] == 'accent_conflict':
        if not approval:
            raise ValueError(
                f"Component accent {report['imported_explicit_style']['fill_rgb']} conflicts with target "
                f"{report['target_fill_rgb']}; map fill_colors or document a deliberate accent in style_review")
        report.update(status='accent_approved', approval=approval.strip())
    return report


def physical_number(part):
    match = re.fullmatch(r'ppt/slides/slide(\d+)\.xml', part)
    if not match:
        raise ValueError('This backend needs standard slideN.xml part names; use the original template as donor')
    return int(match.group(1))


def visual_signature(node):
    node = copy.deepcopy(node)
    for props in node.xpath('.//p:cNvPr', namespaces=NS):
        props.attrib.pop('id', None); props.attrib.pop('name', None)
    for n in node.iter():
        for key in list(n.attrib):
            if key.startswith(f'{{{R}}}'):
                n.set(key, 'RELATIONSHIP')
    return fingerprint(node)


def registered_text_edit(item, source):
    from registry import component_edit, load

    binding = item['registered_component']
    registration = load(binding.get('library'), item['source_sha256'])
    if (registration['revision'] != binding.get('revision')
            or registration['registry_sha256'] != binding.get('registry_sha256')
            or registration['source'] != source):
        raise ValueError('Cross-template component registration changed; review again')
    if 'props' not in item or any(field in item for field in ('text', 'node_texts', 'child_replacements')):
        raise ValueError('Registered imports require props as their only text input')

    def unexpected_image(_):
        raise ValueError('Registered cross-template image slots require whole-page reuse')

    native = component_edit(registration, {'component_id': binding['component_id'], 'props': item['props']},
                            unexpected_image, [])
    if str(item['shape_id']) != native['shape_id'] or item['source_slide'] != native['source_slide']:
        raise ValueError('Registered import must match the reviewed source object')
    edit = {k: native[k] for k in ('text', 'node_texts') if k in native}
    if 'replacements' in native:
        if item.get('style_policy') != 'explicit_native':
            raise ValueError('Registered grouped text requires explicit native style')
        edit['child_replacements'] = native['replacements']
    return edit


def import_objects(target, plan_path, output):
    target, plan_path, output = Path(target).resolve(), Path(plan_path).resolve(), Path(output).resolve()
    if output.exists() or output == target:
        raise ValueError('Use a new output file; original and existing outputs are protected')
    if not (BACKEND / 'node_modules/pptx-automizer/package.json').is_file():
        raise ValueError(f'Optional backend missing: run npm ci --ignore-scripts in {BACKEND}')
    node = shutil.which('node')
    if not node:
        raise ValueError('pptx-automizer requires Node.js 20 or newer')
    plan_bytes = plan_path.read_bytes()
    plan_hash = hashlib.sha256(plan_bytes).hexdigest()
    plan = json.loads(plan_bytes.decode('utf-8-sig'))
    if plan.get('source_sha256') != sha(target):
        raise ValueError('Missing/stale target source_sha256')
    imports = plan.get('imports')
    if not isinstance(imports, list) or not imports:
        raise ValueError('Provide a nonempty imports list')
    original, original_refs = entries(target), refs(target)
    data = dict(original)
    types = xml(data['[Content_Types].xml'])
    audit = []
    with tempfile.TemporaryDirectory(prefix='ppt-object-import-') as tmp:
        tmp = Path(tmp)
        for index, item in enumerate(imports):
            source = (plan_path.parent / item['from_pptx']).resolve()
            if source == output or item.get('source_sha256') != sha(source):
                raise ValueError('Missing/stale donor source_sha256 or donor/output conflict')
            source_data, source_refs = entries(source), refs(source)
            destination_slide, source_slide = int(item['destination_slide']), int(item['source_slide'])
            if not 1 <= destination_slide <= len(original_refs) or not 1 <= source_slide <= len(source_refs):
                raise ValueError('Source/destination slide is outside its deck')
            destpart, srcpart = original_refs[destination_slide - 1].part_name, source_refs[source_slide - 1].part_name
            source_root = xml(source_data[srcpart])
            donor = target_object(source_root, item, source_slide)
            policy = item.get('style_policy', 'inheritance')
            staging_donor = source
            if item.get('materialize_styles'):
                if policy != 'explicit_native':
                    raise ValueError('materialize_styles requires explicit_native policy')
                materialize_styles(source_data, srcpart, donor, item)
                staging_donor = tmp / f'donor-{index}.pptx'
                save_package(staging_donor, {**source_data, srcpart: dump_xml(source_root)})
            if policy == 'explicit_native':
                if 'position_emu' not in item or 'protect_shape_ids' not in item:
                    raise ValueError('Explicit native import needs measured placement and protection')
                explicit_native_component(data, source_data, donor)
            elif policy == 'inheritance':
                check_inheritance(data, destpart, source_data, srcpart)
            else:
                raise ValueError('Unknown component style policy')
            if X.QName(donor).localname not in {'sp', 'pic', 'grpSp'} or donor.getparent().tag != f'{{{P}}}spTree':
                raise ValueError('Import supports top-level text/decorative shapes, pictures, and groups only')
            if donor.xpath('.//p:ph | .//a:hlinkClick | .//a:hlinkMouseOver', namespaces=NS):
                raise ValueError('Placeholders/hyperlinked objects require explicit PowerPoint handling')
            shape_ids = set(donor.xpath('.//p:cNvPr/@id', namespaces=NS))
            if any(n.get('spid') in shape_ids for n in source_root.xpath('.//p:timing//p:spTgt', namespaces=NS)):
                raise ValueError('Selected donor object has animations; clone its full source slide to preserve them')
            for n in donor.xpath('.//a:stCxn | .//a:endCxn', namespaces=NS):
                if n.get('id') not in shape_ids:
                    raise ValueError('Group connects to an object outside the selected group')
            source_name = donor.xpath('./*/p:cNvPr/@name', namespaces=NS)[0]
            if sum(n == source_name for n in source_root.xpath('//p:cNvPr/@name', namespaces=NS)) != 1:
                raise ValueError('Donor shape name is not unique; use another object or rename a copy explicitly')
            style_report = check_component_style(donor, xml(original[destpart]), item, original, original_refs)
            # Staging receives the current target state, but only the imported object
            # is copied back. Existing target objects/notes/timing never come from this stage.
            current = tmp / f'target-{index}.pptx'; save_package(current, data)
            staged = tmp / f'staged-{index}.pptx'
            marker = f'WorkbenchImport_{index}_{sha(source)[:12]}'
            request = {'target': str(current), 'donor': str(staging_donor), 'target_part_number': physical_number(destpart),
                       'source_part_number': physical_number(srcpart), 'source_name': source_name,
                       'marker': marker, 'output': str(staged)}
            request_path = tmp / f'request-{index}.json'; write_json(request_path, request)
            process = subprocess.run([node, str(BACKEND / 'import-object.mjs'), str(request_path)],
                                     capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
            if process.returncode or not staged.is_file():
                raise ValueError(f'pptx-automizer staging failed: {process.stderr[-3000:]} {process.stdout[-1000:]}')
            stage_data = entries(staged); stagepart = refs(staged)[0].part_name
            stage_root = xml(stage_data[stagepart])
            matched = [n for n in objects(stage_root).values() if n.xpath('./*/p:cNvPr/@name', namespaces=NS) == [marker]]
            if len(matched) != 1:
                raise ValueError('Staging did not produce exactly one marked object')
            new = copy.deepcopy(matched[0])
            if visual_signature(donor) != visual_signature(new):
                raise ValueError('Importer changed object styles/geometry; refuse to publish')
            if donor.xpath('.//a:t/text()', namespaces=NS) != new.xpath('.//a:t/text()', namespaces=NS):
                raise ValueError('Importer changed donor text unexpectedly')
            import_text(new, item, source_slide, source)
            apply_fill_colors(new, item)
            if 'position_emu' in item:
                from layout import overlap, protected_boxes

                placement = translate_object(new, data, item['position_emu'])
                protected = protected_boxes(data, original_refs[destination_slide - 1], item.get('protect_shape_ids', []))
                for earlier in audit:
                    if earlier['destination_slide'] == destination_slide and earlier.get('placed_box'):
                        protected.append(earlier['placed_box'])
                if any(overlap(placement, box) for box in protected):
                    raise ValueError('Imported component would overlap a protected object')
            else:
                if 'protect_shape_ids' in item:
                    raise ValueError('Position is required when protecting target objects')
                placement = None
            destroot = xml(data[destpart]); destrels = xml(data[rels_name(destpart)])
            stagerels = xml(stage_data[rels_name(stagepart)])
            stagetypes = xml(stage_data['[Content_Types].xml'])
            override = {n.get('PartName', '').lstrip('/'): n.get('ContentType') for n in stagetypes if n.get('PartName')}
            default = {n.get('Extension'): n.get('ContentType') for n in stagetypes if n.get('Extension')}
            # Supported native shapes may reference pictures; other dependency graphs
            # (charts, linked OLE, audio/video) require the complete-slide route.
            for n in new.iter():
                for key, rid in list(n.attrib.items()):
                    if not key.startswith(f'{{{R}}}'):
                        continue
                    rel = next((r for r in stagerels if r.get('Id') == rid), None)
                    if rel is None or rel.get('TargetMode') == 'External' or not rel.get('Type', '').endswith('/image'):
                        raise ValueError('Imported object has unsupported/non-image relationships')
                    part = resolve(stagepart, rel.get('Target')); payload = stage_data[part]
                    extension = posixpath.splitext(part)[1]
                    imported_part = f'ppt/media/object_{hashlib.sha256(payload).hexdigest()}{extension}'
                    stem, counter = imported_part[:-len(extension)], 1
                    while imported_part in data and data[imported_part] != payload:
                        imported_part = f'{stem}_{counter}{extension}'
                        counter += 1
                    data[imported_part] = payload
                    ctype = override.get(part) or default.get(extension.lstrip('.'))
                    if not ctype:
                        raise ValueError('Imported media lacks a content type')
                    if not any(t.get('PartName') == '/' + imported_part for t in types):
                        X.SubElement(types, f'{{{CT}}}Override', PartName='/' + imported_part, ContentType=ctype)
                    newrid = f'rIdObjectImport{index}_{len(destrels)}'
                    while any(r.get('Id') == newrid for r in destrels):
                        newrid += 'x'
                    X.SubElement(destrels, f'{{{REL}}}Relationship', Id=newrid, Type=rel.get('Type'),
                                 Target=posixpath.relpath(imported_part, posixpath.dirname(destpart)))
                    n.set(key, newrid)
            next_id = max((int(k) for k in objects(destroot)), default=1) + 1
            id_map = {}
            for props in new.xpath('.//p:cNvPr', namespaces=NS):
                id_map[props.get('id')] = str(next_id); props.set('id', str(next_id)); next_id += 1
            for connection in new.xpath('.//a:stCxn | .//a:endCxn', namespaces=NS):
                connection.set('id', id_map[connection.get('id')])
            tree = destroot.find(f'{{{P}}}cSld/{{{P}}}spTree'); ext = tree.find(f'{{{P}}}extLst')
            tree.insert(list(tree).index(ext) if ext is not None else len(tree), new)
            data[destpart], data[rels_name(destpart)] = dump_xml(destroot), dump_xml(destrels)
            audit.append({'from_pptx': str(source), 'source_sha256': sha(source), 'source_slide': source_slide,
                          'source_shape_id': str(item['shape_id']), 'destination_slide': destination_slide,
                          'style_policy': policy, 'fill_colors': item.get('fill_colors', {}), 'style_compatibility': style_report,
                          'imported_name': marker, 'purpose': item.get('purpose'), 'geometry': 'translated at native size' if placement else 'original coordinates retained',
                          **({'placed_box': placement} if placement else {})})
        data['[Content_Types].xml'] = dump_xml(types)
        # Existing object trees must be exactly unchanged, including text and IDs.
        for ref in original_refs:
            original_objects = objects(xml(original[ref.part_name])); current_objects = objects(xml(data[ref.part_name]))
            for key, before in original_objects.items():
                after = current_objects.get(key)
                if after is None or fingerprint(before) != fingerprint(after) or before.xpath('.//a:t/text()', namespaces=NS) != after.xpath('.//a:t/text()', namespaces=NS):
                    raise ValueError('Existing target object changed during import')
            for tag in ['timing', 'transition']:
                before = xml(original[ref.part_name]).find(f'{{{P}}}{tag}'); after = xml(data[ref.part_name]).find(f'{{{P}}}{tag}')
                if (fingerprint(before) if before is not None else None) != (fingerprint(after) if after is not None else None):
                    raise ValueError('Target animation/transition changed')
        candidate = tmp / 'candidate.pptx'; save_package(candidate, data)
        check = validate(candidate)
        if not check['passed']:
            raise ValueError(str(check['errors']))
        if output.with_suffix('.imports.json').exists():
            raise ValueError('Import audit output already exists')
        if sha(target) != plan['source_sha256'] or sha(plan_path) != plan_hash or any(
                sha(row['from_pptx']) != item['source_sha256'] for row, item in zip(audit, imports)):
            raise ValueError('Target, donor or plan changed during import')
        from workbench import publish_package
        publish_package(output, data)
    report = {'output': str(output), 'source_sha256': plan['source_sha256'], 'output_sha256': sha(output),
              'plan_sha256': plan_hash,
              'backend': 'pptx-automizer@0.9.4 staging + native preservation adapter', 'imports': audit,
              'validation': validate(output), 'visual_review': 'required; no imported-object animation support'}
    from workbench import write_new_json
    write_new_json(output.with_suffix('.imports.json'), report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pptx'); parser.add_argument('plan'); parser.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    print(json.dumps(import_objects(args.pptx, args.plan, args.output), ensure_ascii=False, indent=2))
