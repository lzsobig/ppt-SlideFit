"""Explicit package cleanup and size-limited editable delivery."""
import io
import posixpath
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path

from PIL import Image

import workbench as w

ASSET_PREFIXES = ('ppt/media/', 'ppt/embeddings/')
EMU_PER_INCH = 914400


def relationships(data):
    for name, payload in data.items():
        if not name.endswith('.rels'):
            continue
        owner = '' if name == '_rels/.rels' else posixpath.join(
            posixpath.dirname(posixpath.dirname(name)), posixpath.basename(name)[:-5])
        yield name, owner, w.xml(payload)


def cleanup(data, slide_parts):
    """Drop unused slide image relationships and only assets with no incoming link."""
    used = set()
    for name, owner, links in list(relationships(data)):
        if owner in slide_parts:
            # Search all attribute values, including markup compatibility branches and VML.
            referenced = {value for node in w.xml(data[owner]).iter() for value in node.attrib.values()}
            unused = [rel for rel in links if rel.get('Type', '').endswith('/image')
                      and rel.get('TargetMode') != 'External' and rel.get('Id') not in referenced]
            for rel in unused:
                links.remove(rel)
            if unused:
                data[name] = w.dump_xml(links)
        for rel in links:
            if rel.get('TargetMode') != 'External':
                used.add(w.resolve(owner, rel.get('Target', '').split('#', 1)[0]))
    removed = sorted(name for name in data if name.startswith(ASSET_PREFIXES)
                     and name not in used and w.rels_name(name) not in data)
    if removed:
        types = w.xml(data['[Content_Types].xml'])
        for node in list(types):
            if (node.get('PartName') or '').lstrip('/') in removed:
                types.remove(node)
        data['[Content_Types].xml'] = w.dump_xml(types)
        for name in removed:
            del data[name]
    return removed


def crop_factors(fill):
    width = height = 1.0
    crop = fill.find(f'{{{w.A}}}srcRect')
    if crop is not None:
        def value(key):
            raw = crop.get(key, '0')
            return float(raw[:-1]) / 100 if raw.endswith('%') else int(raw) / 100000
        width -= value('l') + value('r')
        height -= value('t') + value('b')
    return width, height


def editable_raster_uses(data, scene):
    """Record maximum display requirements only when every reference is understood."""
    pages = {page['part']: page for page in scene['slides']}
    uses = defaultdict(list)
    blocked = set()
    for _, owner, links in relationships(data):
        incoming = {rel.get('Id'): w.resolve(owner, rel.get('Target', '').split('#', 1)[0])
                    for rel in links if rel.get('TargetMode') != 'External'}
        targets = {rid: target for rid, target in incoming.items() if target.startswith('ppt/media/')}
        if not targets:
            continue
        if owner not in pages:
            blocked.update(targets.values())
            continue
        root = w.xml(data[owner])
        measured = {obj['shape_id']: obj for obj in pages[owner]['objects'] if not obj['limits']}
        known = set()
        for ident, node in w.objects(root).items():
            fill = w.blip_fill_node(node)
            if fill is None or ident not in measured or fill.find(f'{{{w.A}}}tile') is not None:
                continue
            blip = fill.find(f'{{{w.A}}}blip')
            if blip is None or len(blip) or blip.get(f'{{{w.R}}}link'):
                continue
            rid = blip.get(f'{{{w.R}}}embed')
            if rid not in targets:
                continue
            box = measured[ident]['box_emu']
            try:
                crop = crop_factors(fill)
            except (ValueError, TypeError):
                continue
            stretch = fill.find(f'{{{w.A}}}stretch/{{{w.A}}}fillRect')
            if min(crop) <= 0 or (stretch is not None and any(v not in ('0', '0%') for v in stretch.attrib.values())):
                continue
            uses[targets[rid]].append(tuple(box[key] / EMU_PER_INCH / fraction for key, fraction in zip(('cx', 'cy'), crop)))
            known.add(blip)
        for node in root.iter():
            if node not in known:
                blocked.update(targets[v] for v in node.attrib.values() if v in targets)
    return {name: (max(x for x, _ in dims), max(y for _, y in dims))
            for name, dims in uses.items() if name not in blocked}


def reduced_bitmap(original, target, dpi, quality):
    try:
        with Image.open(io.BytesIO(original)) as source:
            if source.format not in {'JPEG', 'PNG'} or getattr(source, 'is_animated', False):
                return original
            if source.getexif().get(274, 1) != 1:
                return original
            scale = min(1.0, max(dpi * inches / pixels for inches, pixels in zip(target, source.size)))
            if scale >= 1 and source.format == 'PNG':
                return original
            resized = source.resize(tuple(max(1, round(n * scale)) for n in source.size), Image.Resampling.LANCZOS) if scale < 1 else source
            payload = io.BytesIO()
            options = {'optimize': True}
            if source.format == 'JPEG':
                options['quality'] = quality
            if source.info.get('icc_profile'):
                options['icc_profile'] = source.info['icc_profile']
            if source.format == 'PNG' and 'transparency' in source.info:
                resized = resized.convert('RGBA')
            resized.save(payload, format=source.format, **options)
    except (ValueError, OSError, Image.DecompressionBombError):
        return original
    return payload.getvalue() if payload.tell() < len(original) else original


