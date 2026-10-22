"""Synthetic font preflight and mocked Windows installation; no system font changes."""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fonts


def make_font(path):
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(['.notdef', 'A', 'zhong'])
    builder.setupCharacterMap({ord('A'): 'A', ord('中'): 'zhong'})
    glyphs = {}
    for name in ['.notdef', 'A', 'zhong']:
        pen = TTGlyphPen(None); pen.moveTo((100, 0)); pen.lineTo((500, 0)); pen.lineTo((500, 700)); pen.lineTo((100, 700)); pen.closePath()
        glyphs[name] = pen.glyph()
    builder.setupGlyf(glyphs); builder.setupHorizontalMetrics({n: (600, 0) for n in glyphs})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({'familyName': 'SlideFit Synthetic', 'styleName': 'Regular', 'uniqueFontIdentifier': 'SlideFitTestOnly', 'fullName': 'SlideFit Synthetic Regular', 'psName': 'SlideFitSynthetic-Regular'})
    builder.setupOS2(); builder.setupPost(); builder.setupMaxp(); builder.save(path)


class FontsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.file = self.root / 'synthetic.ttf'; make_font(self.file)

    def tearDown(self):
        self.temp.cleanup()

    def make_deck(self, text, name):
        deck = Presentation(); page = deck.slides.add_slide(deck.slide_layouts[6])
        shape = page.shapes.add_textbox(0, 0, 2000000, 1000000)
        run = shape.text_frame.paragraphs[0].add_run(); run.text = text; run.font.name = 'SlideFit Synthetic'
        fonts.w.X.SubElement(run._r.get_or_add_rPr(), f'{{{fonts.w.A}}}ea', typeface='SlideFit Synthetic')
        path = self.root / name; deck.save(path); return path

    def test_resource_is_not_installed_and_coverage_is_checked(self):
        path = self.make_deck('AB中', 'source.pptx')
        with patch.object(fonts, 'installed_paths', return_value=[]):
            result = fonts.scan(path, [self.root], self.root / 'report.json')
        self.assertFalse(result['ready_for_render_review'])
        self.assertEqual(result['fonts'][0]['matches'][0]['missing_characters'], 'B')
        self.assertEqual(result['fonts'][0]['matches'][0]['status'], 'resource')

    def test_supported_coverage_and_complex_script(self):
        with patch.object(fonts, 'installed_paths', return_value=[self.file]):
            result = fonts.scan(self.make_deck('A中', 'valid.pptx'), [], self.root / 'valid.json')
            self.assertTrue(result['ready_for_render_review'])
            result = fonts.scan(self.make_deck('Aمرحبا', 'complex.pptx'), [], self.root / 'complex.json')
            self.assertFalse(result['ready_for_render_review'])
            self.assertTrue(any(r['channel'] == 'cs' for r in result['unresolved_inheritance']))

    def installer_mocks(self, load=1, set_error=False, delete_error=False, flush_error=False):
        values = {}; key = Mock(); key.__enter__ = Mock(return_value=key); key.__exit__ = Mock(return_value=False)
        def query(_, name):
            if name not in values:
                raise FileNotFoundError(name)
            return values[name], 1
        def set_value(_, name, _reserved, _kind, value):
            if set_error:
                raise OSError('set failed')
            values[name] = value
        def delete(_, name):
            if delete_error:
                raise OSError('delete failed')
            del values[name]
        registry = types.SimpleNamespace(HKEY_CURRENT_USER=1, REG_SZ=1, CreateKey=lambda *_: key,
                                         QueryValueEx=query, SetValueEx=set_value, DeleteValue=delete,
                                         FlushKey=Mock(side_effect=OSError('flush failed') if flush_error else None))
        gdi = types.SimpleNamespace(AddFontResourceExW=Mock(return_value=load), RemoveFontResourceExW=Mock(return_value=1))
        native = types.SimpleNamespace(gdi32=gdi, user32=types.SimpleNamespace(SendMessageTimeoutW=Mock(return_value=1)),
                                       kernel32=types.SimpleNamespace(CreateMutexW=Mock(return_value=123), WaitForSingleObject=Mock(return_value=0),
                                                                      ReleaseMutex=Mock(return_value=1), CloseHandle=Mock(return_value=1)))
        return registry, native, values

    def install_context(self, registry, native):
        from contextlib import ExitStack
        stack = ExitStack()
        stack.enter_context(patch.dict(sys.modules, {'winreg': registry}))
        stack.enter_context(patch.object(fonts.sys, 'platform', 'win32'))
        stack.enter_context(patch.dict(fonts.os.environ, {'LOCALAPPDATA': str(self.root / 'local')}))
        stack.enter_context(patch('ctypes.windll', native, create=True))
        return stack

    def test_success_and_idempotent_registration(self):
        registry, native, values = self.installer_mocks()
        with self.install_context(registry, native):
            result = fonts.install(self.file)
            self.assertTrue(Path(result['path']).is_file()); self.assertTrue(values)
            self.assertTrue(fonts.install(self.file)['already_registered'])
        native.gdi32.AddFontResourceExW.assert_called_once()
        self.assertEqual(native.kernel32.ReleaseMutex.call_count, 2)
        self.assertEqual(native.kernel32.CloseHandle.call_count, 2)

    def test_busy_installer_makes_no_font_change(self):
        registry, native, values = self.installer_mocks()
        native.kernel32.WaitForSingleObject.return_value = 0x102
        with self.install_context(registry, native), self.assertRaisesRegex(RuntimeError, 'active'):
            fonts.install(self.file)
        self.assertFalse(values)
        native.gdi32.AddFontResourceExW.assert_not_called()
        native.kernel32.ReleaseMutex.assert_not_called()
        native.kernel32.CloseHandle.assert_called_once()

    def test_registry_failure_unloads_and_removes_only_new_file(self):
        registry, native, values = self.installer_mocks(set_error=True)
        with self.install_context(registry, native), self.assertRaises(OSError):
            fonts.install(self.file)
        self.assertFalse(values)
        self.assertFalse(list((self.root / 'local').rglob('*.ttf')))
        native.gdi32.RemoveFontResourceExW.assert_called_once()

    def test_rollback_continues_after_registry_cleanup_failure(self):
        registry, native, _ = self.installer_mocks(delete_error=True, flush_error=True)
        with self.install_context(registry, native), self.assertRaisesRegex(RuntimeError, 'rollback errors'):
            fonts.install(self.file)
        native.gdi32.RemoveFontResourceExW.assert_called_once()
        self.assertFalse(list((self.root / 'local').rglob('*.ttf')))

    def test_concurrently_created_file_is_not_removed(self):
        registry, native, _ = self.installer_mocks()
        original = Path.open; raced = []
        def open_file(path, mode='r', *args, **kwargs):
            if mode == 'xb' and path.parent.name == 'Fonts':
                with original(path, 'wb') as handle:
                    handle.write(b'owned by another process')
                raced.append(path)
                raise FileExistsError(str(path))
            return original(path, mode, *args, **kwargs)
        with self.install_context(registry, native), patch.object(Path, 'open', open_file), self.assertRaises(FileExistsError):
            fonts.install(self.file)
        self.assertEqual(raced[0].read_bytes(), b'owned by another process')
        native.gdi32.RemoveFontResourceExW.assert_not_called()


if __name__ == '__main__':
    unittest.main()
