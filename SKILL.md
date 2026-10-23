---
name: ppt-template-workbench
description: 保持现成 PPTX 模板样式，挑选和复用原页面、文字框、图片框及装饰，替换为用户材料。适用于套模板、保持格式换文字换图片、从指定模板库选版式，以及按需参考样图制作首页艺术字并回填；不默认重新设计或预设色调。
---

# ppt-SlideFit

把已有模板当作可复用的原生 PowerPoint 对象库。默认保留母版、主题、字体、字号、配色、几何位置、段落格式、图片框效果、原有动画和切换。用户的模板优先于个人默认色调或其他设计 skill。内容需来自材料，模板中的旧数据、单位、姓名、页码和图注都不能自动当作事实沿用。

## 开始

所有脚本路径相对本 skill，运行时解析为绝对路径。先运行 `python scripts/workbench.py doctor`；核心需要 Python 3.10+、lxml、Pillow，Windows 实际渲染需要 PowerPoint 与 pywin32。缺失时可运行 `python -m pip install -r scripts/requirements-core.txt`，不默认装 TeX、Graphviz 或 LibreOffice。

1. 在任务目录创建独立项目，使用 `sources/`、`analysis/`、`exports/`、`validation/`。把用户输入复制到 sources，保留原件，不移动文件。项目产物不要写进 skill 目录。
2. 读懂用户材料；提取要保留的结论、数字、单位、图片和引用。输入可为文本、Markdown、Word、PDF 和图片。按格式使用可用的读取工具，保密材料不传第三方网站。
3. 先检查是否已有与本次模板完整 SHA256 匹配的本地注册记录；命中且哈希校验通过时复用缓存分析和原稿预览，不重复解析。用户指定已入库模板时，可直接使用只读缓存原稿，并在任务中记录 template_id。没有匹配缓存时，对提供的 PPTX 执行分析并渲染原稿：

```text
python scripts/workbench.py analyze sources/template.pptx -o analysis/library.json
python scripts/render_powerpoint.py sources/template.pptx -o validation/original
```

4. 查看原稿缩略图及候选页，结合 library 的对象、文字片段、段落、图片、表格和图表结构，将材料匹配到合适模板页。材料较多或需要挑版式时，按 [内容与版式匹配](references/content-matching.md) 整理带来源的内容单元，并用 `scripts/recommend.py` 生成候选页与容量提示；模型再结合预览判断。少量明确的替换不必走推荐流程，不能仅靠关键词或文本长度选页。
   原页确需补充局部组件时，按 [同稿组件复用](references/components.md) 建立带预览的对象清单，看原页后标注用途，再按内容类型、条目数和原文字密度检索。优先同一份 PPT 的已有组合，不把结构识别当成自动语义理解，不为组件重做原页面。
   需要重复使用模板或可靠填充组件时，按 [模板入库与参数注册表](references/registry.md) 缓存完整模板、预览和标注，查询组件 schema 并校验参数后生成原生填充计划。普通文字、富文本和图片槽不能混用；旧材料不能默认作为静态内容保留。
5. 编写 `analysis/fill-plan.json`，按 [填充接口](references/fill-plan.md) 设置来源哈希、页面顺序和替换内容。记录每页用途及选用理由，材料充分时直接制作，无需强制访谈或逐步确认。
6. 执行填充，然后实际渲染并检查：

```text
python scripts/workbench.py apply sources/template.pptx analysis/fill-plan.json -o exports/filled.pptx
python scripts/render_powerpoint.py exports/filled.pptx -o validation/filled
python scripts/workbench.py validate exports/filled.pptx -o validation/package.json
```

输出必须用新路径。修订时写版本文件名，并使用新的预览目录，避免混入旧截图。

## 怎样套模板

