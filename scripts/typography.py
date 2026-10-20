#!/usr/bin/env python3
"""Apply explicit semantic typography without rebuilding the PPTX package."""
import argparse
import copy
from pathlib import Path

import workbench as w


def child(parent, tag, first=False):
    node = parent.find(f'{{{w.A}}}{tag}')
    if node is None:
        node = w.X.Element(f'{{{w.A}}}{tag}')
        extension = parent.find(f'{{{w.A}}}extLst')
        parent.insert(0 if first else (parent.index(extension) if extension is not None else len(parent)), node)
    return node


def format_properties(node, rule):
    # Replace each script channel, including theme references and font metadata.
    # Old subset fonts or missing East Asian declarations must not survive.
    for tag in ('latin', 'ea', 'cs'):
        for old in node.findall(f'{{{w.A}}}{tag}'):
            node.remove(old)
        font = w.X.Element(f'{{{w.A}}}{tag}', typeface=rule['font'])
        # DrawingML font elements precede sym/hlink/extLst.
        following = node.xpath('./a:sym|./a:hlinkClick|./a:hlinkMouseOver|./a:rtl|./a:extLst', namespaces=w.NS)
        node.insert(node.index(following[0]) if following else len(node), font)
    for setting, attr in [('bold', 'b'), ('italic', 'i'), ('baseline', 'baseline'), ('spacing', 'spc')]:
        if setting in rule:
            value = int(rule[setting]) if setting in ('bold', 'italic') else rule[setting]
            node.set(attr, str(value))
    if 'size' in rule:
        node.set('sz', str(round(rule['size'] * 100)))


def style_shape(shape, rule):
    bodies = shape.xpath('./p:txBody', namespaces=w.NS)
    if len(bodies) != 1:
        raise ValueError('Typography requires a native text shape')
    body = bodies[0]
    bp = child(body, 'bodyPr', first=True)
    if 'valign' in rule:
        bp.set('anchor', rule['valign'])
        bp.set('anchorCtr', '0')
    if rule.get('fixed_box'):
        for old in bp.xpath('./a:spAutoFit|./a:normAutofit|./a:noAutofit', namespaces=w.NS):
            bp.remove(old)
        after = bp.xpath('./a:scene3d|./a:sp3d|./a:flatTx|./a:extLst', namespaces=w.NS)
        before = after[0] if after else None
        auto = w.X.Element(f'{{{w.A}}}noAutofit')
        bp.insert(bp.index(before) if before is not None else len(bp), auto)
    if 'margins' in rule:
        for key, value in rule['margins'].items():
            if key not in ('lIns', 'rIns', 'tIns', 'bIns'):
                raise ValueError('Unknown text inset')
            bp.set(key, str(value))
    # Normalize list defaults as well as concrete text runs and paragraph ends.
    for prop in body.xpath('.//a:defRPr|.//a:rPr|.//a:endParaRPr', namespaces=w.NS):
        format_properties(prop, rule)
    if rule.get('remove_empty_paragraphs'):
        for para in list(body.findall(f'{{{w.A}}}p')):
            if (len(body.findall(f'{{{w.A}}}p')) > 1
                    and not ''.join(para.xpath('.//a:t/text()', namespaces=w.NS))
                    and not para.xpath('.//a:fld', namespaces=w.NS)):
                body.remove(para)
    for para in body.findall(f'{{{w.A}}}p'):
        pp = child(para, 'pPr', first=True)
        if 'align' in rule:
            pp.set('algn', rule['align'])
            pp.set('marL', '0'); pp.set('marR', '0'); pp.set('indent', '0')
        if 'line_spacing' in rule:
            spacing = child(pp, 'lnSpc', first=True)
            spacing.clear()
            w.X.SubElement(spacing, f'{{{w.A}}}spcPct', val=str(round(rule['line_spacing'] * 1000)))
        if rule.get('remove_bullets'):
            for old in pp.xpath('./a:buClr|./a:buClrTx|./a:buSzPct|./a:buSzPts|./a:buSzTx|./a:buFont|./a:buFontTx|./a:buChar|./a:buBlip|./a:buAutoNum|./a:buNone', namespaces=w.NS):
                pp.remove(old)
            after = pp.xpath('./a:tabLst|./a:defRPr|./a:extLst', namespaces=w.NS)
            pp.insert(pp.index(after[0]) if after else len(pp), w.X.Element(f'{{{w.A}}}buNone'))
        format_properties(child(pp, 'defRPr'), rule)
        for run in para.findall(f'{{{w.A}}}r'):
            format_properties(child(run, 'rPr', first=True), rule)
        format_properties(child(para, 'endParaRPr'), rule)
    # Geometry corrections are opt-in and use the shape's LOCAL group units.
    if 'box' in rule:
        transforms = shape.xpath('./p:spPr/a:xfrm', namespaces=w.NS)
        if len(transforms) != 1:
            raise ValueError('Explicit local transform required for box correction')
        xf = transforms[0]
        for tag, keys in [('off', ('x', 'y')), ('ext', ('cx', 'cy'))]:
            node = xf.find(f'{{{w.A}}}{tag}')
            if node is None:
                raise ValueError('Incomplete shape transform')
            for key in keys:
                if key in rule['box']:
                    node.set(key, str(rule['box'][key]))


