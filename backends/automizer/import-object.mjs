// pptx-automizer is deliberately used only for an isolated staging file.
import fs from 'node:fs';
import path from 'node:path';
import bundle from 'pptx-automizer';

const Automizer = bundle.default ?? bundle;
const request = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const automizer = new Automizer({
  outputDir: path.dirname(request.output),
  removeExistingSlides: true,
  autoImportSlideMasters: true,
  cleanupPlaceholders: false,
  cleanup: false,
  continueOnError: false,
  verbosity: 0,
});
automizer.loadRoot(fs.readFileSync(request.target));
automizer.load(fs.readFileSync(request.target), 'target');
automizer.load(fs.readFileSync(request.donor), 'donor');
automizer.addSlide('target', request.target_part_number, (slide) => {
  slide.addElement('donor', request.source_part_number, request.source_name, (element) => {
    const properties = element.getElementsByTagName('p:cNvPr').item(0);
    if (!properties) throw new Error('Imported object has no native shape identity');
    properties.setAttribute('name', request.marker);
  });
});
await automizer.write(path.basename(request.output));
console.log(JSON.stringify({ output: request.output, marker: request.marker, backend: 'pptx-automizer@0.9.4' }));
