"""Fast cross-template asset discovery, contact sheet preview, and theme adaptation."""
import colorsys
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import component_style as cs
import registry as reg
import workbench as w

SCHEMA = 'ppt-slidefit-assets.v1'
SPECIFIC_DIAGRAMS = {
    '鱼骨图', '鱼刺图', '石川图', '因果图', '关系图', '雷达图', '雷达', '蜘蛛网图',
    '甘特图', '技术路线图', '架构图', '帕累托图', '柏拉图', 'fishbone', 'radar', 'ishikawa',
}
DIAGRAM_TERMS = {'流程', '路线', '技术路线', '架构', '模块', '对比', '步骤', '时间轴', '阶段', '矩阵', '卡片', 'process', 'roadmap', 'flow', 'timeline', 'architecture', 'matrix', 'compare'}


def _theme_part_and_slide(data, refs):
    if not refs:
        return 'ppt/theme/theme1.xml', None
    part = refs[0].part_name
    try:
        from import_objects import relationship

        layout_part = relationship(data, part, 'slideLayout')
        master_part = relationship(data, layout_part, 'slideMaster')
        theme_part = relationship(data, master_part, 'theme')
        return theme_part, part
    except (ValueError, KeyError):
        return 'ppt/theme/theme1.xml', part


def _color_hex(node):
    if node is None or not len(node):
        return None
    child = node[0]
    val = child.get('val') if child.tag == f'{{{w.A}}}srgbClr' else child.get('lastClr')
    if val and cs.RGB.fullmatch(val):
        return val.upper()
    return None


def extract_target_theme(pptx_path):
    """Extract accent colors, dark/light base colors, and primary fonts from a PPTX."""
    path = Path(pptx_path).resolve()
    data = w.entries(path)
    refs = w.refs(path)
    theme_part, _ = _theme_part_and_slide(data, refs)
    accents, bases = [], {}
    latin_font, ea_font = None, None
    if theme_part in data:
        theme = w.xml(data[theme_part])
        clr = theme.find(f'.//{{{w.A}}}themeElements/{{{w.A}}}clrScheme')
        if clr is not None:
            for key in ('dk1', 'lt1', 'dk2', 'lt2'):
                hex_val = _color_hex(clr.find(f'{{{w.A}}}{key}'))
                if hex_val:
                    bases[key] = hex_val
            for idx in range(1, 7):
                hex_val = _color_hex(clr.find(f'{{{w.A}}}accent{idx}'))
                if hex_val:
                    accents.append(hex_val)
        fonts = theme.find(f'.//{{{w.A}}}themeElements/{{{w.A}}}fontScheme')
        if fonts is not None:
            minor = fonts.find(f'{{{w.A}}}minorFont')
            if minor is not None:
                lat = minor.find(f'{{{w.A}}}latin')
                ea = minor.find(f'{{{w.A}}}ea')
                hans = minor.find(f'{{{w.A}}}font[@script="Hans"]')
                latin_font = lat.get('typeface') if lat is not None and lat.get('typeface') else None
                ea_font = (ea.get('typeface') if ea is not None and ea.get('typeface') else None) or (
                    hans.get('typeface') if hans is not None and hans.get('typeface') else None
                )
    if (not latin_font or not ea_font) and refs:
        for ref in refs[:3]:
            style = cs.explicit_style(w.xml(data[ref.part_name]))
            if not latin_font and style['font_latin']:
                latin_font = style['font_latin'][0]
            if not ea_font and style['font_east_asian']:
                ea_font = style['font_east_asian'][0]
    return {
        'pptx': str(path),
        'theme_part': theme_part,
        'accent_colors': accents,
        'base_colors': bases,
        'latin_font': latin_font or 'Arial',
        'ea_font': ea_font or latin_font or '微软雅黑',
    }