def write_delivery(src, dst, data, result, overwrite=False, candidate=None):
    import os
    dst = Path(dst).resolve()
    audit = dst.with_suffix('.audit.json')
    if dst == src or (not overwrite and (dst.exists() or audit.exists())):
        raise ValueError('Use a new delivery path')
    if candidate is None:
        if overwrite:
            w.save_package(dst, data)
        else:
            w.publish_package(dst, data)
    elif overwrite:
        os.replace(candidate, dst)
    else:
        os.link(candidate, dst)
    result.update(source=str(src), output=str(dst), output_sha256=w.sha(dst),
                  bytes_before=src.stat().st_size, bytes_after=dst.stat().st_size)
    result['bytes_saved'] = result['bytes_before'] - result['bytes_after']
    if overwrite:
        w.write_json(audit, result)
    else:
        w.write_new_json(audit, result)
    return result


def gc_package(src_pptx, dst_pptx, *, overwrite=False):
    src = Path(src_pptx).resolve()
    data = w.entries(src)
    removed = cleanup(data, {ref.part_name for ref in w.refs(src)})
    return write_delivery(src, dst_pptx, data, {'removed_parts': removed, 'editable': True}, overwrite)


def export_delivery(src_pptx, dst_pptx, *, max_mb=50.0, mode='editable', target_dpi=220, min_dpi=130):
    from layout import package_scene

    if not w.finite_number(max_mb) or max_mb <= 0 or not min_dpi <= target_dpi <= 1200:
        raise ValueError('Size limit must be positive and DPI must be between the minimum and 1200')
    if mode == 'rasterized-4k':
        return rasterized_delivery(src_pptx, dst_pptx, max_mb)
    if mode != 'editable':
        raise ValueError('Unknown delivery mode')
    src, dst = Path(src_pptx).resolve(), Path(dst_pptx).resolve()
    if dst == src or dst.exists() or dst.with_suffix('.audit.json').exists():
        raise ValueError('Use a new delivery path')
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = w.entries(src)
    refs = list(w.refs(src))
    removed = cleanup(data, {ref.part_name for ref in refs})
    limit = int(max_mb * 1_000_000)
    changed = set()
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix='.export-') as folder:
        candidate = Path(folder) / 'delivery.pptx'
        w.save_package(candidate, data)
        if candidate.stat().st_size > limit:
            targets = editable_raster_uses(data, package_scene(data, refs))
            originals = {name: data[name] for name in sorted(targets, key=lambda k: -len(data[k]))}
            estimated = candidate.stat().st_size
            for dpi, quality in ((target_dpi, 90), (max(min_dpi, min(180, target_dpi)), 84), (min_dpi, 76)):
                for name, original in originals.items():
                    reduced = reduced_bitmap(original, targets[name], dpi, quality)
                    if len(reduced) < len(data[name]):
                        estimated -= len(data[name]) - len(reduced)
                        data[name] = reduced
                        changed.add(name)
                    if estimated <= limit:
                        w.save_package(candidate, data)
                        estimated = candidate.stat().st_size
                        if estimated <= limit:
                            break
                w.save_package(candidate, data)
                estimated = candidate.stat().st_size
                if estimated <= limit:
                    break
        largest = sorted(((name, len(value)) for name, value in data.items() if name.startswith(ASSET_PREFIXES)),
                         key=lambda item: -item[1])[:5]
        with zipfile.ZipFile(candidate) as package:
            entries = sorted(package.infolist(), key=lambda item: -item.compress_size)
            embedded_font_bytes = sum(item.compress_size for item in entries if item.filename.startswith('ppt/fonts/'))
            largest_parts = [{'name': item.filename, 'compressed_bytes': item.compress_size} for item in entries[:5]]
        result = {'editable': True, 'delivery_mode': mode, 'removed_parts': removed,
                  'largest_parts': largest_parts, 'embedded_font_bytes': embedded_font_bytes,
                  'optimized_parts': sorted(changed), 'limit_bytes': limit,
                  'limit_not_met': candidate.stat().st_size > limit, 'largest_assets': largest}
        return write_delivery(src, dst, data, result, candidate=candidate)


def rasterized_delivery(src_pptx, dst_pptx, max_mb):
    from pptx import Presentation
    from render_powerpoint import render

    src = Path(src_pptx).resolve()
    dst = Path(dst_pptx).resolve()
    if dst == src or dst.exists() or dst.with_suffix('.audit.json').exists():
        raise ValueError('Use a new delivery path')
    dst.parent.mkdir(parents=True, exist_ok=True)
    limit = int(max_mb * 1_000_000)
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix='.raster-') as folder:
        folder = Path(folder)
        preview = folder / 'render'
        report = render(src, preview, skip_pdf=True, pixel_width=3840)
        deck = Presentation()
        size = report['canvas_emu']
        deck.slide_width, deck.slide_height = size['width'], size['height']
        for number in report['rendered_slides']:
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            payload = io.BytesIO()
            with Image.open(preview / f'slide-{number:03d}.png') as image:
                image.convert('RGB').save(payload, format='JPEG', quality=93, optimize=True)
            payload.seek(0)
            slide.shapes.add_picture(payload, 0, 0, deck.slide_width, deck.slide_height)
        candidate = folder / 'delivery.pptx'
        deck.save(candidate)
        result = {'editable': False, 'delivery_mode': 'rasterized-4k', 'limit_bytes': limit,
                  'limit_not_met': candidate.stat().st_size > limit,
                  'warning': 'All slides flattened to images; not editable'}
        return write_delivery(src, dst, None, result, candidate=candidate)
