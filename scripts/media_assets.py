#!/usr/bin/env python3
"""Extract referenced material images without inventing their meaning or page numbers."""
import argparse
import hashlib
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
import pdf_assets
import workbench as w


def extract(sources, output, pdf_regions=None):
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Use a new manifest path')
    sources = [Path(source).resolve() for source in sources]
    regions = pdf_assets.load_regions(pdf_regions, [p for p in sources if p.suffix.lower() == '.pdf'])
    output.parent.mkdir(parents=True, exist_ok=True)
    assets, documents, warnings = {}, [], []

    def add(payload, context, source_kind):
        try:
            with Image.open(io.BytesIO(payload)) as im:
                if im.format not in {'PNG', 'JPEG', 'WEBP'} or getattr(im, 'is_animated', False):
                    raise ValueError('Unsupported or animated image')
                size, fmt = im.size, im.format
                im.verify()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            warnings.append({'context': context, 'reason': str(exc)})
            return
        digest = hashlib.sha256(payload).hexdigest()
        if context.get('crop_space') == pdf_assets.CROP_SPACE:
            context = dict(context, asset_sha256=digest)
        ident = 'img-' + digest
        if ident not in assets:
            path = output.parent / (digest + {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}[fmt])
            if path.exists() and path.read_bytes() != payload:
                raise ValueError('Image cache conflict')
            if not path.exists():
                path.write_bytes(payload)
            assets[ident] = {'id': ident, 'path': str(path), 'sha256': digest,
                             'width': size[0], 'height': size[1], 'source_kind': source_kind,
                             'reviewed': False, 'usage': None, 'description': '', 'tags': [], 'contexts': []}
        assets[ident]['contexts'].append(context)

    for source in sources:
        suffix = source.suffix.lower()
        if suffix == '.pdf':
            pdf = source.read_bytes()
            source_hash = hashlib.sha256(pdf).hexdigest()
        else:
            source_hash = w.sha(source)
        documents.append({'path': str(source), 'sha256': source_hash})
        base_context = {'source': str(source), 'source_sha256': source_hash}
        if suffix == '.pdf':
            if source not in regions:
                warnings.append({'context': base_context, 'reason':
                    'No explicit PDF regions. Run pdf_assets.py inspect, review the previews, then pass --pdf-regions.'})
                continue
            for payload, context in pdf_assets.render_regions(pdf, source, source_hash, regions[source]):
                add(payload, dict(base_context, **context), 'extracted')
            continue
        if suffix not in {'.pptx', '.docx'}:
            add(source.read_bytes(), base_context, 'provided')
            continue
        package = w.entries(source)

        def picture(part, blip, context):
            rid = blip.get(f'{{{w.R}}}embed')
            relations = w.rels_name(part)
            if not rid or relations not in package:
                warnings.append({'context': context, 'reason': 'linked or unresolved image'})
                return
            relation = next((r for r in w.xml(package[relations]) if r.get('Id') == rid), None)
            if relation is None or relation.get('TargetMode') == 'External' or not relation.get('Type', '').endswith('/image'):
                warnings.append({'context': context, 'reason': 'not an embedded image'})
                return
            media = w.resolve(part, relation.get('Target', ''))
            if media not in package:
                raise ValueError('Missing embedded material image')
            add(package[media], dict(context, media_part=media), 'extracted')

        if suffix == '.pptx':
            for number, ref in enumerate(w.refs(source), 1):
                root = w.xml(package[ref.part_name])
                for ident, node in w.objects(root).items():
                    for blip in node.xpath('./p:blipFill/a:blip', namespaces=w.NS):
                        picture(ref.part_name, blip, dict(base_context, slide=number, shape_id=ident))
        else:
            root = w.xml(package['word/document.xml'])
            # Word page numbers require a layout engine; use stable paragraph order instead.
            word_ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            for number, para in enumerate(root.xpath('//w:p', namespaces=word_ns), 1):
                text = ''.join(para.xpath('.//*[local-name()="t"]/text()'))
                for blip in para.xpath('.//a:blip', namespaces=w.NS):
                    if blip.xpath('ancestor::w:p[1]', namespaces=word_ns) == [para]:
                        picture('word/document.xml', blip, dict(base_context, paragraph=number, nearby_text=text))
    result = {'schema': 'ppt-slidefit-material-assets.v1', 'sources': documents,
              'assets': list(assets.values()), 'warnings': warnings,
              'limits': 'Image bytes and source locations only; visual semantics require review.'}
    w.write_json(output, result)
    return result


