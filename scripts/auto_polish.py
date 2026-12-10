"""Deterministic post-apply XML micro-repairs within readable typography bounds."""
from pathlib import Path

import deck_audit
import layout
import typography
import workbench as w

SCHEMA = 'ppt-slidefit-polish.v1'


def _dominant_pt(node):
    sizes = []
    for prop in node.xpath('./p:txBody//a:rPr|./p:txBody//a:defRPr', namespaces=w.NS):
        sz = prop.get('sz')
        if sz and str(sz).isdigit():
            sizes.append(int(sz) / 100.0)
    return max(sizes) if sizes else 18.0


def _protected_by_slide(plan_path, explicit_ids):
    by_slide = {}
    if explicit_ids:
        for item in explicit_ids:
            if isinstance(item, tuple) and len(item) == 2:
                by_slide.setdefault(int(item[0]), set()).add(str(item[1]))
            else:
                by_slide.setdefault('*', set()).add(str(item))
    if plan_path:
        plan = w.read_json(Path(plan_path).resolve())
        for idx, slide in enumerate(plan.get('slides', []), 1):
            ids = set(map(str, slide.get('protected_ids', []) or slide.get('protected_shape_ids', [])))
            if ids:
                by_slide.setdefault(idx, set()).update(ids)
    return by_slide


def _overlap_targets(delivery_report):
    targets = set()
    if not delivery_report:
        return targets
    report = w.read_json(Path(delivery_report).resolve())
    geom = report.get('geometry') or {}
    for item in geom.get('overlap_candidates', []):
        slide = item.get('slide')
        for key in ('shape_id', 'other_shape_id'):
            if slide is not None and item.get(key) is not None:
                targets.add((int(slide), str(item[key])))
    return targets


def auto_polish(
    pptx_path,
    output_path,
    *,
    delivery_report=None,
    plan_path=None,
    protected_ids=None,
    min_body_pt=11.0,
    min_title_pt=18.0,
    normalize_cjk=True,
    tighten_wide_spacing=True,
):
    """Apply bounded deterministic CJK, spacing, and overflow scale micro-repairs."""
    source = Path(pptx_path).resolve()
    output = Path(output_path).resolve()
    receipt = output.with_suffix('.polish.json')
    if source == output or output.exists() or receipt.exists():
        raise ValueError('Use a new output path for auto-polish')

    data = w.entries(source)
    refs = w.refs(source)
    scene = layout.package_scene(data, refs)
    scene_by_slide = {s['slide']: {o['shape_id']: o for o in s['objects']} for s in scene['slides']}
    protected = _protected_by_slide(plan_path, protected_ids)
    overlap_shapes = _overlap_targets(delivery_report)

    actions = []
    skipped_manual_required = []

    for slide_idx, ref in enumerate(refs, 1):
        root = w.xml(data[ref.part_name])
        objs = w.objects(root)
        boxes = scene_by_slide.get(slide_idx, {})
        slide_protected = protected.get('*', set()) | protected.get(slide_idx, set())
        slide_changed = False

        for ident, node in objs.items():
            if ident in slide_protected or node.tag != f'{{{w.P}}}sp':
                continue
            body = node.find(f'{{{w.P}}}txBody')
            if body is None:
                continue

            if normalize_cjk:
                cjk_fixed = False
                for para in body.findall(f'{{{w.A}}}p'):
                    pp = typography.child(para, 'pPr', first=True)
                    if pp.get('eaLnBrk') != '1' or pp.get('hangingPunct') != '1':
                        pp.set('eaLnBrk', '1')
                        pp.set('hangingPunct', '1')
                        cjk_fixed = True
                if cjk_fixed:
                    slide_changed = True
                    actions.append({'slide': slide_idx, 'shape_id': ident, 'action': 'normalize_cjk'})

            dom_pt = _dominant_pt(node)
            if tighten_wide_spacing and dom_pt < 24.0:
                tightened = False
                for prop in body.xpath('.//a:rPr|.//a:defRPr', namespaces=w.NS):
                    spc = prop.get('spc')
                    if spc is not None:
                        try:
                            if int(spc) > 150:
                                prop.set('spc', '0')
                                tightened = True
                        except ValueError:
                            pass
                if tightened:
                    slide_changed = True
                    actions.append({'slide': slide_idx, 'shape_id': ident, 'action': 'tighten_wide_spacing'})

            box_emu = (boxes.get(ident) or {}).get('box_emu')
            if not box_emu:
                continue
            estimate = deck_audit.text_estimate(node, deck_audit.points(box_emu))
            if estimate is None:
                continue
            est_h, avail_h, _, est_dom_pt, _ = estimate
            mild_overlap = (slide_idx, ident) in overlap_shapes and est_h > avail_h * 0.98
            if est_h > avail_h * 1.03 or mild_overlap:
                factor = round(max(0.88, min(0.96, (avail_h / max(1.0, est_h)) * 0.97)), 3)
                if est_dom_pt >= 24.0:
                    role, floor = 'title', max(24.0, float(min_title_pt))
                elif est_dom_pt >= 18.0:
                    role, floor = 'body', max(18.0, float(min_body_pt))
                else:
                    role, floor = 'caption', max(12.0, float(min_body_pt))
                try:
                    typography.style_shape(node, {'scale': factor, 'role': role, 'minimum_size_pt': floor})
                    slide_changed = True
                    actions.append({
                        'slide': slide_idx, 'shape_id': ident, 'action': 'scale_overflow_text',
                        'factor': factor, 'role': role, 'floor_pt': floor,
                        'before_est_pt': round(est_h, 1), 'available_pt': round(avail_h, 1),
                    })
                except ValueError as exc:
                    skipped_manual_required.append({
                        'slide': slide_idx, 'shape_id': ident,
                        'reason': str(exc),
                        'before_est_pt': round(est_h, 1), 'available_pt': round(avail_h, 1),
                    })

        if slide_changed:
            data[ref.part_name] = w.dump_xml(root)

    w.publish_package(output, data)
    validation = w.validate(output)
    result = {
        'schema': SCHEMA,
        'source': str(source),
        'output': str(output),
        'input_sha256': w.sha(source),
        'output_sha256': w.sha(output),
        'actions': actions,
        'skipped_manual_required': skipped_manual_required,
        'validation': validation,
        'passed': bool(validation.get('passed')),
    }
    w.write_new_json(receipt, result)
    return result
