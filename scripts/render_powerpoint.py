#!/usr/bin/env python3
"""Render a COPY through a dedicated PowerPoint COM instance, never save source."""
import argparse
import json
import sys
import hashlib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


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
        if shape.HasTextFrame and shape.TextFrame.HasText:
            frame = shape.TextFrame2
            text = frame.TextRange
            available = float(shape.Height) - float(frame.MarginTop) - float(frame.MarginBottom)
            if record is not None:
                record.update(text_bounds_status='available',text_bounds_points=dict(x=float(text.BoundLeft),y=float(text.BoundTop),cx=float(text.BoundWidth),cy=float(text.BoundHeight)),
                              available_text_size_points=dict(cx=float(shape.Width)-float(frame.MarginLeft)-float(frame.MarginRight),cy=available))
            if float(text.BoundHeight) > available + 2:
                issues.append({'slide': slide, 'shape_id': shape.Id, 'kind': 'possible_text_overflow', 'text_height': float(text.BoundHeight), 'available_height': available})
            if float(text.BoundWidth) > float(shape.Width)-float(frame.MarginLeft)-float(frame.MarginRight)+2:
                issues.append({'slide':slide,'shape_id':shape.Id,'kind':'possible_text_overflow','text_width':float(text.BoundWidth)})
        if shape.HasTable:
            for row in range(1, shape.Table.Rows.Count + 1):
                for col in range(1, shape.Table.Columns.Count + 1):
                    # Table cell IDs are not slide shape IDs; keep their existing warnings separate.
                    inspect_shape(shape.Table.Cell(row, col).Shape, slide, issues)
    except Exception as exc:
        if record is not None:
            record['text_bounds_status']='unavailable'; record['detail']=str(exc)
        issues.append({'slide': slide, 'shape_id':record['shape_id'] if record else None,'kind': 'inspection_unavailable', 'detail': str(exc)})


def render(pptx, output):
    if sys.platform != 'win32':
        raise RuntimeError('PowerPoint rendering requires Windows and Microsoft PowerPoint')
    import pythoncom
    import win32com.client
    import shutil
    import tempfile
    from PIL import Image, ImageDraw
    pptx, output = Path(pptx).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError('Preview directory must be empty to avoid stale review evidence')
    pythoncom.CoInitialize()
    app = deck = None
    issues = []
    metrics = []
    pdf_error = None
    try:
        app = win32com.client.DispatchEx('PowerPoint.Application')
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
            for i in range(1, deck.Slides.Count + 1):
                slide = deck.Slides.Item(i)
                slide.Export(str(output / f'slide-{i:03d}.png'), 'PNG', 1600, round(1600 * height / width))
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
            try:
                deck.SaveAs(str(output / 'preview.pdf'), 32)
            except Exception as exc:
                pdf_error = str(exc)
            count = deck.Slides.Count
            deck.Close()
            deck = None
        thumbs = []
        for path in sorted(output.glob('slide-*.png')):
            with Image.open(path) as im:
                thumb = im.convert('RGB'); thumb.thumbnail((480, 300)); thumbs.append(thumb)
        columns = min(3, count)
        rows = (count + columns - 1) // columns
        sheet = Image.new('RGB', (columns * 500, rows * 330), 'white')
        draw = ImageDraw.Draw(sheet)
        for i, thumb in enumerate(thumbs):
            x, y = (i % columns) * 500 + 10, (i // columns) * 330 + 25
            sheet.paste(thumb, (x, y)); draw.text((x, y - 20), str(i + 1), fill='black')
        sheet.save(output / 'contact-sheet.png')
        report = {'source': str(pptx), 'source_sha256': snapshot_hash,
                  'source_changed_during_render': hashlib.sha256(pptx.read_bytes()).hexdigest() != snapshot_hash,
                  'canvas_emu': snapshot_canvas,
                  'slide_images': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.glob('slide-*.png'))},
                  'slides': count, 'renderer': 'Microsoft PowerPoint', 'issues': issues, 'object_metrics':metrics,
                  'pdf_export': {'created': (output / 'preview.pdf').is_file(), 'warning': pdf_error},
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
                    # PowerPoint may share a COM server even with DispatchEx.
                    # Never quit if the user has another presentation open.
                    if app.Presentations.Count == 0:
                        app.Quit()
            finally:
                pythoncom.CoUninitialize()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pptx'); p.add_argument('-o', '--output', required=True)
    args = p.parse_args()
    print(json.dumps(render(args.pptx, args.output), ensure_ascii=False, indent=2))
