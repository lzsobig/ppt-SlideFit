"""Verify optional object import, source isolation and content-led template shortlisting."""
import argparse
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from workbench import A, NS, P, analyze, entries, refs, save_package, sha, write_json, xml, dump_xml
from delivery import read_import
from import_objects import import_objects
from recommend import recommend
from test_workbench import make_template
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt


def run(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()): raise ValueError('Test output must be an empty directory')
    primary, ids = make_template(folder, 'primary', '163A55')
    donor, donor_ids = make_template(folder, 'donor', '824A64')
    # Real native group with editable rich text and an embedded picture.
    deck = Presentation(donor); slide = deck.slides[2]
    group = slide.shapes.add_group_shape()
    box = group.shapes.add_textbox(Inches(7), Inches(5.3), Inches(2.8), Inches(.5))
    p = box.text_frame.paragraphs[0]
    for text, bold in [('复用原生 ', False), ('组合对象', True)]:
        run = p.add_run(); run.text = text; run.font.name = 'Microsoft YaHei'; run.font.size = Pt(16); run.font.bold = bold
    group.shapes.add_picture(str(folder / 'donor-original.png'), Inches(10.3), Inches(5.3), width=Inches(1.2), height=Inches(.75))
    group_id = str(group.shape_id); deck.save(donor)
    original_hashes = {str(p): sha(p) for p in [primary, donor]}
    plan = {'source_sha256': sha(primary), 'imports': [
        {'from_pptx': str(donor), 'source_sha256': sha(donor), 'source_slide': 1, 'shape_id': '5', 'destination_slide': 2, 'text': '另一份模板的原标签', 'purpose': '保留目标页 从兼容模板借装饰'},
        {'from_pptx': str(donor), 'source_sha256': sha(donor), 'source_slide': 3, 'shape_id': group_id, 'destination_slide': 2, 'purpose': '组合文字与图片保持可编辑'},
    ]}
    plan_path = folder / 'object-plan.json'; write_json(plan_path, plan)
    unmapped = folder / 'unmapped-accent.pptx'
    try:
        import_objects(primary, plan_path, unmapped)
    except ValueError as exc:
        assert 'conflicts with target' in str(exc)
        assert not unmapped.exists()
    else:
        raise AssertionError('An unexplained donor accent passed')
    allowed = copy.deepcopy(plan)
    allowed['imports'][0]['style_review'] = 'Intentional second accent identifies a separate evidence source.'
    write_json(folder / 'approved-accent.json', allowed)
    approved = import_objects(primary, folder / 'approved-accent.json', folder / 'approved-accent.pptx')
    assert approved['imports'][0]['style_compatibility']['status'] == 'accent_approved'
    plan['imports'][0]['fill_colors'] = {'824A64': '163A55'}
    write_json(plan_path, plan)
    output = folder / 'imported.pptx'; report = import_objects(primary, plan_path, output)
    result = Presentation(output)
    assert len(result.slides) == len(Presentation(primary).slides)
    assert result.slides[1].shapes[-2].text == '另一份模板的原标签'
    assert result.slides[1].shapes[-2].fill.fore_color.rgb == RGBColor.from_string('163A55')
    style = report['imports'][0]['style_compatibility']
    assert style['donor_explicit_style']['fill_rgb'] == ['824A64']
    assert style['imported_explicit_style']['fill_rgb'] == ['163A55']
    hashes = {'source_sha256': sha(output), 'template_sha256': sha(primary), 'plan_sha256': sha(plan_path)}
    readback, bound, _ = read_import(output, plan, plan_path, hashes, [])
    assert bound and readback['passed'], readback
    imported_group = result.slides[1].shapes[-1]
    assert imported_group.shapes[0].text == '复用原生 组合对象'
    assert imported_group.shapes[0].text_frame.paragraphs[0].runs[1].font.bold
    assert imported_group.shapes[1].image.blob == Presentation(donor).slides[2].shapes[-1].shapes[1].image.blob
    original, changed = entries(primary), entries(output)
    changed_parts = {refs(primary)[1].part_name, refs(primary)[1].rels_name, '[Content_Types].xml'}
    for name, payload in original.items():
        if name not in changed_parts: assert changed[name] == payload, f'Unrelated target part modified: {name}'
    assert all(sha(p) == h for p, h in original_hashes.items()), 'Input modified'
    negative = ['unexplained_accent']
    for label in ['stale_target', 'stale_donor', 'animated_donor', 'existing_output']:
        bad = copy.deepcopy(plan)
        if label == 'stale_target': bad['source_sha256'] = '0' * 64
        if label == 'stale_donor': bad['imports'][0]['source_sha256'] = '0' * 64
        if label == 'animated_donor': bad['imports'][0]['shape_id'] = donor_ids['title']
        dest = output if label == 'existing_output' else folder / (label + '.pptx')
        write_json(folder / 'bad-plan.json', bad)
        try: import_objects(primary, folder / 'bad-plan.json', dest)
        except ValueError: negative.append(label)
        else: raise AssertionError(f'Unsafe import accepted: {label}')
        if label != 'existing_output': assert not dest.exists()
    # Different source theme must fail before import rather than drift silently.
    other = entries(donor); theme = xml(other['ppt/theme/theme1.xml'])
    theme.find(f'.//{{{A}}}accent1/{{{A}}}srgbClr').set('val', 'AA5500')
    other['ppt/theme/theme1.xml'] = dump_xml(theme)
    different = folder / 'different-theme.pptx'; save_package(different, other)
    bad = copy.deepcopy(plan); bad['imports'][0].update(from_pptx=str(different), source_sha256=sha(different))
    write_json(folder / 'bad-plan.json', bad)
    try: import_objects(primary, folder / 'bad-plan.json', folder / 'theme-drift.pptx')
    except ValueError: negative.append('different_theme')
    else: raise AssertionError('Incompatible theme accepted')
    # Presentation-level font declarations cannot be dropped by object-only import.
    other = entries(donor); pres = xml(other['ppt/presentation.xml'])
    from lxml import etree as X
    X.SubElement(pres, f'{{{P}}}embeddedFontLst')
    other['ppt/presentation.xml'] = dump_xml(pres)
    embedded = folder / 'embedded-font-donor.pptx'; save_package(embedded, other)
    bad = copy.deepcopy(plan); bad['imports'][0].update(from_pptx=str(embedded), source_sha256=sha(embedded))
    write_json(folder / 'bad-plan.json', bad)
    try: import_objects(primary, folder / 'bad-plan.json', folder / 'missing-font.pptx')
    except ValueError: negative.append('embedded_font_donor')
    else: raise AssertionError('Embedded donor fonts would be lost')
    # Shortlist is structural evidence with priority and mandatory content provenance.
    lib = analyze(primary); write_json(folder / 'library.json', lib)
    donor_lib = analyze(donor)
    index = {'templates': [{'path': str(donor), 'sha256': sha(donor), 'slides': donor_lib['slides']}], 'errors': []}
    write_json(folder / 'template-index.json', index)
    brief = {'messages': [
        {'id': 'cover', 'kind': 'cover', 'title': '我们的项目', 'source': '合成测试材料 第1段'},
        {'id': 'data', 'kind': 'chart', 'title': '实验结果', 'source': '合成测试材料 图表数据'},
        {'id': 'six-points', 'kind': 'steps', 'title': '六个步骤', 'points': ['一步', '二步', '三步', '四步', '五步', '六步'], 'source': '合成测试材料 流程段落'},
    ]}
    write_json(folder / 'content-brief.json', brief)
    matched = recommend(folder / 'library.json', folder / 'content-brief.json', folder / 'template-index.json')
    assert not matched['matches'][0]['library_candidates'], 'Primary fit should suppress fallback search'
    assert matched['matches'][1]['primary_candidates'][0]['source_slide'] == 2, 'Chart content should shortlist actual chart page'
    assert matched['matches'][2]['library_candidates'], 'No primary fit should expose library alternatives'
    assert all(not m['automatic_selection'] for m in matched['matches'])
    profiled_brief = copy.deepcopy(brief)
    profiled_brief['profile'] = 'research'
    profiled_brief['messages'][0].update({
        'role': 'cover', 'so_what': 'Open with the project scope', 'layout_family': 'hero',
        'layout_variant': 'hero-v1', 'expected_objects': ['title'],
        'design_commitments': [{'id': 'hero-title', 'statement': 'The title stays dominant', 'object_ids': ['title'], 'acceptance_check': 'Title is the first visual anchor.'}],
    })
    profiled_brief['messages'][1].update({
        'role': 'result', 'so_what': 'The experiment changed the measured outcome', 'evidence_ids': ['fig1'],
        'layout_family': 'result', 'layout_variant': 'result-chart-v1', 'expected_objects': ['title', 'chart'],
        'design_commitments': [{'id': 'result-chart', 'statement': 'The chart remains native', 'object_ids': ['chart'], 'acceptance_check': 'Chart data remains editable.'}],
    })
    profiled_brief['messages'][2].update({
        'role': 'method', 'so_what': 'The six steps define the intervention', 'layout_family': 'process',
        'layout_variant': 'process-six-v1', 'expected_objects': ['title', 'steps'],
        'design_commitments': [{'id': 'process-order', 'statement': 'The six steps keep their order', 'object_ids': ['steps'], 'acceptance_check': 'Reading order matches the method.'}],
    })
    write_json(folder / 'profiled-content-brief.json', profiled_brief)
    profiled = recommend(folder / 'library.json', folder / 'profiled-content-brief.json', folder / 'template-index.json')
    assert profiled['profile'] == 'research'
    assert profiled['matches'][1]['role'] == 'result'
    assert profiled['matches'][1]['so_what'] == 'The experiment changed the measured outcome'
    assert profiled['matches'][1]['evidence_ids'] == ['fig1']
    assert profiled['matches'][1]['layout_family'] == 'result'
    assert profiled['matches'][1]['layout_variant'] == 'result-chart-v1'
    assert profiled['matches'][1]['expected_objects'] == ['title', 'chart']
    write_json(folder / 'layout-shortlist.json', matched)
    bad_brief = copy.deepcopy(brief); bad_brief['messages'][0].pop('source'); write_json(folder / 'bad-brief.json', bad_brief)
    try: recommend(folder / 'library.json', folder / 'bad-brief.json')
    except ValueError: negative.append('missing_material_provenance')
    else: raise AssertionError('Missing fact provenance accepted')
    bad_profile = copy.deepcopy(brief); bad_profile['profile'] = []; write_json(folder / 'bad-profile.json', bad_profile)
    try: recommend(folder / 'library.json', folder / 'bad-profile.json')
    except ValueError: negative.append('invalid_profile_type')
    else: raise AssertionError('Non-string profile accepted')
    summary = {'passed': True, 'backend': report['backend'], 'negative_cases': negative, 'output': str(output),
               'checks': ['explicit fill mapping verified by readback', 'documented accent retained',
                          'editable group rich text', 'group image byte identity',
                          'all unrelated target parts byte-identical', 'original input hashes unchanged',
                          'animated donor refusal', 'theme incompatibility refusal', 'primary-first content layout shortlist',
                          'profile and evidence metadata pass through the shortlist',
                          'malformed profile types fail deterministically']}
    write_json(folder / 'test-results.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--output', required=True)
    run(Path(parser.parse_args().output).resolve())
