"""Compare the explicit style of a borrowed object with native target shapes."""
import colorsys
import re

from workbench import NS, xml


FILL_RGB = ('.//p:spPr/a:solidFill/a:srgbClr | .//p:spPr/a:gradFill/a:gsLst/a:gs/a:srgbClr'
            ' | .//a:tcPr/a:solidFill/a:srgbClr')
LINE_RGB = './/p:spPr/a:ln/a:solidFill/a:srgbClr | .//a:tcPr/*[starts-with(local-name(), "ln")]/a:solidFill/a:srgbClr'
RGB = re.compile('[A-Fa-f0-9]{6}')


def values(node, query):
    return sorted(set(node.xpath(query, namespaces=NS)))


def rgb_fills(node):
    return {value.upper() for element in node.xpath(FILL_RGB, namespaces=NS)
            if (value := element.get('val')) is not None
            if RGB.fullmatch(value)}


def explicit_style(node):
    texts = './/a:rPr'
    return {
        'fill_rgb': sorted(rgb_fills(node)),
        'text_rgb': values(node, f'{texts}/a:solidFill/a:srgbClr/@val'),
        'font_latin': values(node, f'{texts}/a:latin/@typeface'),
        'font_east_asian': values(node, f'{texts}/a:ea/@typeface'),
        'font_size_hundredths_pt': values(node, f'{texts}/@sz'),
        'bold_flags': values(node, f'{texts}/@b'),
        'line_width_emu': values(node, './/p:spPr/a:ln/@w'),
        'line_rgb': values(node, f'({LINE_RGB})/@val'),
        'geometry_presets': values(node, './/p:spPr/a:prstGeom/@prst'),
        'geometry_adjustments': values(node, './/p:spPr/a:prstGeom/a:avLst/a:gd/@fmla'),
        'text_insets_emu': {edge: values(node, f'.//p:txBody/a:bodyPr/@{edge}Ins')
                            for edge in ('l', 't', 'r', 'b')},
        'has_explicit_shadow': bool(node.xpath('.//a:outerShdw | .//a:innerShdw', namespaces=NS)),
    }


def accent_hues(colors):
    for rgb in colors:
        hue, saturation, value = colorsys.rgb_to_hsv(*(int(rgb[i:i + 2], 16) / 255 for i in (0, 2, 4)))
        if saturation >= .30 and value >= .24:
            yield hue


def similar_hue(left, right):
    distance = abs(left - right)
    return min(distance, 1 - distance) <= 1 / 12


def compatibility(before, after, target, target_slide, original_refs):
    reference = explicit_style(target_slide)
    palette = set(reference['fill_rgb'])
    scope = 'target_slide'
    if not list(accent_hues(palette)):
        # An unpainted content page can still belong to a deck with a clear
        # accent on other native pages. Never use slide images or chart colors.
        palette = set().union(*(rgb_fills(xml(target[ref.part_name])) for ref in original_refs))
        scope = 'target_deck'
    target_hues = list(accent_hues(palette))
    incoming_hues = list(accent_hues(after['fill_rgb']))
    clear_target = bool(target_hues) and all(similar_hue(a, b) for a in target_hues for b in target_hues)
    clear_donor = bool(incoming_hues) and all(similar_hue(a, b) for a in incoming_hues for b in incoming_hues)
    conflict = clear_target and clear_donor and not any(
        similar_hue(a, b) for a in target_hues for b in incoming_hues)
    differences = [key for key, value in after.items()
                   if key != 'fill_rgb' and value and reference[key] and value != reference[key]]
    return {'status': 'accent_conflict' if conflict else 'review_on_render',
            'target_palette_scope': scope, 'target_fill_rgb': sorted(palette),
            'target_slide_explicit_style': reference, 'donor_explicit_style': before,
            'imported_explicit_style': after, 'compare_on_render': differences,
            'limits': 'Explicit native properties only. Inspect rendered inheritance, contrast, apparent weight and spacing.'}
