#!/usr/bin/env python3
"""只裁白边，不裁标题条 —— 生图插画贴进 PPT 前的默认整理器。

与 prep_gpt_figs.py 的分工：那个默认会把图上方独立标题条一起裁掉（对论文版式合适），
本脚本**只去掉四周纯白/近白边距**，保留完整画布、图内所有标签与图例。
生图端交付的图常带 10–30% 的白边，直接贴进图位会让主体显得只有“邮票大”。

用法：
    $PY scripts/trim_margins.py images/raw/ --out images            # 批量，文件名不变
    $PY scripts/trim_margins.py a.png b.png --out images --pad 0.015
    $PY scripts/trim_margins.py images/ --out images --dry-run      # 只报尺寸，不写文件

参数：
    --thresh  0–255 的灰度差阈值，默认 10（≈每通道 10 级以内算白）
              浅蓝衬底、浅灰网格要保留时降到 6–8；扫描件噪点多时提到 14–18
    --pad     内边距 = pad × min(宽,高)，默认 0.012；不要设成 0，贴边会切到投影描边
    --max-w   可选，裁完超宽时等比缩到该像素宽（默认不缩，普通插图另行压到 ~1200 px 再量化 200 色）
    --quality JPEG 质量，默认 93；PNG 输入仍存 PNG

输出一份 JSON 摘要（原尺寸 → 裁后尺寸、裁掉比例、输出路径），便于批量核对。
"""
import argparse, json, sys
from pathlib import Path
from PIL import Image, ImageChops, ImageOps

EXTS = {'.png', '.jpg', '.jpeg', '.webp'}


def white_composite(image):
    rgba = image.convert('RGBA')
    white = Image.new('RGBA', rgba.size, 'white')
    white.alpha_composite(rgba)
    return white.convert('RGB')


def ink_mask(rgb, threshold):
    inverted = ImageChops.invert(rgb)
    red, green, blue = inverted.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value > threshold else 0)


class MultiplePanelsError(ValueError):
    pass


