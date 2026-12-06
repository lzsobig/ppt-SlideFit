#!/usr/bin/env python3
"""Apply explicit semantic typography without rebuilding the PPTX package."""
import argparse
import copy
import math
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
    # Only explicit font changes replace script channels; alignment-only keeps them.
    channel_fonts = {}
    if 'font' in rule:
        channel_fonts = {'latin': rule['font'], 'ea': rule['font'], 'cs': rule['font']}
    for tag, key in (('latin', 'latin_font'), ('ea', 'ea_font'), ('cs', 'cs_font')):
        if key in rule:
            channel_fonts[tag] = rule[key]
    following_by_tag = {
        'latin': './a:ea|./a:cs|./a:sym|./a:hlinkClick|./a:hlinkMouseOver|./a:rtl|./a:extLst',
        'ea': './a:cs|./a:sym|./a:hlinkClick|./a:hlinkMouseOver|./a:rtl|./a:extLst',
        'cs': './a:sym|./a:hlinkClick|./a:hlinkMouseOver|./a:rtl|./a:extLst',
    }
    for tag, typeface in channel_fonts.items():
        for old in node.findall(f'{{{w.A}}}{tag}'):
            node.remove(old)
        font = w.X.Element(f'{{{w.A}}}{tag}', typeface=typeface)
        # DrawingML font elements follow latin -> ea -> cs -> sym/hlink/extLst.
        following = node.xpath(following_by_tag[tag], namespaces=w.NS)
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
    if 'box' in rule and set(rule) <= {'slide', 'shape_id', 'box'}:
        set_box(shape, rule['box'])
        return
    body = bodies[0]
    if 'scale' in rule:
        scale_text(body, rule)
        # Do not let PowerPoint silently shrink the deliberately scaled text again.
        rule = dict(rule, fixed_box=True)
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
        if rule.get('ea_line_break', True):
            pp.set('eaLnBrk', '1')
            pp.set('hangingPunct', '1')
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
        for run in para.xpath('./a:r|./a:fld', namespaces=w.NS):
            format_properties(child(run, 'rPr', first=True), rule)
        format_properties(child(para, 'endParaRPr'), rule)
    # Geometry corrections are opt-in and use the shape's LOCAL group units.
    if 'box' in rule:
        set_box(shape, rule['box'])


def set_box(shape, box):
    transform = shape.find(f'{{{w.P}}}spPr/{{{w.A}}}xfrm')
    if transform is None:
        raise ValueError('Explicit local transform required for box correction')
    for tag, keys in [('off', ('x', 'y')), ('ext', ('cx', 'cy'))]:
        node = transform.find(f'{{{w.A}}}{tag}')
        if node is None:
            raise ValueError('Incomplete shape transform')
        for key in keys:
            if key in box:
                node.set(key, str(box[key]))


