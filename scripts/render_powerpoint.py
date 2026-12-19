#!/usr/bin/env python3
"""Render a COPY through a dedicated PowerPoint COM instance, never save source."""
import argparse
import json
import sys
import hashlib
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


def font_runs(text):
    """Summarize measured font sizes without storing presentation content."""
    size = float(text.Font.Size)
    if size > 0:
        return [{'points': size, 'characters': len(text.Text.strip())}]
    runs = text.Runs()
    counts = {}
    for index in range(1, int(runs.Count) + 1):
        run = text.Runs(index, 1)
        size = float(run.Font.Size)
        if size > 0:
            counts[size] = counts.get(size, 0) + len(run.Text.strip())
    return [{'points': points, 'characters': count} for points, count in sorted(counts.items())]


def inspect_text_bounds(shape, location, issues, record):
    if shape.HasTextFrame and shape.TextFrame.HasText:
        frame = shape.TextFrame2
        text = frame.TextRange
        available_width = float(shape.Width) - float(frame.MarginLeft) - float(frame.MarginRight)
        available = float(shape.Height) - float(frame.MarginTop) - float(frame.MarginBottom)
        if record is not None:
            record.update(text_bounds_status='available',text_bounds_points=dict(x=float(text.BoundLeft),y=float(text.BoundTop),cx=float(text.BoundWidth),cy=float(text.BoundHeight)),
                          available_text_size_points=dict(cx=available_width,cy=available))
            try:
                record['font_runs'] = font_runs(text)
                record['font_measurement'] = 'measured' if record['font_runs'] else 'no_resolved_runs'
            except Exception:
                record['font_measurement'] = 'unavailable'
        if float(text.BoundHeight) > available + 2:
            issues.append({**location, 'kind': 'possible_text_overflow', 'text_height': float(text.BoundHeight), 'available_height': available})
        if float(text.BoundWidth) > available_width + 2:
            issues.append({**location,'kind':'possible_text_overflow','text_width':float(text.BoundWidth)})


def inspect_shape(shape, slide, issues, metrics=None, parent_path=None):
    record=None
    try:
        path=(parent_path or [])+[str(shape.Id)]
        if metrics is not None:
            record={'slide':slide,'shape_id':str(shape.Id),'path':path,'type':int(shape.Type),
                    'box_points':dict(x=float(shape.Left),y=float(shape.Top),cx=float(shape.Width),cy=float(shape.Height)),
                    'text_bounds_status':'no_text','coordinate_space':'renderer_points' if parent_path else 'slide_points'}
            metrics.append(record)
        if shape.Type == 6:  # group
            for i in range(1, shape.GroupItems.Count + 1):
                inspect_shape(shape.GroupItems.Item(i), slide, issues, metrics, path)
        location = {'slide': slide, 'shape_id': shape.Id}
        if shape.HasTable:
            cells = []
            if record is not None:
                record['table_cells'] = cells
            table = shape.Table
            for row in range(1, table.Rows.Count + 1):
                for col in range(1, table.Columns.Count + 1):
                    cell_location = dict(location, row=row, col=col)
                    cell = dict(row=row, col=col, text_bounds_status='no_text')
                    cells.append(cell)
                    try:
                        # A PowerPoint cell exposes text and size, but has no slide shape ID.
                        inspect_text_bounds(table.Cell(row, col).Shape, cell_location, issues, cell)
                    except Exception as exc:
                        cell.update(text_bounds_status='unavailable', detail=str(exc))
                        issues.append(dict(cell_location, kind='inspection_unavailable', detail=str(exc)))
        else:
            inspect_text_bounds(shape, location, issues, record)
    except Exception as exc:
        if record is not None:
            record['text_bounds_status']='unavailable'; record['detail']=str(exc)
        issues.append({'slide': slide, 'shape_id':record['shape_id'] if record else None,'kind': 'inspection_unavailable', 'detail': str(exc)})


def parse_slide_selection(spec, max_slides):
    selected = set()
    for token in spec.split(','):
        match = re.fullmatch(r'([0-9]+)(?:\s*-\s*([0-9]+))?', token.strip())
        if not match:
            raise ValueError(f'Invalid slide selection: {token!r}')
        start = int(match[1])
        end = int(match[2] or match[1])
        if not 1 <= start <= end <= max_slides:
            raise ValueError(f'Slide selection outside 1–{max_slides}: {token}')
        selected.update(range(start, end + 1))
    return sorted(selected)


def planned_slide_selection(plan, count, source_count=None):
    pages = plan['slides']
    if (len(pages) != count or source_count not in (None, count)
            or [int(page['source_slide']) for page in pages] != list(range(1, count + 1))):
        return None, 'slide_sequence_changed'
    if plan.get('font_replacements'):
        return None, 'deck_wide_edit'
    edit_keys = ('replacements', 'image_edits', 'borrow_objects', 'table_edits', 'chart_edits', 'slide_links')
    selected = [i for i, page in enumerate(pages, 1)
                if 'notes' in page or any(page.get(key) for key in edit_keys)]
    return (selected, None) if selected else (None, 'no_edits_identified')