- 优先本次给的 PPT，通常已够用；不够时才查用户指定的本地库，再考虑公开网络模板。见 [模板库与跨模板复用](references/template-library.md)。
- 优先复用完整页面，其次借用同模板的文字框、图片、装饰及原生组合。保留组内相对位置和原样式；需要移入目标页时可在计划中显式平移，先确认留白与阅读顺序，不默认缩放或自动避让。保持原顺序是默认起点，允许为材料的逻辑合理复制、删减和排列，交付时说明变化。
- 三个并列观点用三栏页；六个观点可复用两页。不要把六条硬塞进三栏或重新画一个六栏布局。
- 普通文字直接换；富文本先判断原强调是否仍适用于新句子。原 `a:t` 分段只是技术边界，不能把旧字体和粗斜体机械分配给新句子的每几个字。不要用 `shape.text = ...` 或清空 text frame 后重写。
- 字体优先保持原模板的实际风格、字重与强调层次。替换前与填充后均按 [字体资源](references/font-resources.md) 运行字体预检，核对完整字体安装、新字符覆盖及嵌入子集；不能用“原稿能显示”或“字体名称一致”代替检查。只有嵌入子集而缺少完整字体时，先补装原字体；确实不可获取，再显式替换指定家族并实际渲染。未解决的主题继承、缺字和逐字回退不能宣称字体验收通过。当前用户字体库及安装流程见该文档，不因缺字体直接把整套模板换成通用字体。
- 替换后检查同句字体与居中。按新内容对应原有正文和强调片段，保留有意的字体组合，消除无意混杂、缺字回退及错位。确需修正时按 [字体与对齐](references/typography.md) 使用 `scripts/typography.py` 定点处理；不要默认对整页或全稿套用一种角色字体表，也不固定宋体、黑体或行楷组合。选择以模板协调、内容适合和实际好看为准。
- 用户要求首页艺术字、参考图换字或丝绸/金属等材质时，按 [首页艺术字](references/cover-art.md) 选择字形、排布与材质，生成并核对独立透明素材，再用 `scripts/cover_art.py` 显式回填原标题区域。继续保留原模板背景、副标题和装饰；艺术字图片的可移动性不等于逐字可编辑，不默认把普通标题/正文图片化，也不预设颜色。生成工具按环境可用性调用，不默认安装模型。
- 文字放不下：精简冗余但保留事实 → 换更合适的原页/框 → 复制页面拆分。默认不缩字、不扩大框、不挪装饰；必须改版才说明并询问。
- 图片换内容、保留原框和效果；默认裁剪填充，可调整裁剪焦点，检查人物和关键主体。图片替换不能污染其他复用页上的同源图片。
- 装饰不必强行全部使用。跨模板优先选风格相近的完整页，检查画幅、字体、主题、线条和圆角；不要将不同主题直接混成一页。
- 确需跨模板借文字框、装饰、图片或组合对象时，使用 [对象导入](references/object-import.md) 的 pptx-automizer 暂存适配器。它只把兼容对象补进原稿，原有对象、动画和备注不通过该后端重建。主题继承不兼容、占位符和带动画的来源对象不自动导入，改用完整页复用。
- 普通表格和受支持的原生图表可更新数据；不改行列结构。SmartArt、复杂组合图表、链接图片、特殊效果和空文字框的限制见填充接口；不要静默栅格化或擅自重画。
- 不额外加载一整套从零设计/科研流程。公式密集时可使用已有科学工具准备公式，尽量匹配模板；需要新增公式对象时单独验证，不承诺图片公式可编辑。
- 论文、组会、科研与答辩材料使用 [科研模板模式](references/scientific-template.md) 的证据、图表、引用和公式检查；仍以用户模板和原页面为核心，不强制 Nature 风格或更换字体体系。

## 检查与交付

按 [检查规范](references/verification.md) 对比原稿与新稿。结构校验通过、样式指纹通过、PowerPoint 能打开、人工或模型视觉检查通过是不同结论。

至少检查文字完整性、数字单位、残留旧内容、溢出、图片裁剪、图表数据和样式漂移。查看实际 PNG；不能只看脚本成功或 JSON 报告。静态导出不等于动画播放测试。

最终提供可编辑 PPTX 链接、预览链接及简短调整/限制说明。未做的视觉或播放检查必须明确写出。现有工具无法安全编辑时，保留原件，指出具体对象并请求必要的内容或选择，不换成整页图片交差。

## 实现来源

MIT 许可的 slide-master 克隆/分析/表格/图表引擎固定在 `references/upstream.json` 所列提交，许可证保存在 `scripts/vendor/LICENSE.slide-master.txt`。本地适配保留原有备注和切换，不使用上游的强制确认或默认淡入流程。新增 pptx-automizer 0.9.4 可选对象后端，版本与依赖由 package-lock.json 固定。

借鉴 SlideAgent 的“页面结构理解 → 材料内容映射 → 执行后验证”思路，未复制其代码或安装其数据库/模型服务。来源与整合边界记录在 `references/fusion-sources.json`。其余脚本为本 skill 的实现；未复制 Anthropic 专有代码。