def scale_text(body, rule):
    """Scale explicit run sizes proportionally; do not replace rich font pairings."""
    floors = {'title': 24, 'body': 18, 'caption': 12}
    factor, role = rule['scale'], rule.get('role')
    if (type(factor) not in {int, float} or not math.isfinite(factor)
            or not .85 <= factor <= 1.10 or not isinstance(role, str) or role not in floors
            or 'size' in rule):
        raise ValueError('Scaling requires role title/body/caption, factor 0.85–1.10, and no absolute size')
    floor = rule.get('minimum_size_pt', floors[role])
    if type(floor) not in {int, float} or not math.isfinite(floor) or floor < floors[role]:
        raise ValueError('Minimum size cannot weaken the readability floor')
    if body.xpath('.//a:fld|.//*[@baseline and @baseline!="0"]|.//*[local-name()="oMath"]', namespaces=w.NS):
        raise ValueError('Fields, formulas and superscripts require explicit specialist typography')
    updates = []
    for para in body.findall(f'{{{w.A}}}p'):
        default = para.find(f'{{{w.A}}}pPr/{{{w.A}}}defRPr')
        for run in para.findall(f'{{{w.A}}}r'):
            if not ''.join(run.xpath('./a:t/text()', namespaces=w.NS)).strip():
                continue
            prop = run.find(f'{{{w.A}}}rPr')
            raw = prop.get('sz') if prop is not None else None
            if raw is None and default is not None:
                raw = default.get('sz')
            if raw is None:
                raise ValueError('Unresolved inherited font size; inspect template before scaling')
            size = round(int(raw) * factor)
            if size < round(floor * 100):
                raise ValueError('Scaling would create small text; shorten, choose another page, or split')
            updates.append((run, size))
    if not updates:
        raise ValueError('No explicitly sized text to scale')
    # Validate the entire shape before changing any run.
    for run, size in updates:
        child(run, 'rPr', first=True).set('sz', str(size))
    for prop in body.xpath('.//a:defRPr|.//a:endParaRPr', namespaces=w.NS):
        if prop.get('sz') is not None:
            prop.set('sz', str(max(round(floor * 100), round(int(prop.get('sz')) * factor))))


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
    if source == output or output.exists() or output.with_suffix('.typography.json').exists():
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
        if ('font' in rule and not rule['font']) or rule.get('align', 'l') not in ('l', 'ctr', 'r', 'just') or rule.get('valign', 't') not in ('t', 'ctr', 'b'):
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
    w.publish_package(output, data)
    result = {'source': str(source), 'source_sha256': w.sha(source),
              'output_sha256': w.sha(output), 'shapes': len(rules),
              'changed_parts': changes, 'other_parts_byte_identical': True,
              'content_preserved': True, 'plan': str(Path(plan_path).resolve()),
              'visual_review': 'pending'}
    w.write_new_json(output.with_suffix('.typography.json'), result)
    return result


def apply_subscripts(pptx_path, pairs, output_path=None):
    """Split tokens like ('CODMn', 'CODM', 'n') or ('F3', 'F', '3') into native baseline=-25000 runs."""
    from pptx import Presentation
    from pptx.oxml.ns import qn

    src = Path(pptx_path)
    dst = Path(output_path) if output_path else src
    prs = Presentation(src)
    replaced = 0

    def _fix_paragraph(para):
        nonlocal replaced
        for whole, base, sub in pairs:
            for run in list(para.runs):
                txt = run.text
                if whole not in txt:
                    continue
                parts = txt.split(whole)
                r = run._r
                new_elems = []
                for idx, seg in enumerate(parts):
                    if seg:
                        elem = copy.deepcopy(r)
                        elem.find(qn('a:t')).text = seg
                        new_elems.append(elem)
                    if idx < len(parts) - 1:
                        e_base = copy.deepcopy(r)
                        e_base.find(qn('a:t')).text = base
                        rpr_base = e_base.find(qn('a:rPr'))
                        if rpr_base is not None:
                            rpr_base.attrib.pop('baseline', None)
                        new_elems.append(e_base)
                        e_sub = copy.deepcopy(r)
                        e_sub.find(qn('a:t')).text = sub
                        rpr_sub = e_sub.find(qn('a:rPr'))
                        if rpr_sub is None:
                            rpr_sub = w.X.Element(qn('a:rPr'))
                            e_sub.insert(0, rpr_sub)
                        rpr_sub.set('baseline', '-25000')
                        new_elems.append(e_sub)
                parent = r.getparent()
                pos = parent.index(r)
                parent.remove(r)
                for offset, elem in enumerate(new_elems):
                    parent.insert(pos + offset, elem)
                replaced += 1

    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    _fix_paragraph(para)
            if shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        for para in cell.text_frame.paragraphs:
                            _fix_paragraph(para)
    dst.parent.mkdir(parents=True, exist_ok=True)
    prs.save(dst)
    return {'source': str(src), 'output': str(dst), 'replacements': replaced}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source'); parser.add_argument('plan')
    parser.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    print(apply(args.source, args.plan, args.output))
