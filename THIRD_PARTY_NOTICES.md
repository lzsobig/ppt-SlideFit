# Third-party notices

## slide-master

- Source: https://github.com/byungjunjang/slide-master
- Pinned commit: `f2d9fefca2e7883856a563814402e842b6573400`
- License: MIT
- License text: [scripts/vendor/LICENSE.slide-master.txt](scripts/vendor/LICENSE.slide-master.txt)
- Vendored files, hashes and local adaptations: [references/upstream.json](references/upstream.json)

The vendored files retain their upstream license. Local adaptations preserve source notes and presentation dependencies as documented in the manifest.

## Optional dependencies and design references

- `pptx-automizer` 0.9.4 is installed separately using the committed npm lockfile; its package contains its own license.
- Other research and design references are recorded in [references/fusion-sources.json](references/fusion-sources.json).
- No Anthropic proprietary source code or user-provided font files are included.

## bluewhite-ppt-skills (research-ppt-skill)

- Source: https://github.com/dminghao12-dotcom/bluewhite-ppt-skills
- Pinned commit: `50ebd9584e261081dc7ac2e35eaa0a9bf4e46a30`
- License: MIT
- License text: [scripts/vendor/LICENSE.bluewhite-ppt-skills.txt](scripts/vendor/LICENSE.bluewhite-ppt-skills.txt)

Adapted MIT-licensed components: `scripts/trim_margins.py`, `scripts/notes_docx.py`, `scripts/omml.py`, and the decoupled 16-page-type academic layout engine under `scripts/research_deck/`. Upstream university crests/logos (`xmu-*.png`) are excluded and not distributed.

## Offline planning references

- PPT Master `5e8856be0da8e6bc85c4aa28acc614478f7b7137`, MIT. [License](references/upstream-planning/ppt-master-LICENSE)
- Humanize PPT `ff96752c04ce4902d9a714da9fb72db6c1fb4f4b`, MIT. [License](references/upstream-planning/humanize-ppt-LICENSE)
- Scientific Agent Skills `f7a50ed2956fb45e32bd44cc5c713d4f0ac99f93`, MIT. The unmodified Research Lookup subsection of Scientific Slides is included. [License](references/upstream-planning/scientific-slides-LICENSE.md)
- The Bluewhite research outline is covered by the bluewhite-ppt-skills license above.
- The four planning documents are byte-for-byte upstream copies. [Pinned files and SHA-256 hashes](references/fusion-sources.json)