def _detect_vertical_panels(path, *, min_gap_px=18):
    path = Path(path)
    if type(min_gap_px) is not int or min_gap_px < 1:
        raise ValueError('min_gap_px must be a positive integer')
    with Image.open(path) as source:
        rgb = white_composite(ImageOps.exif_transpose(source))
    width, height = rgb.size
    mask = ink_mask(rgb, 10)
    occupied = mask.getprojection()[1]
    gaps = []
    start = None
    for y, row in enumerate([*occupied, 1]):
        if not row and start is None:
            start = y
        elif row and start is not None:
            if y-start >= min_gap_px and start and y < height:
                gaps.append((start, y))
            start = None
    boundaries = [0] + [(a+b)//2 for a,b in gaps] + [height]
    substantial = []
    for first,last in zip(boundaries,boundaries[1:]):
        box = mask.crop((0,first,width,last)).getbbox()
        if box and box[3]-box[1] >= height*.15 and box[2]-box[0] >= width*.45:
            substantial.append(box)
    if len(substantial) >= 3:
        raise MultiplePanelsError('Three or more stacked panels require manual splitting')
    middle = [(top, bottom) for top, bottom in gaps if .35 <= (top+bottom)/(2*height) <= .65
              and mask.crop((0, 0, width, top)).getbbox() and mask.crop((0, bottom, width, height)).getbbox()]
    if not middle:
        raise ValueError(f'No uninterrupted white band separates two vertical panels: {path.name}')
    top, bottom = max(middle, key=lambda band: (band[1]-band[0])/(1+6*abs((band[0]+band[1])/(2*height)-.5)))
    margin = max(2, round(min(width, height)*.009))

    def crop_region(first, last):
        content = mask.crop((0, first, width, last)).getbbox()
        if not content:
            raise ValueError(f'Empty panel in {path.name}')
        left, start_y, right, end_y = content
        bounds = (max(0, left-margin), max(first, first+start_y-margin),
                  min(width, right+margin), min(last, first+end_y+margin))
        return rgb.crop(bounds), bounds

    legend = None
    first_row = 0
    for start_y, end_y in gaps:
        if not (.04*height <= start_y <= .15*height and end_y <= .19*height):
            continue
        above = mask.crop((0, 0, width, start_y)).getbbox()
        below = mask.crop((0, end_y, width, top)).getbbox()
        if (above and below and (above[3]-above[1]) <= .15*height and
                above[2]-above[0] < .72*(below[2]-below[0]) and
                3*(above[3]-above[1]) < below[3]-below[1] and end_y-start_y >= .02*height):
            legend = crop_region(0, start_y)
            first_row = end_y
            break
    panels = [crop_region(first, last) for first, last in ((first_row, (top+bottom)//2), ((top+bottom)//2, height))]
    return rgb, (width, height), (top, bottom), margin, legend, panels


def split_vertical_panels(path, out_dir, *, min_gap_px=18, keep_shared_legend=True, dry=False):
    path, out_dir = Path(path), Path(out_dir)
    _, (width, height), (top, bottom), margin, legend, panels = _detect_vertical_panels(path, min_gap_px=min_gap_px)
    records = []
    for index, (panel, bounds) in enumerate(panels, 1):
        if legend and keep_shared_legend:
            strip = legend[0]
            combined = Image.new('RGB', (max(strip.width, panel.width), strip.height+panel.height+margin), 'white')
            combined.paste(strip, ((combined.width-strip.width)//2, 0))
            combined.paste(panel, ((combined.width-panel.width)//2, strip.height+margin))
            panel = combined
        dst = out_dir / f'{path.stem}_p{index}.png'
        records.append({'dst': str(dst), 'size': list(panel.size), 'aspect_ratio': round(panel.width/panel.height, 5),
                        'source_box': list(bounds)})
        if not dry:
            out_dir.mkdir(parents=True, exist_ok=True)
            panel.save(dst, optimize=True)
    legend_record = None
    if legend:
        png, bounds = legend
        dst = out_dir / f'{path.stem}_legend.png'
        legend_record = {'dst': str(dst), 'size': list(png.size), 'source_box': list(bounds), 'duplicated': keep_shared_legend}
        if not dry:
            png.save(dst, optimize=True)
    manifest = out_dir / f'{path.stem}_panels.json'
    report = {'src': str(path), 'size': [width, height], 'gap': [top, bottom], 'panels': records,
              'legend': legend_record, 'manifest': str(manifest)}
    if not dry:
        manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return report


def restack_horizontal_panels(path, out_dir, *, min_gap_px=18, gap_ratio=0.03, align='top', dry=False):
    path, out_dir = Path(path), Path(out_dir)
    if align not in {'top', 'center', 'bottom'}:
        raise ValueError("align must be 'top', 'center', or 'bottom'")
    if gap_ratio < 0:
        raise ValueError('gap_ratio must be non-negative')
    _, (width, height), (top, bottom), margin, legend, panels = _detect_vertical_panels(path, min_gap_px=min_gap_px)
    (p1, b1), (p2, b2) = panels
    h_gap = max(margin * 2, round(max(p1.width, p2.width) * gap_ratio))
    row_w = p1.width + h_gap + p2.width
    row_h = max(p1.height, p2.height)

    def y_for(panel_h):
        if align == 'center':
            return (row_h - panel_h) // 2
        if align == 'bottom':
            return row_h - panel_h
        return 0

    if legend is not None:
        strip, _ = legend
        v_gap = max(margin, round(row_h * 0.02))
        out_w = max(row_w, strip.width)
        out_h = strip.height + v_gap + row_h
        canvas = Image.new('RGB', (out_w, out_h), 'white')
        canvas.paste(strip, ((out_w - strip.width) // 2, 0))
        row_x, row_y = (out_w - row_w) // 2, strip.height + v_gap
    else:
        out_w, out_h = row_w, row_h
        canvas = Image.new('RGB', (out_w, out_h), 'white')
        row_x, row_y = 0, 0

    canvas.paste(p1, (row_x, row_y + y_for(p1.height)))
    canvas.paste(p2, (row_x + p1.width + h_gap, row_y + y_for(p2.height)))
    dst = out_dir / f'{path.stem}_horiz.png'
    if not dry:
        out_dir.mkdir(parents=True, exist_ok=True)
        canvas.save(dst, optimize=True)
    return {
        'src': str(path),
        'dst': str(dst),
        'from': [width, height],
        'to': [out_w, out_h],
        'aspect_ratio': round(out_w / out_h, 5),
        'gap': [top, bottom],
        'legend_shared': legend is not None,
        'panels': [{'source_box': list(b1), 'size': list(p1.size)}, {'source_box': list(b2), 'size': list(p2.size)}],
    }


def trim(path: Path, out_dir: Path, thresh: int, pad_ratio: float,
         max_w: int | None, quality: int, dry: bool) -> dict:
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    rgb = white_composite(im)
    w0, h0 = rgb.size

    bg = Image.new('RGB', rgb.size, (255, 255, 255))
    diff = ImageChops.difference(rgb, bg).convert('L')
    mask = diff.point(lambda v: 255 if v > thresh else 0)
    box = mask.getbbox()
    if box is None:                      # 全白图：原样输出，不裁成 1×1
        box = (0, 0, w0, h0)

    pad = int(round(pad_ratio * min(w0, h0)))
    l = max(0, box[0] - pad); t = max(0, box[1] - pad)
    r = min(w0, box[2] + pad); b = min(h0, box[3] + pad)
    out = rgb.crop((l, t, r, b))

    if max_w and out.width > max_w:
        ratio = max_w / out.width
        out = out.resize((max_w, int(round(out.height * ratio))), Image.Resampling.LANCZOS)

    dst = out_dir / path.name
    kept = (out.width * out.height) / float(w0 * h0)
    rec = {'src': str(path), 'dst': str(dst), 'from': [w0, h0], 'to': list(out.size),
           'kept_ratio': round(kept, 3), 'box': [l, t, r, b]}
    if dry:
        return rec

    out_dir.mkdir(parents=True, exist_ok=True)
    if dst.suffix.lower() in ('.jpg', '.jpeg'):
        out.save(dst, quality=quality, optimize=True, subsampling=1)
    else:
        out.save(dst, optimize=True)
    return rec


def prepare_figure(path, out_dir, *, target_ratio=None, layout_mode='auto', thresh=10,
                   pad_ratio=0.012, max_w=None, quality=93, min_gap_px=18,
                   separate_legend=False, dry=False):
    if layout_mode not in {'auto', 'single_wide', 'two_column'}:
        raise ValueError("layout_mode must be 'auto', 'single_wide', or 'two_column'")
    path, out_dir = Path(path), Path(out_dir)
    probe = trim(path, out_dir, thresh, pad_ratio, max_w, quality, True)
    trimmed_w, trimmed_h = probe['to']
    img_ratio = trimmed_w / trimmed_h if trimmed_h > 0 else 1.0
    if target_ratio is not None and img_ratio < 0.85 and target_ratio > 1.25:
        try:
            _detect_vertical_panels(path, min_gap_px=min_gap_px)
        except MultiplePanelsError:
            rec = trim(path, out_dir, thresh, pad_ratio, max_w, quality, dry)
            rec.update(action='keep_vertical_multi_panel', recommendation='保留完整竖图，请人工核对并拆分面板')
            return rec
        except ValueError:
            rec = trim(path, out_dir, thresh, pad_ratio, max_w, quality, dry)
            rec.update(action='keep_vertical_use_narrow_box', img_ratio=round(img_ratio, 4),
                       target_ratio=round(target_ratio, 4),
                       recommendation='未找到安全水平白带，保留原竖图，请改用窄竖图框（图占 35%–40%）')
            return rec
        if layout_mode in {'auto', 'single_wide'}:
            preview = restack_horizontal_panels(path, out_dir, min_gap_px=min_gap_px, dry=True)
            w, h = preview['to']
            new_ratio = w / h
            original_ratio = probe['from'][0] / probe['from'][1]
            if min(new_ratio/target_ratio, target_ratio/new_ratio) <= min(original_ratio/target_ratio, target_ratio/original_ratio):
                rec = trim(path, out_dir, thresh, pad_ratio, max_w, quality, dry)
                rec.update(action='keep_vertical_use_narrow_box', recommendation='横拼未改善目标图框适配度')
                return rec
            rec = preview if dry else restack_horizontal_panels(path, out_dir, min_gap_px=min_gap_px)
            rec.update(action='restack_horizontal', img_ratio=round(img_ratio, 4),
                       target_ratio=round(target_ratio, 4))
            return rec
        rec = split_vertical_panels(path, out_dir, min_gap_px=min_gap_px,
                                    keep_shared_legend=not separate_legend, dry=dry)
        rec.update(action='split_vertical', img_ratio=round(img_ratio, 4),
                   target_ratio=round(target_ratio, 4))
        return rec
    rec = trim(path, out_dir, thresh, pad_ratio, max_w, quality, dry)
    rec.update(action='trim_only', img_ratio=round(img_ratio, 4),
               target_ratio=round(target_ratio, 4) if target_ratio is not None else None)
    return rec


def collect(targets):
    files = []
    for t in targets:
        p = Path(t)
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.suffix.lower() in EXTS)
        elif p.suffix.lower() in EXTS:
            files.append(p)
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('targets', nargs='+', help='图片文件或目录')
    ap.add_argument('--out', required=True, help='输出目录（写回源目录时显式写同一路径）')
    ap.add_argument('--thresh', type=int, default=10)
    ap.add_argument('--pad', type=float, default=0.012)
    ap.add_argument('--max-w', type=int, default=None)
    ap.add_argument('--quality', type=int, default=93)
    ap.add_argument('--dry-run', action='store_true')
    split_arguments(ap)
    a = ap.parse_args()

    files = collect(a.targets)
    if not files:
        print('没有找到图片', file=sys.stderr)
        return 1

    recs = process(files, a)
    print(json.dumps({'count': len(recs), 'dry_run': a.dry_run, 'items': recs},
                     ensure_ascii=False, indent=1))
    bad = [r for r in recs if 'error' in r]
    return 1 if bad else 0


def split_arguments(parser):
    parser.add_argument('--split-panels', action='store_true')
    parser.add_argument('--restack-horizontal', action='store_true')
    parser.add_argument('--auto-layout', choices=('auto', 'single_wide', 'two_column'))
    parser.add_argument('--target-ratio', type=float, default=None)
    parser.add_argument('--min-gap-px', type=int, default=18)
    parser.add_argument('--separate-legend', action='store_true')


def process(files, args):
    modes = sum(bool(x) for x in (
        getattr(args, 'split_panels', False),
        getattr(args, 'restack_horizontal', False),
        getattr(args, 'auto_layout', None),
    ))
    if modes > 1:
        raise ValueError('Cannot combine --split-panels, --restack-horizontal, and --auto-layout')
    records = []
    for path in files:
        try:
            out = Path(args.out)
            if args.split_panels:
                records.append(split_vertical_panels(path, out, min_gap_px=args.min_gap_px,
                                                      keep_shared_legend=not args.separate_legend, dry=args.dry_run))
            elif getattr(args, 'restack_horizontal', False):
                records.append(restack_horizontal_panels(path, out, min_gap_px=args.min_gap_px, dry=args.dry_run))
            elif getattr(args, 'auto_layout', None):
                records.append(prepare_figure(
                    path, out, target_ratio=getattr(args, 'target_ratio', None),
                    layout_mode=args.auto_layout, thresh=args.thresh, pad_ratio=args.pad,
                    max_w=args.max_w, quality=args.quality, min_gap_px=args.min_gap_px,
                    separate_legend=args.separate_legend, dry=args.dry_run,
                ))
            else:
                records.append(trim(path, out, args.thresh, args.pad, args.max_w, args.quality, args.dry_run))
        except (ValueError, OSError) as exc:
            records.append({'src': str(path), 'error': str(exc)})
    return records


if __name__ == '__main__':
    sys.exit(main())
