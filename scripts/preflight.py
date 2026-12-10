"""Pre-flight slot capacity, text hygiene, and image aspect/margin gate."""
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

from PIL import Image, ImageOps

import binding_audit
import deck_audit
import layout
import trim_margins
import workbench as w

PT = 12700
SCHEMA = 'ppt-slidefit-preflight.v1'
SOURCE_CAPTION_LEAK = re.compile(
    r'(?:图片来源|拍摄地|摄于|文件出处)\s*[：:]?'
    r'|来源\s*[：:]\s*(?:稿件|内部(?:稿|材料)|表|图|文件)'
    r'|(?:稿件|内部章节|本稿)\s*§\s*\d'
    r'|^\s*§\s*\d+(?:\.\d+)*\s*$',
    re.I,
)


def _extract_edit_text(edit):
    if isinstance(edit.get('node_texts'), list):
        return ' '.join(str(v) for v in edit['node_texts'])
    if isinstance(edit.get('text'), str):
        return edit['text']
    return ''


def _dominant_font_pt(node):
    body = node.find(f'{{{w.P}}}txBody')
    if body is None:
        return 18.0, 1.15
    sizes = []
    spacings = []
    for p in body.findall(f'{{{w.A}}}p'):
        pPr = p.find(f'{{{w.A}}}pPr')
        def_rPr = pPr.find(f'{{{w.A}}}defRPr') if pPr is not None else None
        if pPr is not None:
            lnSpc = pPr.find(f'{{{w.A}}}lnSpc')
            if lnSpc is not None and len(lnSpc):
                val = int(lnSpc[0].get('val'))
                if lnSpc[0].tag.endswith('spcPct'):
                    spacings.append(val / 100000.0)
                else:
                    spacings.append(val / 100.0)
        for r in p.findall(f'{{{w.A}}}r'):
            rPr = r.find(f'{{{w.A}}}rPr')
            sz = (rPr.get('sz') if rPr is not None else None) or (def_rPr.get('sz') if def_rPr is not None else None)
            if sz and str(sz).isdigit():
                sizes.append(int(sz) / 100.0)
        if not sizes and def_rPr is not None and def_rPr.get('sz'):
            sizes.append(int(def_rPr.get('sz')) / 100.0)
    dom_pt = max(sizes) if sizes else 18.0
    line_mult = spacings[0] if spacings else 1.15
    return dom_pt, line_mult


