"""Validate and fill a borrowed native DrawingML table."""
from copy import deepcopy
from uuid import UUID

from component_style import RGB
from workbench import A, NS, P, X, fingerprint, finite_number, rels_name, replace_text, resolve, xml

TABLE_URI = 'http://schemas.openxmlformats.org/drawingml/2006/table'
NO_STYLE_NO_GRID = '{2D5ABB26-0587-4C30-8999-92F81FD0307C}'
FILL_TAGS = 'a:noFill | a:solidFill | a:gradFill | a:pattFill'


def table_element(frame):
    if frame.tag == f'{{{P}}}graphicFrame':
        return frame.find(f'a:graphic/a:graphicData[@uri="{TABLE_URI}"]/a:tbl', NS)
    return None


def table_styles(package):
    part = 'ppt/presentation.xml'
    matches = [r for r in xml(package[rels_name(part)]) if r.get('Type', '').endswith('/tableStyles')]
    if not matches:
        return None
    if len(matches) != 1 or matches[0].get('TargetMode') == 'External':
        raise ValueError('Invalid PowerPoint table styles relationship')
    style_part = resolve(part, matches[0].get('Target'))
    return xml(package[style_part])


def freeze_style_id(table, target, source, *, explicit_native=False):
    """A table style ID can refer to a package-local style or an Office built-in."""
    props = table.find('a:tblPr', NS)
    if props is not None and props.find('a:tableStyle', NS) is not None:
        raise ValueError('Inline custom table styles require whole-page reuse')
    style_lists = [table_styles(pkg) for pkg in (source, target)]
    explicit = props.findtext('a:tableStyleId', namespaces=NS) if props is not None else None
    style_id = explicit or (style_lists[0].get('def') if style_lists[0] is not None else None)
    if style_id:
        try:
            UUID(style_id)
        except ValueError as exc:
            raise ValueError('Invalid source table style ID') from exc
    elif not explicit_native:
        if all(root is None or not root.get('def') for root in style_lists):
            return
        raise ValueError('Cannot resolve the source table style ID')
    definitions = [root.xpath('./a:tblStyle[@styleId=$id]', namespaces=NS, id=style_id)
                   if root is not None and style_id else [] for root in style_lists]

    if explicit_native:
        if definitions[0] or (style_lists[1] is not None and style_lists[1].xpath(
                './a:tblStyle[@styleId=$id]', namespaces=NS, id=NO_STYLE_NO_GRID)):
            raise ValueError('Cross-theme custom table styles require whole-page reuse')
        require_explicit_cells(table)
        style_id = NO_STYLE_NO_GRID
    elif any(len(matches) > 1 for matches in definitions) or [fingerprint(n) for n in definitions[0]] != [
            fingerprint(n) for n in definitions[1]]:
        raise ValueError('Table style is package-local and differs in the target')
    if props is None:
        props = X.Element(f'{{{A}}}tblPr')
        table.insert(0, props)
    if not explicit or explicit_native:
        style = props.find('a:tableStyleId', NS)
        if style is None:
            style = X.SubElement(props, f'{{{A}}}tableStyleId')
        style.text = style_id
    if explicit_native:
        for option in ('firstRow', 'lastRow', 'firstCol', 'lastCol', 'bandRow', 'bandCol'):
            props.attrib.pop(option, None)


def require_explicit_cells(table):
    """Cross-theme reuse needs local paint, strokes and run typography."""
    for cell in table.xpath('./a:tr/a:tc', namespaces=NS):
        props = cell.find('a:tcPr', NS)
        if (props is None or not props.xpath(FILL_TAGS, namespaces=NS)
                or props.find('a:cell3D', NS) is not None
                or any(not props.xpath(f'a:ln{side}/*[self::a:noFill or self::a:solidFill or self::a:gradFill]',
                                       namespaces=NS) for side in ('L', 'R', 'T', 'B'))):
            raise ValueError('Cross-theme table needs explicit fills and four borders in every cell')


def set_text_color(prop, color):
    if not isinstance(color, str) or not RGB.fullmatch(color):
        raise ValueError('text_rgb must be a six-digit RGB value')
    for paint in prop.xpath(FILL_TAGS + ' | a:blipFill | a:grpFill', namespaces=NS):
        prop.remove(paint)
    fill = X.Element(f'{{{A}}}solidFill')
    # Character properties put line before paint and effects/fonts after paint.
    prop.insert(1 if prop.find('a:ln', NS) is not None else 0, fill)
    X.SubElement(fill, f'{{{A}}}srgbClr', val=color.upper())