def compare_slide(previous, current, destination):
    from PIL import Image, ImageDraw
    with Image.open(previous) as before, Image.open(current) as after:
        resized_width = max(1, round(after.height * before.width / before.height))
        left = before.convert('RGB').resize((resized_width, after.height), Image.Resampling.LANCZOS)
        result = Image.new('RGB', (left.width + after.width, after.height + 32), 'white')
        result.paste(left, (0, 32))
        result.paste(after.convert('RGB'), (left.width, 32))
        draw = ImageDraw.Draw(result)
        draw.text((12, 10), 'Before', fill='black')
        draw.text((left.width + 12, 10), 'After', fill='black')
        result.save(destination)


def _powerpoint():
    """Avoid WPS hijacking the PowerPoint ProgID without editing the registry."""
    import os
    import subprocess
    import tempfile
    import time
    import pythoncom
    import win32com.client
    import winreg
    server = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT,
                                r'CLSID\{91493441-5A91-11CF-8700-00AA0060263B}\LocalServer32')
    if 'wpp.exe' not in server.lower():
        return win32com.client.DispatchEx('PowerPoint.Application')
    exe = Path(os.environ['ProgramFiles']) / 'Microsoft Office/Root/Office16/POWERPNT.EXE'
    if not exe.is_file():
        raise RuntimeError('WPS owns the COM registration and Microsoft PowerPoint was not found')
    # Start with a private, known empty presentation. Only open the user file after
    # the caller has set AutomationSecurity. A COM file moniker identifies this copy.
    from pptx import Presentation
    with tempfile.TemporaryDirectory(prefix='slidefit-com-') as tmp:
        probe = Path(tmp) / 'probe.pptx'
        empty = Presentation()
        empty.slides.add_slide(empty.slide_layouts[6])
        empty.save(probe)
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        subprocess.Popen([str(exe), str(probe)], startupinfo=info)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            rot = pythoncom.GetRunningObjectTable()
            for name in rot:
                try:
                    path = name.GetDisplayName(pythoncom.CreateBindCtx(0), None)
                except pythoncom.com_error:
                    continue
                if path.casefold() != str(probe).casefold():
                    continue
                doc = win32com.client.dynamic.Dispatch(rot.GetObject(name).QueryInterface(pythoncom.IID_IDispatch))
                app = doc.Application
                doc.Close()
                del doc
                for _ in range(40):
                    try:
                        probe.unlink(missing_ok=True)
                        break
                    except PermissionError:
                        time.sleep(.1)
                return app
            time.sleep(.25)
        raise RuntimeError('Timed out opening the private PowerPoint instance')