def compute_accent_color_map(donor_fills, target_accents):
    """Map distinct saturated donor hue clusters to target theme accent colors."""
    if not target_accents:
        return {}
    clusters = []
    color_map = {}
    for raw in donor_fills:
        rgb = str(raw).strip().lstrip('#').upper()
        if not cs.RGB.fullmatch(rgb):
            continue
        r, g, b = (int(rgb[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
        hue, sat, val = colorsys.rgb_to_hsv(r, g, b)
        if sat < 0.30 or val < 0.24:
            continue
        cluster_idx = None
        for idx, anchor_hue in enumerate(clusters):
            if cs.similar_hue(hue, anchor_hue):
                cluster_idx = idx
                break
        if cluster_idx is None:
            cluster_idx = len(clusters)
            clusters.append(hue)
        target_rgb = target_accents[cluster_idx % len(target_accents)].upper()
        if rgb != target_rgb:
            color_map[rgb] = target_rgb
    return color_map


def _load_font(size=14):
    for candidate in (
        r'C:\Windows\Fonts\msyh.ttc',
        r'C:\Windows\Fonts\simhei.ttf',
        r'C:\Windows\Fonts\arial.ttf',
    ):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                pass
    return ImageFont.load_default()


def render_contact_sheet(items, output_png, *, cols=3, thumb_size=(480, 270)):
    """Render up to 9 candidate previews into a labeled contact sheet PNG."""
    out = Path(output_png).resolve()
    if out.exists():
        raise ValueError(f'Use a new output path for contact sheet: {out}')
    picked = [item for item in items if item.get('preview') and Path(item['preview']).is_file()][:9]
    if not picked:
        raise ValueError('No valid preview images found to render contact sheet')
    header_h = 34
    pad = 12
    cols = max(1, min(cols, len(picked)))
    rows = (len(picked) + cols - 1) // cols
    tw, th = thumb_size
    cell_w = tw + pad * 2
    cell_h = th + header_h + pad * 2
    canvas = Image.new('RGB', (cols * cell_w, rows * cell_h), (244, 246, 249))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(13)

    for idx, item in enumerate(picked, 1):
        r, c = divmod(idx - 1, cols)
        x0 = c * cell_w + pad
        y0 = r * cell_h + pad
        draw.rectangle((x0 - 1, y0 - 1, x0 + tw + 1, y0 + header_h + th + 1), outline=(203, 213, 225), fill=(255, 255, 255))
        kind_tag = 'COMP' if item.get('kind') == 'component' else 'PAGE'
        label = f"#{idx} [{kind_tag}] {item.get('template_name', '')[:12]} | s{item.get('source_slide', '?')}"
        if item.get('shape_id'):
            label += f"/sh{item['shape_id']}"
        if item.get('native_size_pt'):
            w_pt, h_pt = item['native_size_pt']
            label += f" ({int(round(w_pt))}x{int(round(h_pt))}pt)"
        draw.rectangle((x0, y0, x0 + tw, y0 + header_h), fill=(30, 41, 59))
        draw.text((x0 + 8, y0 + 8), label, fill=(248, 250, 252), font=font)

        with Image.open(item['preview']) as im:
            im = im.convert('RGB')
            im.thumbnail((tw, th), Image.Resampling.LANCZOS)
            px = x0 + (tw - im.width) // 2
            py = y0 + header_h + (th - im.height) // 2
            canvas.paste(im, (px, py))

    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, optimize=True)
    return {'path': str(out), 'tiles': len(picked), 'sha256': w.sha(out)}


def _revision_dir(tpl_dir):
    active_file = tpl_dir / 'active.json'
    if active_file.is_file():
        rev = w.read_json(active_file).get('revision')
        if rev:
            for candidate in (tpl_dir / 'revisions' / rev, tpl_dir / rev):
                if candidate.is_dir():
                    return candidate, rev
    return tpl_dir, 'default'


# Each alias family counts once. A page description outweighs a whole-deck label.
DIAGRAM_GROUPS = (
    ('流程', '流程图', '工作流', '流程框图', 'flowchart', 'flow', 'process', '算法流程', '实验流程'),
    ('研究框架', '框架图', '研究框架图', '科研框架图', '框架', 'framework'),
    ('技术路线图', '路线图', '路线', '技术路线', '研究路线', 'roadmap'),
    ('架构', '系统架构', '架构图', '系统架构图', '模块图', 'architecture'),
    ('时间轴', '时间线', '双轨', '里程碑', '发展历程', '技术演进', 'timeline'),
    ('闭环', '反馈', '循环', '迭代', 'loop'),
    ('多分支', '分支', '并行', '分流', '汇聚', '汇合', '分叉'),
)
ALIASES = {word: group for group in DIAGRAM_GROUPS for word in group}


def _match_score(tokens, detail, template):
    detail, template = detail.casefold().replace('native-process', ''), template.casefold()
    score = 0
    for term in tokens:
        group = ALIASES.get(term, (term,))
        if any(word in detail for word in group):
            score += 36
        elif term in SPECIFIC_DIAGRAMS and term not in ALIASES:
            return None
        elif any(word in template for word in group):
            score += 5
    return score if score or not tokens else None


def _diverse(hits):
    # Keep the complete ranking after the first sheet. Never promote a failed import.
    counts, front, rest = {}, [], []
    for item in hits:
        key = re.sub(r'（[^）]*校徽[^）]*）|[-－]?[0-9]+页全集$', '', item['template_name'])
        if len(front) < 9 and counts.get(key, 0) < 2:
            front.append(item)
            counts[key] = counts.get(key, 0) + 1
        else:
            rest.append(item)
    return front + rest


def _preflight_imports(matches, target, theme):
    """Check the actual donor and target before offering cross-deck import parameters."""
    from import_objects import explicit_native_component, prepare_donor

    grouped = {}
    for match in matches:
        if not match['import_hint']:
            continue
        if match.get('fits_with_safe_scale') is False:
            match.update(import_hint=None, import_status='region_too_small',
                         import_note='目标区域不足，请放大区域或选其他版式。')
            continue
        grouped.setdefault(match['template_id'], []).append(match)
    for template_id, group in grouped.items():
        source = Path(group[0]['import_hint']['from_pptx'])
        if w.sha(source) != template_id:
            for match in group:
                match.update(import_hint=None, import_status='source_changed',
                             import_note='缓存原稿已变更，请重新校验模板库。')
            continue
        package, slides = w.entries(source), w.refs(source)
        for match in group:
            options = dict(match['import_hint'], cs_font=theme['latin_font'])
            if match.get('table_grid'):
                options['table'] = {}
            try:
                number = options['source_slide']
                if not 1 <= number <= len(slides):
                    raise ValueError('Registered slide is outside the donor')
                _, node, _ = prepare_donor(package, slides[number - 1].part_name, options, theme)
                explicit_native_component(target, package, node)
            except ValueError as error:
                match.update(import_hint=None, import_status='use_source_slide', import_note=str(error))
            else:
                match['import_status'] = 'style_checked'


def find_assets(
    *,
    query='',
    profile='general',
    content_shape=None,
    item_count=None,
    item_tolerance=1,
    kind='both',
    target_pptx=None,
    target_region_pt=None,
    library=None,
    top_k=6,
    contact_sheet=None,
    donor_only=False,
    mode="default",
    use_preferences=True,
):
    """Search active templates and distinguish registered components from raw objects."""
    root = reg.library_root(library)
    paper = mode == 'paper-figure'
    preference_path = root / ('figure-preferences.json' if paper else 'ppt-preferences.json')
    preferences = w.read_json(preference_path) if use_preferences and preference_path.is_file() else {}
    scope_path = root / 'diagram-pages.json'
    diagram_pages = w.read_json(scope_path) if paper and scope_path.is_file() else {}
    def preference(tid, slide):
        if diagram_pages and slide not in diagram_pages.get(tid, ()):
            return None
        choices = preferences.get('choices', {})
        if not paper and choices.get(tid) == 'hide':
            return None
        choice = choices.get(f'{tid}@{slide}')
        if choice == 'hide' or (preferences.get('only') and choice != 'keep'):
            return None
        return 60 if choice == 'keep' else 0

    labels_path = root / 'template-labels.json'
    labels = w.read_json(labels_path) if labels_path.is_file() else {}
    tokens = [tok.strip().casefold() for tok in re.split(r'[\s,，、/]+', query or '') if tok.strip()]
    prefers_donor = donor_only or any(tok in ALIASES or tok in DIAGRAM_TERMS or tok in SPECIFIC_DIAGRAMS for tok in tokens)
    target_theme = extract_target_theme(target_pptx) if target_pptx else None

    page_hits = []
    comp_hits = []
    inventory = []
    stats = {'templates_scanned': 0, 'donor_libraries': 0, 'pages_scanned': 0, 'components_scanned': 0,
             'reviewed_usable': 0, 'excluded_pages': 0}

    templates_dir = root / 'templates'
    snapshot = None
    if templates_dir.is_dir():
        for tpl_dir in sorted(templates_dir.iterdir()):
            if not tpl_dir.is_dir() or not reg.HASH.fullmatch(tpl_dir.name):
                continue
            tid = tpl_dir.name
            lbl = labels.get(tid, {})
            if lbl.get('archived'):
                continue
            is_donor = bool(lbl.get('donor_only', False))
            if donor_only and not is_donor:
                continue
            stats['templates_scanned'] += 1
            if is_donor:
                stats['donor_libraries'] += 1

            rdir, rev = _revision_dir(tpl_dir)
            manifest_path = rdir / 'manifest.json'
            source_pptx = None
            if (tpl_dir / 'source.pptx').is_file():
                source_pptx = str(tpl_dir / 'source.pptx')
            elif manifest_path.is_file():
                source_pptx = w.read_json(manifest_path).get('source')
            t_name = lbl.get('name', tid[:12])
            t_purpose = lbl.get('purpose', '')
            template_text = f'{t_name} {t_purpose}'
            t_profiles = lbl.get('profiles') or []
            prof_bonus = 20 if profile in t_profiles else (8 if profile == 'general' else 0)
            donor_bonus = 12 if (is_donor and prefers_donor) else 0

            if mode == 'paper-figure':
                donor_bonus = 16 if is_donor else 0
                prof_bonus = min(prof_bonus, 6)

            pc_path = rdir / 'page-catalog.json'
            from_snapshot = False
            try:
                pages = w.read_json(pc_path).get('pages', []) if pc_path.is_file() else []
            except PermissionError:
                # Keep current scope and preferences. Never infer component inventory
                # or reuse another library's review decisions from a page snapshot.
                if not (paper and kind == 'pages' and diagram_pages and root == reg.library_root(None)):
                    raise
                from figure_picker import snapshot_pages
                if snapshot is None:
                    snapshot = snapshot_pages()
                pages = snapshot.get(tid, [])
                from_snapshot = True
                stats['snapshot_catalogs'] = stats.get('snapshot_catalogs', 0) + 1
            excluded = {page['slide'] for page in pages if page.get('excluded_reason')}
            stats['excluded_pages'] += len(excluded)
            if kind in {'both', 'pages'} and pages:
                for page in pages:
                    if not page.get('reviewed') or page['slide'] in excluded:
                        continue
                    stats['pages_scanned'] += 1
                    sem = page.get('semantics') or {}
                    search_blob = ' '.join([
                        sem.get('purpose', ''),
                        sem.get('pattern', ''), sem.get('layout_group', ''),
                        ' '.join(sem.get('uses', [])),
                    ])
                    relevance = _match_score(tokens, search_blob, template_text)
                    if relevance is None:
                        continue
                    s_num = page['slide']
                    prev = rdir / 'previews' / f'slide-{s_num:03d}.png'
                    if not from_snapshot and not prev.is_file():
                        continue
                    score = relevance + prof_bonus + donor_bonus + (5 if lbl.get('clean_branding') else 0)
                    priority = preference(tid, s_num)
                    if priority is None:
                        continue
                    score += priority
                    if mode == 'paper-figure':
                        if sem.get('page_role') in {'cover','ending','toc','chapter'}:
                            continue
                        uses = sem.get('uses', [])
                        if any(t in ALIASES and ALIASES[t][0] == '技术路线图' for t in tokens) and '技术路线图' in t_name:
                            score += 14
                        if any(t in uses for t in tokens if t not in ALIASES['流程']):
                            score += 5
                        if '流程' in uses or '流程图' in uses:
                            score += 4 if any(t in ALIASES['流程'] for t in tokens) else 0
                        if '论文插图' in uses:
                            score += 9 + (3 if '中文' in uses else 0)
                        if any(term in sem.get('purpose', '') for term in ('计划','汇报','简历','目录')):
                            score -= 12
                        if tokens and not _match_score(tokens, search_blob, ''):
                            continue
                        if '多分支' in uses and '流程图' in uses and '研究框架' in uses:
                            score += 4
                    page_hits.append({
                        'kind': 'page',
                        'score': score,
                        'template_id': tid,
                        'template_name': t_name,
                        'donor_only': is_donor,
                        'profiles': t_profiles,
                        'source_slide': s_num,
                        'source_pptx': source_pptx,
                        'preview': None if from_snapshot else str(prev),
                        'pattern': sem.get('pattern'),
                        'purpose': sem.get('purpose'),
                        'page_role': sem.get('page_role'),
                        'primary_shapes': sem.get('primary_shapes', []),
                        'review_note': sem.get('review_note'),
                        'brand_note': lbl.get('brand_note'),
                        'uses': sem.get('uses', []),
                    })

            if kind in {'both', 'components'}:
                reg_path = rdir / 'registry.json'
                if reg_path.is_file():
                    registry_hash = w.sha(reg_path)
                    for rec in w.read_json(reg_path).get('components', []):
                        stats['components_scanned'] += 1
                        if rec['source_slide'] in excluded:
                            continue
                        registered = rec.get('reviewed') is True and rec.get('usable') is True
                        stats['reviewed_usable'] += int(registered)
                        shapes = rec.get('content_shapes') or ([rec['content_shape']] if rec.get('content_shape') else [])
                        if content_shape and content_shape not in shapes:
                            continue
                        if item_count is not None:
                            rec_count = rec.get('item_count')
                            if not isinstance(rec_count, int) or abs(rec_count - item_count) > item_tolerance:
                                continue
                        search_blob = ' '.join([
                            rec.get('name') or '', rec.get('description') or '',
                            rec.get('use_when', ''), ' '.join(shapes),
                            ' '.join(rec.get('tags', [])),
                        ])
                        relevance = _match_score(tokens, search_blob, template_text)
                        if relevance is None:
                            continue
                        crop = rec.get('preview')
                        prev = (rdir / crop.replace('\\', '/')) if crop else None
                        if prev is None or not prev.is_file():
                            prev = rdir / 'previews' / f"slide-{rec['source_slide']:03d}.png"
                        if not prev.is_file():
                            continue

                        box = rec.get('box_emu') or {}
                        w_pt = round(box.get('width', 0) / 12700.0, 1)
                        h_pt = round(box.get('height', 0) / 12700.0, 1)
                        scale_info = {}
                        if target_region_pt and w_pt > 0 and h_pt > 0:
                            rw, rh = target_region_pt[2], target_region_pt[3]
                            fit_scale = min(rw / w_pt, rh / h_pt, 1.0)
                            scale_info = {
                                'suggested_scale': round(fit_scale, 3),
                                'fits_with_safe_scale': 0.75 <= fit_scale <= 1.15,
                            }

                        count_bonus = 10 if (item_count is not None and rec.get('item_count') == item_count) else 0
                        scale_bonus = 8 if scale_info.get('fits_with_safe_scale') else (-10 if scale_info and not scale_info.get('fits_with_safe_scale') else 0)
                        priority = preference(tid, rec['source_slide'])
                        if priority is None:
                            continue
                        score = relevance + prof_bonus + donor_bonus + count_bonus + scale_bonus + priority
                        if not registered:
                            inventory.append({
                                'kind': 'inventory', 'score': score, 'template_id': tid, 'template_name': t_name,
                                'source_pptx': source_pptx, 'source_slide': rec['source_slide'], 'shape_id': rec['shape_id'],
                                'name': rec.get('name'), 'preview': str(prev), 'reviewed': bool(rec.get('reviewed')),
                                'usable': bool(rec.get('usable')), 'limits': rec.get('limits', []),
                            })
                            continue

                        slots = [s for s in rec.get('slots', []) if not s.get('static')]
                        hint = {
                            'from_pptx': source_pptx,
                            'source_sha256': tid,
                            'source_slide': rec['source_slide'],
                            'shape_id': rec['shape_id'],
                            'style_policy': 'explicit_native',
                            'auto_theme_adapt': True,
                            'materialize_styles': True,
                            'registered_component': {
                                'library': str(root),
                                'component_id': rec['component_id'],
                                'revision': rev,
                                'registry_sha256': registry_hash,
                            },
                        }
                        if target_theme:
                            hint['latin_font'] = target_theme['latin_font']
                            hint['ea_font'] = target_theme['ea_font']
                        if scale_info.get('fits_with_safe_scale') and scale_info['suggested_scale'] < 0.999:
                            hint['scale'] = scale_info['suggested_scale']

                        status = 'target_required'
                        if not source_pptx or not Path(source_pptx).is_file():
                            status = 'missing_source'
                        elif any(slot.get('kind') == 'image' for slot in slots):
                            status = 'image_slots'
                        comp_hits.append({
                            'kind': 'component',
                            'score': score,
                            'template_id': tid,
                            'template_name': t_name,
                            'donor_only': is_donor,
                            'component_id': rec['component_id'],
                            'name': rec.get('name'),
                            'content_shape': content_shape or (shapes[0] if shapes else None),
                            'content_shapes': shapes,
                            'item_count': rec.get('item_count'),
                            'source_slide': rec['source_slide'],
                            'shape_id': rec['shape_id'],
                            'native_size_pt': [w_pt, h_pt],
                            'editable_slots': len(slots),
                            'preview': str(prev),
                            'import_hint': hint if status == 'target_required' else None,
                            'import_status': status,
                            'brand_note': lbl.get('brand_note'),
                            'table_grid': rec.get('table_grid'),
                            **scale_info,
                        })

    page_hits.sort(key=lambda x: (-x['score'], x['template_id'], x['source_slide']))
    if target_theme and comp_hits:
        _preflight_imports(comp_hits, w.entries(target_pptx), target_theme)
    comp_hits.sort(key=lambda x: (bool(target_theme and not x['import_hint']), -x['score'],
                                  x['template_id'], x['source_slide'], str(x['shape_id'])))
    inventory.sort(key=lambda item: -item['score'])
    if (tokens and prefers_donor) or mode == 'paper-figure':
        page_hits = _diverse(page_hits)
        if not target_theme:
            comp_hits = _diverse(comp_hits)
    top_pages = page_hits[:top_k]
    for item in top_pages:
        if item['preview'] is None:
            from figure_picker import source_preview
            item['preview'] = str(source_preview(item['source_pptx'], item['template_id'], item['source_slide']))
    top_comps = comp_hits[:top_k]

    sheet_info = None
    if contact_sheet:
        combined = []
        for idx in range(max(len(top_comps), len(top_pages))):
            if idx < len(top_comps):
                combined.append(top_comps[idx])
            if idx < len(top_pages):
                combined.append(top_pages[idx])
        if combined:
            sheet_info = render_contact_sheet(combined, contact_sheet)

    return {
        'schema': SCHEMA,
        'criteria': {
            'query': query, 'mode': mode, 'profile': profile, 'content_shape': content_shape,
            'item_count': item_count, 'item_tolerance': item_tolerance,
            'kind': kind, 'donor_only': donor_only, 'target_region_pt': target_region_pt,
        },
        'library_stats': stats,
        'target_theme': target_theme,
        'components': top_comps,
        'inventory': inventory[:top_k],
        'pages': top_pages,
        'contact_sheet': sheet_info,
    }
