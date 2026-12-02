"""Behavioral regression and non-private smoke artifacts for the template adapter."""
from __future__ import annotations
import argparse
import copy
import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import workbench as w
from workbench import A, NS, P, R, REL, analyze, apply, dump_xml, entries, objects, refs, rels_name, resolve, save_package, sha, validate, write_json, xml
from assemble import assemble
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt
from PIL import Image
from pptx_animations import create_timing_xml, object_animation_fingerprint


def make_template(folder, name='template', color='163A55'):
    deck = Presentation(); deck.slide_width = Inches(13.333); deck.slide_height = Inches(7.5)
    img = folder / (name + '-original.png'); Image.new('RGB', (800, 500), '#769c6c').save(img)
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    title = slide.shapes.add_textbox(Inches(.7), Inches(.6), Inches(11.8), Inches(.8))
    p = title.text_frame.paragraphs[0]
    for text, bold, rgb in [('原模板 ', False, color), ('重点', True, 'B86237')]:
        run = p.add_run(); run.text = text; run.font.name = 'Microsoft YaHei'; run.font.size = Pt(32); run.font.bold = bold; run.font.color.rgb = RGBColor.from_string(rgb)
    body = slide.shapes.add_textbox(Inches(.7), Inches(2), Inches(5), Inches(2))
    p = body.text_frame.paragraphs[0]; p.text = '原项目说明'; p.font.size = Pt(23); p.font.name = 'Microsoft YaHei'
    p = body.text_frame.add_paragraph(); p.text = 'Original English detail'; p.font.size = Pt(18)
    picture = slide.shapes.add_picture(str(img), Inches(7), Inches(2), width=Inches(5.2), height=Inches(3.25))
    picture.crop_left = .03; picture.crop_right = .03
    decor = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(.7), Inches(6), Inches(3), Inches(.55))
    decor.text = '模板装饰标签'; decor.fill.solid(); decor.fill.fore_color.rgb = RGBColor.from_string(color)
    slide.notes_slide.notes_text_frame.text = 'SOURCE NOTES MUST SURVIVE'
    slide2 = deck.slides.add_slide(deck.slide_layouts[6])
    tbl = slide2.shapes.add_table(3, 2, Inches(.7), Inches(1), Inches(5), Inches(2)).table
    for row in range(3):
        for col in range(2): tbl.cell(row, col).text = f'指标{row}-{col}'
    cd = CategoryChartData(); cd.categories = ['A', 'B']; cd.add_series('Old', [1, 2])
    chart = slide2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(7), Inches(1), Inches(5), Inches(4), cd)
    slide3 = deck.slides.add_slide(deck.slide_layouts[6])
    spare = slide3.shapes.add_textbox(Inches(7), Inches(6), Inches(5), Inches(.6)); spare.text = '可借用文字框'
    deck_path = folder / (name + '.pptx'); deck.save(deck_path)
    data = entries(deck_path); part = refs(deck_path)[0].part_name; root = xml(data[part])
    import lxml.etree as X
    transition = X.SubElement(root, f'{{{P}}}transition', spd='slow'); X.SubElement(transition, f'{{{P}}}wipe', dir='r')
    fragment = create_timing_xml(shape_id=title.shape_id)
    timing = X.fromstring(f'<root xmlns:p="{P}">{fragment}</root>'.encode())[0]
    root.append(timing); data[part] = dump_xml(root); save_package(deck_path, data)
    return deck_path, {'title': str(title.shape_id), 'body': str(body.shape_id), 'picture': str(picture.shape_id), 'borrow': str(spare.shape_id), 'table': str(slide2.shapes[0].shape_id), 'chart': str(chart.shape_id)}


