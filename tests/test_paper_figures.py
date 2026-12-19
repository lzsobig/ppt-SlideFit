import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workbench
import asset_finder as finder


class PaperFigures(unittest.TestCase):
    def test_queries(self):
        for term, other in [('流程图','流程'),('架构图','系统架构'),('闭环','反馈'),
                            ('多分支','并行'),('框架图','研究框架'),('时间轴','发展历程')]:
            self.assertEqual(finder._match_score([term],other,''),36)
            self.assertLess(finder._match_score([term],'封面',other),36)
        self.assertIsNone(finder._match_score(['流程图'],'native-process 鱼骨图',''))
        self.assertIsNone(finder._match_score(['雷达图'],'折线图','雷达图'))

    def test_family_and_backfill(self):
        names=['科研母版-20页全集','科研母版（建大校徽版）','技术路线图','论文插图','关系图','模块图']
        rows=[dict(template_name=n, source_slide=i) for n in names for i in range(8)]
        ranked=finder._diverse(rows)
        self.assertCountEqual(ranked,rows)
        self.assertEqual(sum('科研母版' in r['template_name'] for r in ranked[:9]),2)
        self.assertEqual(finder._diverse(rows[:8]),rows[:8])


    def test_shared_choices_are_scoped_to_paper(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tid = 'd' * 64
            rev = root/'templates'/tid
            (rev/'previews').mkdir(parents=True)
            for i in range(1,4):
                (rev/'previews'/f'slide-{i:03d}.png').touch()
            workbench.write_json(rev/'page-catalog.json', {'pages': [
                dict(slide=i, reviewed=True, semantics=dict(purpose='算法流程图'))
                for i in range(1,4)]})
            choices = {tid+'@1':'hide',tid+'@3':'keep'}
            def pages(mode):
                result=finder.find_assets(library=root, mode=mode, query='流程', kind='pages')
                return [x['source_slide'] for x in result['pages']]
            workbench.write_json(root/'figure-preferences.json',dict(choices=choices))
            self.assertEqual(pages('default'),[1,2,3])
            self.assertEqual(pages('paper-figure'),[3,2])
            workbench.write_json(root/'figure-preferences.json',dict(choices=choices,only=True))
            self.assertEqual(pages('paper-figure'),[3])

            workbench.write_json(root/'diagram-pages.json',{tid:[1,2]})
            self.assertEqual(pages('paper-figure'),[])
            workbench.write_json(root/'ppt-preferences.json',dict(choices={tid+'@1':'keep',tid+'@3':'hide'}))
            self.assertEqual(pages('default'),[1,2])
            all_rows=finder.find_assets(library=root, kind='pages', use_preferences=False)
            self.assertEqual(len(all_rows['pages']),3)

    def test_preview_requires_original_hash(self):
        import figure_picker
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temp:
            item = Path(temp) / 'source.pptx'
            item.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'Changed template'):
                figure_picker.source_preview(item, 'a' * 64, 1)

    def test_navigation_snapshot_excludes_covers(self):
        import figure_picker
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        row = dict(d='a'*64, n=2, role='正文', style='flow', name='流程图', use=['流程'])
        with TemporaryDirectory() as temp, patch.object(figure_picker, 'NAV', Path(temp)):
            data = json.dumps(dict(pages=[row, dict(row, role='封面', n=1)]))
            (Path(temp)/'本地选版.html').write_text(
                '<script id="data" type="application/json">'+data+'</script>', 'utf8')
            self.assertEqual([x['slide'] for x in figure_picker.snapshot_pages()[row['d']]], [2])
