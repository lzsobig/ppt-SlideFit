#!/usr/bin/env python3
"""Auxiliary WPS render of a temporary read-only copy; preserve open user decks."""
import argparse
import json
import shutil
import tempfile
from pathlib import Path


def render(source, output):
    import pythoncom
    import win32com.client
    from PIL import Image, ImageDraw
    source, output = Path(source).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError('Use an empty preview directory')
    pythoncom.CoInitialize()
    app = deck = None
    old_security = None
    initial_count = None
    try:
        app = win32com.client.DispatchEx('KWPP.Application')
        initial_count = app.Presentations.Count
        old_security = app.AutomationSecurity
        app.AutomationSecurity = 3
        with tempfile.TemporaryDirectory(prefix='wps-render-') as temp:
            target = Path(temp) / 'input.pptx'
            shutil.copy2(source, target)
            deck = app.Presentations.Open(str(target), True, False, False)
            count = deck.Slides.Count
            width, height = deck.PageSetup.SlideWidth, deck.PageSetup.SlideHeight
            for index in range(1, count + 1):
                deck.Slides.Item(index).Export(str(output / f'slide-{index:03d}.png'), 'PNG', 1600, round(1600 * height / width))
            deck.Close(); deck = None
        columns = min(count, 2)
        sheet = Image.new('RGB', (800 * columns, 475 * ((count + columns - 1) // columns)), 'white')
        draw = ImageDraw.Draw(sheet)
        for index in range(count):
            with Image.open(output / f'slide-{index + 1:03d}.png') as picture:
                picture = picture.convert('RGB'); picture.thumbnail((780, 440))
                x, y = 800 * (index % columns) + 10, 475 * (index // columns) + 25
                sheet.paste(picture, (x, y)); draw.text((x, y - 20), str(index + 1), fill='black')
        sheet.save(output / 'contact-sheet.png')
        result = {'source': str(source), 'renderer': 'WPS Presentation', 'slides': count,
                  'read_only_temp_copy': True, 'visual_review': 'pending', 'animation_playback': 'not_tested'}
        (output / 'render-report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        return result
    finally:
        try:
            try:
                if deck is not None:
                    deck.Close()
            finally:
                if app is not None:
                    try:
                        if old_security is not None:
                            app.AutomationSecurity = old_security
                    finally:
                        if initial_count == 0 and app.Presentations.Count == 0:
                            app.Quit()
        finally:
            app = deck = None
            pythoncom.CoUninitialize()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source'); parser.add_argument('-o', '--output', required=True)
    args = parser.parse_args()
    print(render(args.source, args.output))
