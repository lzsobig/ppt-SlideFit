"""Apply a scoped, replayable native layout plan to existing slide objects."""
import argparse
from pathlib import Path
from time import perf_counter

import workbench as w
from typography import set_box

PT = 12700


def native_placement(root, node, ident, edit, canvas):
    box = edit['box']
    if (not isinstance(box, list) or len(box) != 4 or not all(w.finite_number(n) for n in box)):
        raise ValueError('box must be [x, y, width, height] in slide points')
    if any(n > max(canvas) / PT or n < 0 for n in box):
        raise ValueError(f'Shape {ident} placement falls outside the slide')
    x, y, width, height = (round(n * PT) for n in box)
    if min(x, y) < 0 or min(width, height) <= 0 or x + width > canvas[0] or y + height > canvas[1]:
        raise ValueError(f'Shape {ident} placement falls outside the slide')
    xf = node.find(f'{{{w.P}}}spPr/{{{w.A}}}xfrm')
    if xf is None or int(xf.get('rot', '0')) or any(xf.get(k, '0') not in ('0', 'false') for k in ('flipH', 'flipV')):
        raise ValueError(f'Shape {ident} needs an explicit, unrotated and unflipped transform')
    targets = root.xpath('.//p:spTgt/@spid | .//a:stCxn/@id | .//a:endCxn/@id', namespaces=w.NS)
    if ident in targets:
        raise ValueError(f'Shape {ident} is animated or connected and needs specialist layout review')
    fit = edit.get('fit')
    if node.tag == f'{{{w.P}}}pic':
        if fit != 'contain':
            raise ValueError('Pictures must explicitly use contain')
        extent = xf.find(f'{{{w.A}}}ext')
        if extent is None:
            raise ValueError('Picture has no explicit extent')
        old_width, old_height = int(extent.get('cx')), int(extent.get('cy'))
        if min(old_width, old_height) <= 0:
            raise ValueError('Picture extent must be positive')
        scale = min(width / old_width, height / old_height)
        new_width, new_height = round(old_width * scale), round(old_height * scale)
        if min(new_width, new_height) <= 0:
            raise ValueError('Fitted picture extent must be positive')
        x += (width - new_width) // 2
        y += (height - new_height) // 2
        width, height = new_width, new_height
    elif fit is not None or w.blip_fill_node(node) is not None:
        raise ValueError('Picture-filled shapes require specialist layout review')
    set_box(node, dict(x=x, y=y, cx=width, cy=height))
    return [round(n / PT, 3) for n in (x, y, width, height)]


def compile_edits(source, plan, source_sha):
    if not isinstance(plan, dict) or plan.get('schema') != 'ppt-slidefit-reflow.v1' or plan.get('source_sha256') != source_sha:
        raise ValueError('Plan schema or source hash mismatch')
    data = w.entries(source)
    refs = w.refs(source)
    size = w.xml(data['ppt/presentation.xml']).find(f'{{{w.P}}}sldSz')
    canvas = int(size.get('cx')), int(size.get('cy'))
    edits = plan.get('pages')
    if not isinstance(edits, list) or not edits:
        raise ValueError('Plan needs pages')
    pages = {}
    for page in edits:
        if not isinstance(page, dict):
            raise ValueError('Plan pages must be objects')
        index = page.get('slide')
        if type(index) is not int or not 1 <= index <= len(refs) or index in pages:
            raise ValueError('Plan needs distinct valid slide numbers')
        placements = page.get('placements')
        if not isinstance(placements, list) or not placements:
            raise ValueError(f'Slide {index} has no declared placements')
        part = refs[index - 1].part_name
        root = w.xml(data[part])
        nodes = w.objects(root)
        changed = {}
        for edit in placements:
            if not isinstance(edit, dict):
                raise ValueError('Placements must be objects')
            ident = str(edit.get('shape_id'))
            if ident not in nodes or ident in changed or set(edit) - {'shape_id', 'box', 'text', 'node_texts', 'fit'}:
                raise ValueError(f'Unknown or duplicate placement for slide {index} shape {ident}')
            node = nodes[ident]
            if node.getparent().tag != f'{{{w.P}}}spTree' or node.tag not in (f'{{{w.P}}}sp', f'{{{w.P}}}pic'):
                raise ValueError(f'Shape {ident} needs a top-level native text, shape or picture object')
            changes = {}
            if 'box' in edit:
                changes['box_pt'] = native_placement(root, node, ident, edit, canvas)
            elif 'fit' in edit:
                raise ValueError('fit needs a box')
            if 'text' in edit or 'node_texts' in edit:
                if ('text' in edit) == ('node_texts' in edit):
                    raise ValueError('Use exactly one text edit field')
                w.replace_text(node, edit)
                changes['text_edited'] = True
            if not changes:
                raise ValueError('Each placement needs a text edit or box')
            changed[ident] = changes
        pages[index] = changed
        data[part] = w.dump_xml(root)
    return data, pages, [refs[i - 1].part_name for i in sorted(pages)]


def apply(source, plan_path, output):
    source, plan_path, output = (Path(p).resolve() for p in (source, plan_path, output))
    receipt = output.with_suffix('.reflow.json')
    if output == source or output.exists() or receipt.exists():
        raise ValueError('Use a new output path')
    plan_sha = w.sha(plan_path)
    source_sha = w.sha(source)
    data, pages, parts = compile_edits(source, w.read_json(plan_path), source_sha)
    if w.sha(source) != source_sha or w.sha(plan_path) != plan_sha:
        raise ValueError('Source or plan changed during replay')
    w.publish_package(output, data)
    result = {'source': str(source), 'source_sha256': source_sha, 'plan_sha256': plan_sha,
              'output': str(output), 'output_sha256': w.sha(output), 'pages': pages,
              'changed_parts': parts}
    w.write_new_json(receipt, result)
    return result


def trial(result, directory):
    """Render only declared pages and measure the candidate against the input."""
    from page_design import geometry_report
    from render_powerpoint import render

    started = perf_counter()
    directory = Path(directory).resolve()
    before, after = directory / 'before', directory / 'after'
    spec = ','.join(str(i) for i in sorted(result['pages']))
    left = render(result['source'], before, slides=spec, skip_pdf=True)
    right = render(result['output'], after, slides=spec, skip_pdf=True, compare_dir=before)
    if left['source_sha256'] != result['source_sha256'] or right['source_sha256'] != result['output_sha256']:
        raise ValueError('Preview and replay receipt differ')
    summary = {'slides': right['rendered_slides'], 'elapsed_seconds': round(perf_counter() - started, 2),
               'before': geometry_report(left, result['source']), 'after': geometry_report(right, result['output']),
               'comparison_images': right['compare_images'], 'visual_review': 'pending'}
    w.write_new_json(directory / 'trial.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('plan')
    parser.add_argument('-o', '--output', required=True)
    parser.add_argument('--preview-dir')
    args = parser.parse_args()
    result = apply(args.source, args.plan, args.output)
    if args.preview_dir:
        trial(result, args.preview_dir)
    print('Applied native layout on slides:', ', '.join(map(str, sorted(result['pages']))))


if __name__ == '__main__':
    main()
