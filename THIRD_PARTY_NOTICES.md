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
