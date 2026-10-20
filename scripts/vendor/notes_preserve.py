"""Local adapter: give cloned slides independent source notes and valid backrefs."""
import posixpath
from xml.etree import ElementTree as ET
from template_fill_pptx.ooxml import REL_NS, NOTES_SLIDE_REL_TYPE, SLIDE_REL_TYPE, _normalize_part, _rels_name_for_part, _xml_bytes
from template_fill_pptx.package import _add_content_type_override


def clone_source_notes(slide_rels, new_slide_part, entries, content_root, allocate):
    for rel in slide_rels:
        if rel.get('Type') != NOTES_SLIDE_REL_TYPE:
            continue
        old_part = _normalize_part(rel.get('Target'), new_slide_part)
        new_part = allocate(old_part)
        entries[new_part] = entries[old_part]
        _add_content_type_override(content_root, new_part, 'application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml')
        rr = ET.fromstring(entries[_rels_name_for_part(old_part)])
        for backref in rr:
            if backref.get('Type') == SLIDE_REL_TYPE:
                backref.set('Target', posixpath.relpath(new_slide_part, posixpath.dirname(new_part)))
        entries[_rels_name_for_part(new_part)] = _xml_bytes(rr)
        rel.set('Target', posixpath.relpath(new_part, posixpath.dirname(new_slide_part)))