def style_cell(cell, edit):
    from typography import child, format_properties

    body = cell.find('a:txBody', NS)
    if 'align' in edit:
        if edit['align'] not in ('l', 'ctr', 'r'):
            raise ValueError('Table cell align must be l, ctr or r')
        for para in body.findall('a:p', NS):
            child(para, 'pPr', first=True).set('algn', edit['align'])
    rule = {}
    if 'font_size_pt' in edit:
        size = edit['font_size_pt']
        if not finite_number(size) or not 1 <= size <= 400:
            raise ValueError('Invalid table cell font_size_pt')
        rule['size'] = size
    if 'bold' in edit:
        if type(edit['bold']) is not bool:
            raise ValueError('Table cell bold must be a boolean')
        rule['bold'] = edit['bold']
    for prop in body.xpath('.//a:rPr | .//a:defRPr | .//a:endParaRPr', namespaces=NS):
        format_properties(prop, rule)
        if 'text_rgb' in edit:
            set_text_color(prop, edit['text_rgb'])


def edit_table(frame, options):
    if not isinstance(options, dict) or set(options) - {'cells', 'column_widths_emu', 'row_heights_emu', 'retain_source_cells'}:
        raise ValueError('Invalid table import options')
    tbl = table_element(frame)
    rows = tbl.findall('a:tr', NS)
    columns = tbl.findall('a:tblGrid/a:gridCol', NS)
    if not rows or not columns or any(len(row.findall('a:tc', NS)) != len(columns) for row in rows):
        raise ValueError('Table grid is empty or inconsistent')
    cells = options.get('cells', [])
    retain = options.get('retain_source_cells', False)
    if not isinstance(cells, list) or type(retain) is not bool or not cells and not retain:
        raise ValueError('Provide table cells to fill or explicitly retain_source_cells')
    seen = set()
    for item in cells:
        if not isinstance(item, dict) or set(item) - {'row', 'col', 'text', 'node_texts', 'font_size_pt', 'text_rgb', 'bold', 'align'}:
            raise ValueError('Invalid imported table cell edit')
        row, col = item.get('row'), item.get('col')
        if (type(row) is not int or not 0 <= row < len(rows) or type(col) is not int or not 0 <= col < len(columns)
                or (row, col) in seen or ('text' in item) == ('node_texts' in item)):
            raise ValueError('Table cell edits must name a unique row and column and supply exactly one text field')
        cell = rows[row].findall('a:tc', NS)[col]
        if any(cell.get(attr) in ('1', 'true') for attr in ('hMerge', 'vMerge')):
            raise ValueError('Edit a merged table cell at its anchor')
        text = item.get('text')
        if isinstance(text, str) and '\n' not in text:
            from typography import child

            nodes = cell.xpath('./a:txBody//a:t', namespaces=NS)
            if not nodes:
                para = cell.find('a:txBody/a:p', NS)
                if para is None:
                    raise ValueError('Cell has no editable text paragraph')
                run = X.Element(f'{{{A}}}r')
                end = para.find('a:endParaRPr', NS)
                if end is not None:
                    props = deepcopy(end)
                    props.tag = f'{{{A}}}rPr'
                    run.append(props)
                else:
                    child(run, 'rPr')
                para.insert(para.index(end) if end is not None else len(para), run)
                nodes = [X.SubElement(run, f'{{{A}}}t')]
            replace_text(cell, {'node_texts': [text] + [''] * (len(nodes) - 1)})
        else:
            replace_text(cell, item)
        style_cell(cell, item)
        seen.add((row, col))
    if not retain and any((r, c) not in seen for r, row in enumerate(rows)
                          for c, cell in enumerate(row.findall('a:tc', NS))
                          if not any(cell.get(attr) in ('1', 'true') for attr in ('hMerge', 'vMerge'))
                          and cell.xpath('.//a:t[normalize-space()]', namespaces=NS)):
        raise ValueError('Donor table contains unfilled source cells')
    ext = frame.find('p:xfrm/a:ext', NS)
    for field, nodes, attr, axis in (('column_widths_emu', columns, 'w', 'cx'),
                                    ('row_heights_emu', rows, 'h', 'cy')):
        if field not in options:
            continue
        sizes = options[field]
        if not isinstance(sizes, list) or len(sizes) != len(nodes) or any(type(v) is not int or v <= 0 for v in sizes):
            raise ValueError(f'{field} requires a positive size for every existing row or column')
        if ext is None:
            raise ValueError('Table transform is missing')
        for node, value in zip(nodes, sizes):
            node.set(attr, str(value))
        ext.set(axis, str(sum(sizes)))