def untouched_fingerprint(root, allowed):
    root = copy.deepcopy(root)
    for ident, rule in allowed.items():
        shape = w.objects(root)[ident]
        for body in shape.xpath('./p:txBody', namespaces=w.NS):
            shape.remove(body)
        if 'box' in rule:
            for xf in shape.xpath('./p:spPr/a:xfrm', namespaces=w.NS):
                xf.getparent().remove(xf)
    return w.X.tostring(root, method='c14n')


def apply(source, plan_path, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or output.exists():
        raise ValueError('Use a new output path')
    plan = w.read_json(plan_path)
    if plan['source_sha256'] != w.sha(source):
        raise ValueError('Source hash mismatch')
    data = w.entries(source)
    slides = w.refs(source)
    rules = {}
    for rule in plan['shapes']:
        index, ident = rule['slide'], str(rule['shape_id'])
        if not 1 <= index <= len(slides):
            raise ValueError('Slide out of range')
        if (index, ident) in rules:
            raise ValueError('Duplicate shape rule')
        if not rule.get('font') or rule.get('align', 'l') not in ('l', 'ctr', 'r', 'just') or rule.get('valign', 't') not in ('t', 'ctr', 'b'):
            raise ValueError('Invalid font or alignment')
        if 'size' in rule and not 1 <= rule['size'] <= 400:
            raise ValueError('Invalid point size')
        if 'line_spacing' in rule and (not isinstance(rule['line_spacing'], (int, float)) or not 50 <= rule['line_spacing'] <= 300):
            raise ValueError('line_spacing must be a percentage from 50 to 300')
        for key, value in rule.get('box', {}).items():
            if key not in ('x', 'y', 'cx', 'cy') or type(value) is not int or abs(value) > 2147483647 or (key in ('cx', 'cy') and value <= 0):
                raise ValueError('Invalid local shape box')
        for key, value in rule.get('margins', {}).items():
            if key not in ('lIns', 'rIns', 'tIns', 'bIns') or type(value) is not int or not 0 <= value <= 2147483647:
                raise ValueError('Invalid text inset')
        rules[index, ident] = rule
    changes = []
    for index, ref in enumerate(slides, 1):
        local = {ident: rule for (i, ident), rule in rules.items() if i == index}
        if not local:
            continue
        root = w.xml(data[ref.part_name]); before = copy.deepcopy(root)
        objs = w.objects(root)
        for ident, rule in local.items():
            if ident not in objs:
                raise ValueError(f'Missing shape {index}:{ident}')
            text_before = ''.join(objs[ident].xpath('.//a:t/text()', namespaces=w.NS))
            style_shape(objs[ident], rule)
            if text_before != ''.join(objs[ident].xpath('.//a:t/text()', namespaces=w.NS)):
                raise ValueError('Text content changed')
        if untouched_fingerprint(before, local) != untouched_fingerprint(root, local):
            raise ValueError('Unexpected change outside declared text/geometry')
        data[ref.part_name] = w.dump_xml(root)
        changes.append(ref.part_name)
    w.save_package(output, data)
    result = {'source': str(source), 'source_sha256': w.sha(source),
              'output_sha256': w.sha(output), 'shapes': len(rules),
              'changed_parts': changes, 'other_parts_byte_identical': True,
              'content_preserved': True, 'plan': str(Path(plan_path).resolve()),
              'visual_review': 'pending'}
    w.write_json(output.with_suffix('.typography.json'), result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source'); parser.add_argument('plan')
    parser.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    print(apply(args.source, args.plan, args.output))