def run(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()): raise ValueError('Test output must be a new empty directory')
    template, ids = make_template(folder)
    retry_output = folder / 'atomic-retry.pptx'
    replace_attempts = []
    real_replace = w.os.replace
    def flaky_replace(source, destination):
        replace_attempts.append(destination)
        if len(replace_attempts) == 1:
            raise PermissionError(13, 'temporary lock', destination)
        return real_replace(source, destination)
    with patch.object(w.os, 'replace', side_effect=flaky_replace):
        w.save_package(retry_output, entries(template))
    assert len(replace_attempts) >= 2 and retry_output.is_file(), 'Atomic replace did not retry a transient Windows lock'
    replacement = folder / 'replacement.png'; Image.new('RGB', (500, 800), '#3c7fa7').save(replacement)
    library = analyze(template); write_json(folder / 'library.json', library)
    plan = {'source_sha256': sha(template), 'slides': [
        {'source_slide': 1, 'purpose': '第一页替换图文并保留强调', 'replacements': [
            {'shape_id': ids['title'], 'node_texts': ['我们的项目 ', '核心成果']},
            {'shape_id': ids['body'], 'text': '模板保真替换示例\nEditable English detail'}],
         'image_edits': [{'shape_id': ids['picture'], 'path': 'replacement.png', 'crop_center': [.5, .4]}],
         'borrow_objects': [{'source_slide': 3, 'shape_id': ids['borrow'], 'text': '复用原文字框'}]},
        {'source_slide': 1, 'purpose': '重复来源页 文字和图片独立', 'replacements': [{'shape_id': ids['title'], 'node_texts': ['同版式第二页 ', '原图保留']}]},
        {'source_slide': 2, 'purpose': '原生表格与图表更新', 'table_edits': [{'table_id': f"s02_tbl{ids['table']}", 'cells': [{'row': 0, 'col': 0, 'text': '新指标'}]}],
         'chart_edits': [{'chart_id': f"s02_ch{ids['chart']}", 'categories': ['甲', '乙'], 'series': [{'name': '新结果', 'values': [12, 18]}]}]}
    ]}
    planpath = folder / 'fill-plan.json'; write_json(planpath, plan)
    original_hash = sha(template)
    output = folder / 'filled.pptx'; apply(template, planpath, output)
    assert sha(template) == original_hash, 'Source changed'
    assert validate(output)['passed']
    pp = Presentation(output)
    assert len(pp.slides) == 3
    assert pp.slides[0].shapes[0].text == '我们的项目 核心成果'
    assert pp.slides[0].shapes[0].text_frame.paragraphs[0].runs[1].font.bold
    assert pp.slides[0].shapes[0].text_frame.paragraphs[0].runs[1].font.color.rgb == RGBColor.from_string('B86237')
    assert pp.slides[0].shapes[2].image.blob != pp.slides[1].shapes[2].image.blob, 'Shared media was polluted'
    assert pp.slides[1].shapes[2].image.blob == Presentation(template).slides[0].shapes[2].image.blob
    assert pp.slides[0].shapes[-1].text == '复用原文字框'
    assert pp.slides[2].shapes[0].table.cell(0, 0).text == '新指标'
    assert list(pp.slides[2].shapes[1].chart.series[0].values) == [12, 18]
    assert pp.slides[0].notes_slide.notes_text_frame.text == 'SOURCE NOTES MUST SURVIVE'
    src = entries(template); out = entries(output); sr = refs(template); outr = refs(output)
    notes_parts = []
    for ref in outr[:2]:
        rr = xml(out[rels_name(ref.part_name)])
        rel = next(r for r in rr if r.get('Type', '').endswith('/notesSlide'))
        note = resolve(ref.part_name, rel.get('Target')); notes_parts.append(note)
        nr = xml(out[rels_name(note)])
        back = next(r for r in nr if r.get('Type', '').endswith('/slide'))
        assert resolve(note, back.get('Target')) == ref.part_name, 'Notes backlink is stale'
    assert notes_parts[0] != notes_parts[1], 'Duplicate slides share mutable notes'
    assert object_animation_fingerprint(src[sr[0].part_name]) == object_animation_fingerprint(out[outr[0].part_name])
    assert xml(out[outr[0].part_name]).find(f'{{{P}}}transition')[0].tag == f'{{{P}}}wipe'
    for name, payload in src.items():
        if name.startswith(('ppt/theme/', 'ppt/slideMasters/', 'ppt/slideLayouts/')) and name in out:
            assert payload == out[name], f'Template dependency changed: {name}'
    # Failure cases must leave no misleading output.
    failures = 0
    for variant in ['rich_text_flatten', 'paragraph_count', 'stale_hash', 'wrong_shape', 'wrong_slide', 'overwrite', 'unsupported_chart']:
        bad = copy.deepcopy(plan)
        if variant == 'rich_text_flatten': bad['slides'][0]['replacements'][0] = {'shape_id': ids['title'], 'text': 'flattening prohibited'}
        if variant == 'paragraph_count': bad['slides'][0]['replacements'][1]['text'] = 'one paragraph'
        if variant == 'stale_hash': bad['source_sha256'] = '0' * 64
        if variant == 'wrong_shape': bad['slides'][0]['replacements'][0]['shape_id'] = '99999'
        if variant == 'wrong_slide': bad['slides'][0]['source_slide'] = 0
        if variant == 'unsupported_chart': bad['slides'][2]['chart_edits'][0]['chart_id'] = 's02_ch9999'
        write_json(folder / 'bad-plan.json', bad)
        target = output if variant == 'overwrite' else folder / (variant + '.pptx')
        try: apply(template, folder / 'bad-plan.json', target)
        except (ValueError, RuntimeError): failures += 1
        else: raise AssertionError(f'Unsafe operation accepted: {variant}')
        if variant != 'overwrite': assert not target.exists()
    second, _ = make_template(folder, 'second-theme', '824A64')
    merged = folder / 'assembled.pptx'; assemble([output, second], merged)
    assert validate(merged)['passed'] and len(Presentation(merged).slides) == 6
    merged_data = entries(merged)
    assert any(n.startswith('ppt/theme/wb1_') for n in merged_data), 'Source theme missing'
    # Duplicate unchanged charts must also have independent chart/workbook parts.
    chart_plan = {'source_sha256': sha(template), 'slides': [{'source_slide': 2}, {'source_slide': 2}]}
    write_json(folder / 'chart-plan.json', chart_plan)
    chart_output = folder / 'chart-duplicates.pptx'; apply(template, folder / 'chart-plan.json', chart_output)
    chart_data = entries(chart_output); chart_parts = []; workbook_parts = []
    for ref in refs(chart_output):
        rr = xml(chart_data[rels_name(ref.part_name)])
        rel = next(r for r in rr if r.get('Type', '').endswith('/chart'))
        chart_part = resolve(ref.part_name, rel.get('Target')); chart_parts.append(chart_part)
        rr = xml(chart_data[rels_name(chart_part)])
        rel = next(r for r in rr if r.get('Type', '').endswith('/package'))
        workbook_parts.append(resolve(chart_part, rel.get('Target')))
    assert len(set(chart_parts)) == 2 and len(set(workbook_parts)) == 2, 'Editable chart dependencies are shared'
    # Presentation-level references must be remapped even for unchanged order.
    import lxml.etree as X
    custom_data = entries(template); pres = xml(custom_data['ppt/presentation.xml'])
    showlist = X.SubElement(pres, f'{{{P}}}custShowLst')
    show = X.SubElement(showlist, f'{{{P}}}custShow', name='Test show', id='0')
    show_slides = X.SubElement(show, f'{{{P}}}sldLst')
    original_rid = list(pres.find(f'{{{P}}}sldIdLst'))[1].get(f'{{{R}}}id')
    X.SubElement(show_slides, f'{{{P}}}sld', attrib={f'{{{R}}}id': original_rid})
    custom_data['ppt/presentation.xml'] = dump_xml(pres)
    custom = folder / 'custom-show.pptx'; save_package(custom, custom_data)
    custom_plan = {'source_sha256': sha(custom), 'slides': [{'source_slide': i} for i in [1, 2, 3]]}
    write_json(folder / 'custom-plan.json', custom_plan)
    custom_out = folder / 'custom-filled.pptx'; apply(custom, folder / 'custom-plan.json', custom_out)
    custom_pres = xml(entries(custom_out)['ppt/presentation.xml'])
    show_rid = custom_pres.find(f'.//{{{P}}}custShowLst//{{{P}}}sld').get(f'{{{R}}}id')
    assert show_rid == refs(custom_out)[1].rel_id, 'Custom show points to old relationship'
    result = {'passed': True, 'negative_cases': failures, 'template': str(template), 'filled': str(output), 'assembled': str(merged), 'checks': ['atomic replace retries transient Windows locks', 'native text styles', 'shared-image isolation', 'independent notes and correct backrefs', 'table/chart data', 'independent unchanged charts/workbooks', 'custom-show reference remapping', 'borrowed text box', 'duplicated slide', 'animation fingerprint', 'original transition', 'master/theme/layout payloads', 'source unchanged', 'cross-template dependencies']}
    write_json(folder / 'test-results.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--output', required=True)
    run(Path(p.parse_args().output).resolve())