def estimate_slot_capacity(node, box_emu, new_text):
    """Estimate rendered height, fill ratio, and safe CJK char budget for a native text box."""
    body = node.find(f'{{{w.P}}}txBody')
    if body is None or not box_emu:
        return None
    props = body.find(f'{{{w.A}}}bodyPr')
    if props is None or props.get('vert', 'horz') != 'horz' or int(props.get('numCol', 1)) != 1:
        return None
    l_ins, r_ins, t_ins, b_ins = (
        int(props.get(k, d)) / PT
        for k, d in (('lIns', 91440), ('rIns', 91440), ('tIns', 45720), ('bIns', 45720))
    )
    avail_w = max(1.0, box_emu['cx'] / PT - l_ins - r_ins)
    avail_h = max(1.0, box_emu['cy'] / PT - t_ins - b_ins)
    dom_pt, line_spec = _dominant_font_pt(node)
    line_h = line_spec if line_spec > 5.0 else dom_pt * line_spec
    wrap = props.get('wrap') != 'none'

    paragraphs = new_text.split('\n') if new_text else ['']
    total_lines = 0
    widest_pt = 0.0
    for para in paragraphs:
        w_pt = sum(dom_pt * (1.0 if unicodedata.east_asian_width(c) in 'FW' else 0.55) for c in para)
        widest_pt = max(widest_pt, w_pt)
        total_lines += max(1, math.ceil(w_pt / avail_w)) if wrap else 1

    est_h = total_lines * line_h
    fill_ratio = est_h / avail_h
    chars_per_line = max(1, int(avail_w // dom_pt))
    max_lines = max(1, int(avail_h // line_h))
    safe_budget = chars_per_line * max_lines
    return {
        'available_width_pt': round(avail_w, 1),
        'available_height_pt': round(avail_h, 1),
        'estimated_height_pt': round(est_h, 1),
        'widest_line_pt': round(widest_pt, 1),
        'dominant_font_pt': round(dom_pt, 1),
        'wrap': wrap,
        'fill_ratio': round(fill_ratio, 3),
        'safe_char_budget': safe_budget,
    }


def check_text_hygiene(text, stale_terms=()):
    """Check a replacement string for source-caption leaks, placeholders, and stale terms."""
    issues = []
    if not text:
        return issues
    if SOURCE_CAPTION_LEAK.search(text):
        issues.append({'kind': 'disallowed_source_caption', 'severity': 'error',
                       'detail': 'Text contains source/provenance label disallowed on slide canvas'})
    if deck_audit.PLACEHOLDER.search(text) or deck_audit.ACADEMIC_PLACEHOLDER.search(text.strip()):
        issues.append({'kind': 'placeholder_leak', 'severity': 'error',
                       'detail': 'Text contains unresolved placeholder pattern'})
    lowered = text.lower()
    for term in stale_terms:
        if term and term.lower() in lowered:
            issues.append({'kind': 'stale_term_hit', 'severity': 'error', 'term': term,
                           'detail': f'Text contains stale term: {term}'})
    return issues


def check_image_fit(image_path, box_emu, fit_mode='cover'):
    """Inspect image dimensions, white margins, and aspect ratio against target frame."""
    issues = []
    path = Path(image_path)
    if not path.is_file():
        return [{'kind': 'missing_image_file', 'severity': 'error', 'path': str(path)}]
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        w0, h0 = im.size
        extent = deck_audit.bitmap_extent(im)
    if w0 <= 0 or h0 <= 0:
        return [{'kind': 'invalid_image_dimensions', 'severity': 'error', 'path': str(path)}]

    if extent is not None:
        bw = extent[2] - extent[0]
        bh = extent[3] - extent[1]
        kept_area = (bw * bh) / float(w0 * h0)
        if kept_area < 0.90:
            issues.append({
                'kind': 'white_margin_detected', 'severity': 'warning',
                'path': str(path), 'kept_area_ratio': round(kept_area, 3),
                'recommended_action': 'Run trim-margins or pass --auto-trim-dir to remove redundant white border',
            })

    img_ratio = w0 / float(h0)
    if box_emu and box_emu.get('cy', 0) > 0:
        box_ratio = box_emu['cx'] / float(box_emu['cy'])
        if img_ratio < 0.90 and box_ratio > 1.35:
            issues.append({
                'kind': 'portrait_in_wide_box', 'severity': 'error',
                'image_ratio': round(img_ratio, 3), 'box_ratio': round(box_ratio, 3),
                'recommended_action': 'Use trim-margins --restack-horizontal or choose a narrower portrait frame',
            })
        elif fit_mode == 'stretch' and max(img_ratio / box_ratio, box_ratio / img_ratio) > 1.65:
            issues.append({
                'kind': 'aspect_ratio_mismatch', 'severity': 'warning',
                'image_ratio': round(img_ratio, 3), 'box_ratio': round(box_ratio, 3),
                'recommended_action': 'Use fit: contain or choose a frame matching the image orientation',
            })
        if box_emu.get('cx', 0) > 3_500_000 and (w0 < 400 or h0 < 250):
            issues.append({
                'kind': 'low_resolution_image', 'severity': 'warning',
                'pixels': [w0, h0],
                'recommended_action': 'Provide a higher-resolution figure for this large frame',
            })
    return issues


def run_preflight(template_path, plan_path, *, stale_terms=(), auto_trim_dir=None, strict=False):
    """Run pre-apply capacity, hygiene, and image-fit validation on a fill plan."""
    template = Path(template_path).resolve()
    plan_file = Path(plan_path).resolve()
    plan = w.read_json(plan_file)
    binding_audit.audit(template, plan, plan_file.parent)

    data = w.entries(template)
    refs = w.refs(template)
    scene = layout.package_scene(data, refs)
    scene_by_slide = {s['slide']: {o['shape_id']: o for o in s['objects']} for s in scene['slides']}

    findings = []
    slide_reports = []
    trimmed_outputs = []
    trim_dir = Path(auto_trim_dir).resolve() if auto_trim_dir else None

    for out_idx, item in enumerate(plan['slides'], 1):
        src_idx = int(item['source_slide'])
        root = w.xml(data[refs[src_idx - 1].part_name])
        objs = w.objects(root)
        boxes = scene_by_slide.get(src_idx, {})
        slots = []

        for edit in item.get('replacements', []):
            node = w.target_object(root, edit, src_idx)
            ident = str(edit.get('shape_id') or edit['slot_id'].split('_sh')[-1])
            box_emu = (boxes.get(ident) or {}).get('box_emu')
            new_text = _extract_edit_text(edit)

            for issue in check_text_hygiene(new_text, stale_terms=stale_terms):
                findings.append({'slide': out_idx, 'source_slide': src_idx, 'shape_id': ident, **issue})

            cap = estimate_slot_capacity(node, box_emu, new_text)
            if cap is not None:
                slots.append({'shape_id': ident, **cap})
                if not cap['wrap'] and cap['widest_line_pt'] > cap['available_width_pt'] * 1.08:
                    findings.append({
                        'slide': out_idx, 'source_slide': src_idx, 'shape_id': ident,
                        'kind': 'text_overflow_risk', 'severity': 'error',
                        'detail': f"Unwrapped line {cap['widest_line_pt']}pt exceeds box width {cap['available_width_pt']}pt",
                        'safe_char_budget': cap['safe_char_budget'],
                        'recommended_action': f"Shorten text to <= {cap['safe_char_budget']} chars or enable wrapping",
                    })
                elif cap['fill_ratio'] > 1.20:
                    findings.append({
                        'slide': out_idx, 'source_slide': src_idx, 'shape_id': ident,
                        'kind': 'text_overflow_risk', 'severity': 'error',
                        'fill_ratio': cap['fill_ratio'], 'safe_char_budget': cap['safe_char_budget'],
                        'recommended_action': f"Shorten text to <= {cap['safe_char_budget']} chars or switch to higher-capacity layout",
                    })
                elif cap['fill_ratio'] > 1.05:
                    findings.append({
                        'slide': out_idx, 'source_slide': src_idx, 'shape_id': ident,
                        'kind': 'text_overflow_risk', 'severity': 'warning',
                        'fill_ratio': cap['fill_ratio'], 'safe_char_budget': cap['safe_char_budget'],
                        'recommended_action': f"Text is slightly tight (ratio {cap['fill_ratio']}); trim to ~{cap['safe_char_budget']} chars or plan auto-polish",
                    })

        for edit in item.get('image_edits', []):
            node = w.target_object(root, edit, src_idx)
            ident = str(edit.get('shape_id') or edit['slot_id'].split('_sh')[-1])
            box_emu = (boxes.get(ident) or {}).get('box_emu')
            img_path = (plan_file.parent / edit['path']).resolve()
            img_issues = check_image_fit(img_path, box_emu, fit_mode=edit.get('fit', 'cover'))
            for issue in img_issues:
                findings.append({'slide': out_idx, 'source_slide': src_idx, 'shape_id': ident, **issue})
            if trim_dir is not None and any(i['kind'] == 'white_margin_detected' for i in img_issues):
                box_ratio = (box_emu['cx'] / float(box_emu['cy'])) if (box_emu and box_emu.get('cy', 0) > 0) else None
                rec = trim_margins.prepare_figure(img_path, trim_dir, target_ratio=box_ratio, layout_mode='auto', dry=False)
                trimmed_outputs.append({'slide': out_idx, 'shape_id': ident, **rec})

        slide_reports.append({'output_slide': out_idx, 'source_slide': src_idx, 'text_slots': slots})

    errors = [f for f in findings if f['severity'] == 'error']
    warnings = [f for f in findings if f['severity'] == 'warning']
    passed = (not errors) and (not strict or not warnings)
    return {
        'schema': SCHEMA,
        'template': str(template),
        'plan': str(plan_file),
        'passed': passed,
        'strict': strict,
        'summary': {
            'total_findings': len(findings),
            'errors': len(errors),
            'warnings': len(warnings),
            'by_kind': dict(Counter(f['kind'] for f in findings)),
        },
        'slides': slide_reports,
        'findings': findings,
        'trimmed_outputs': trimmed_outputs,
    }