def render(pptx, output, *, slides=None, from_plan=None, skip_pdf=False, compare_dir=None, pixel_width=1600,
           keep_powerpoint_open=False):
    if sys.platform != 'win32':
        raise RuntimeError('PowerPoint rendering requires Windows and Microsoft PowerPoint')
    import pythoncom
    import win32com.client
    import shutil
    import tempfile
    from PIL import Image, ImageDraw
    if slides is not None and from_plan is not None:
        raise ValueError('Choose either slides or from_plan')
    pptx, output = Path(pptx).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError('Preview directory must be empty to avoid stale review evidence')
    pythoncom.CoInitialize()
    app = deck = prior_security = None
    issues = []
    metrics = []
    pdf_error = None
    try:
        app = _powerpoint()
        prior_security = app.AutomationSecurity
        # Force-disable document macros before opening; read-only input in temporary directory.
        app.AutomationSecurity = 3
        with tempfile.TemporaryDirectory(prefix='ppt-render-') as tmp:
            copied = Path(tmp) / 'input.pptx'
            shutil.copy2(pptx, copied)
            snapshot_hash = hashlib.sha256(copied.read_bytes()).hexdigest()
            with zipfile.ZipFile(copied) as package:
                source_size = ET.fromstring(package.read('ppt/presentation.xml')).find('{http://schemas.openxmlformats.org/presentationml/2006/main}sldSz')
                snapshot_canvas = {'width': int(source_size.get('cx')), 'height': int(source_size.get('cy'))}
            deck = app.Presentations.Open(str(copied), ReadOnly=True, Untitled=False, WithWindow=False)
            width, height = float(deck.PageSetup.SlideWidth), float(deck.PageSetup.SlideHeight)
            count = deck.Slides.Count
            all_slides = list(range(1, count + 1))
            fallback = None
            if slides is not None:
                selection = parse_slide_selection(slides, count)
            elif from_plan is not None:
                from workbench import read_json, sha
                plan = read_json(from_plan)
                receipt_path = pptx.with_suffix('.audit.json')
                receipt = read_json(receipt_path) if receipt_path.is_file() else {}
                if receipt.get('output_sha256') == snapshot_hash and receipt.get('plan_sha256'):
                    if receipt.get('plan_sha256') and receipt['plan_sha256'] != sha(from_plan):
                        raise ValueError('Fill plan does not match the rendered deck audit')
                    selection, fallback = planned_slide_selection(plan, count, receipt.get('source_slide_count'))
                else:
                    selection, fallback = None, 'apply_receipt_unavailable'
            else:
                selection = None
            selected = selection or all_slides
            scope = 'full' if selected == all_slides else 'partial'
            for i in selected:
                slide = deck.Slides.Item(i)
                slide.Export(str(output / f'slide-{i:03d}.png'), 'PNG', pixel_width, round(pixel_width * height / width))
                for j in range(1, slide.Shapes.Count + 1):
                    shape = slide.Shapes.Item(j)
                    inspect_shape(shape, i, issues, metrics)
                    if shape.Left < -2 or shape.Top < -2 or shape.Left + shape.Width > width + 2 or shape.Top + shape.Height > height + 2:
                        issues.append({'slide': i, 'shape_id': shape.Id, 'kind': 'outside_slide_may_be_intentional'})
            # Verify whether COM coordinates agree with native page coordinates before using them.
            from layout import scene
            native=scene(copied.read_bytes())
            for metric in metrics:
                objects={o['shape_id']:o for o in native['slides'][metric['slide']-1]['objects']}
                obj=objects.get(metric['shape_id'])
                if obj and obj['box_emu'] and not obj['limits'] and all(abs(metric['box_points'][k]*12700-obj['box_emu'][k])<=25400 for k in ('x','y','cx','cy')):
                    metric['coordinate_space']='slide_points'
                else:
                    metric['coordinate_space']='unverified_renderer_points'
            # PDF export is optional: retain the per-slide PowerPoint PNG review
            # evidence even when Office cannot write a PDF beside a large deck.
            if scope == 'full' and not skip_pdf:
                try:
                    deck.SaveAs(str(output / 'preview.pdf'), 32)
                except Exception as exc:
                    pdf_error = str(exc)
            deck.Close()
            deck = None
        thumbs = []
        comparisons = {}
        for number in selected:
            name = f'slide-{number:03d}.png'
            path = output / name
            with Image.open(path) as im:
                thumb = im.convert('RGB')
                thumb.thumbnail((480, 300))
                thumbs.append(thumb)
            if compare_dir is not None and (Path(compare_dir) / name).is_file():
                filename = f'diff-{name}'
                compare_slide(Path(compare_dir) / name, path, output / filename)
                comparisons[str(number)] = filename
        columns = min(3, len(selected))
        rows = (len(selected) + columns - 1) // columns
        sheet = Image.new('RGB', (columns * 500, rows * 330), 'white')
        draw = ImageDraw.Draw(sheet)
        for i, (number, thumb) in enumerate(zip(selected, thumbs)):
            x, y = (i % columns) * 500 + 10, (i // columns) * 330 + 25
            sheet.paste(thumb, (x, y))
            draw.text((x, y - 20), str(number), fill='black')
        sheet.save(output / 'contact-sheet.png')
        pdf = output / 'preview.pdf'
        report = {'source': str(pptx), 'source_sha256': snapshot_hash,
                  'source_changed_during_render': hashlib.sha256(pptx.read_bytes()).hexdigest() != snapshot_hash,
                  'canvas_emu': snapshot_canvas,
                  'render_scope': scope, 'rendered_slides': selected,
                  'selection_fallback': fallback, 'compare_images': comparisons,
                  'slide_images': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.glob('slide-*.png'))},
                  'slides': count, 'renderer': 'Microsoft PowerPoint', 'issues': issues, 'object_metrics':metrics,
                  'pdf_export': {'created': pdf.is_file(), 'warning': pdf_error,
                                 'sha256': hashlib.sha256(pdf.read_bytes()).hexdigest() if pdf.is_file() else None},
                  'visual_review': 'pending_human_or_model_inspection', 'note': 'Bounds are heuristics; inspect actual slides and original baseline. Animation playback is not tested by static rendering.'}
        (output / 'render-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        return report
    finally:
        try:
            if deck is not None:
                deck.Close()
        finally:
            try:
                if app is not None:
                    if prior_security is not None:
                        app.AutomationSecurity = prior_security
                    # PowerPoint may share a COM server even with DispatchEx.
                    # Never quit if the user has another presentation open.
                    if not keep_powerpoint_open and app.Presentations.Count == 0:
                        app.Quit()
            finally:
                pythoncom.CoUninitialize()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pptx'); p.add_argument('-o', '--output', required=True)
    selection = p.add_mutually_exclusive_group()
    selection.add_argument('--slides')
    selection.add_argument('--from-plan')
    p.add_argument('--skip-pdf', action='store_true')
    p.add_argument('--compare-dir')
    p.add_argument('--keep-powerpoint-open', action='store_true')
    args = p.parse_args()
    print(json.dumps(render(args.pptx, args.output, slides=args.slides, from_plan=args.from_plan,
                            skip_pdf=args.skip_pdf, compare_dir=args.compare_dir,
                            keep_powerpoint_open=args.keep_powerpoint_open), ensure_ascii=False, indent=2))