def verify(path):
    catalog = w.read_json(path)
    if not isinstance(catalog, dict) or catalog.get('schema') != 'ppt-slidefit-material-assets.v1':
        raise ValueError('Unsupported image manifest')
    for key in ('sources', 'assets'):
        if not isinstance(catalog.get(key), list) or any(not isinstance(item, dict) for item in catalog[key]):
            raise ValueError('Image manifest needs sources/assets object arrays')
    source_hashes = {}
    for source in catalog['sources']:
        if w.sha(source['path']) != source['sha256']:
            raise ValueError('Material source changed after extraction')
        source_hashes[source['path']] = source['sha256']
    ids = set()
    for asset in catalog['assets']:
        if asset['id'] in ids:
            raise ValueError('Duplicate asset ID')
        ids.add(asset['id'])
        if w.sha(asset['path']) != asset['sha256']:
            raise ValueError('Material image changed after extraction')
        for context in asset.get('contexts', []):
            if not isinstance(context, dict):
                raise ValueError('Material image contexts must be objects')
            source_path = context.get('source')
            pdf_source = isinstance(source_path, str) and Path(source_path).suffix.lower() == '.pdf'
            if context.get('crop_space') == pdf_assets.CROP_SPACE or pdf_source:
                pdf_assets.validate_region(context, 'PDF asset context')
                if (context.get('crop_space') != pdf_assets.CROP_SPACE
                        or source_path not in source_hashes
                        or context.get('source_sha256') != source_hashes[source_path]
                        or context.get('asset_sha256') != asset['sha256'] or asset['id'] != 'img-' + asset['sha256']):
                    raise ValueError('PDF asset provenance does not match the material manifest')
    return catalog


def atlas(catalog_path, output_dir):
    """Paginated contact sheets for agent review; never change source image bytes."""
    catalog = verify(catalog_path)
    output_dir = Path(output_dir).resolve()
    if output_dir.exists():
        raise ValueError('Use a new image preview directory')
    output_dir.mkdir(parents=True)
    sheets = []
    for start in range(0, len(catalog['assets']), 20):
        subset = catalog['assets'][start:start + 20]
        sheet = Image.new('RGB', (1000, 5 * 190), 'white')
        draw = ImageDraw.Draw(sheet)
        mapping = []
        for offset, asset in enumerate(subset):
            x, y = (offset % 4) * 250, (offset // 4) * 190
            with Image.open(asset['path']) as original:
                thumb = ImageOps.contain(ImageOps.exif_transpose(original).convert('RGBA'), (240, 155))
                sheet.paste(thumb, (x + (250 - thumb.width) // 2, y), thumb)
            label = f"{start + offset + 1:03d} {asset['id'][4:20]}"
            draw.text((x + 8, y + 160), label, fill='black')
            mapping.append({'label': label, 'asset_id': asset['id'], 'contexts': asset['contexts']})
        path = output_dir / f'assets-{start // 20 + 1:03d}.jpg'
        sheet.save(path, quality=90)
        sheets.append({'path': str(path), 'items': mapping})
    w.write_json(output_dir / 'atlas.json', {'sheets': sheets})
    return sheets


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources', nargs='+')
    parser.add_argument('-o', '--output', required=True, help='new asset manifest path')
    parser.add_argument('--atlas', action='store_true', help='create paginated image contact sheets')
    parser.add_argument('--pdf-regions', help='JSON list of reviewed PDF page regions')
    args = parser.parse_args()
    try:
        result = extract(args.sources, args.output, args.pdf_regions)
        if args.atlas:
            atlas(args.output, Path(args.output).resolve().parent / 'previews')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Extracted {len(result['assets'])} unique images; {len(result['warnings'])} warnings; visual review pending")
