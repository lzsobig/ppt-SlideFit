---
name: ppt-slidefit
description: 保持现成 PPTX 模板样式，挑选和复用原页面、文字框、图片框、图表、表格及装饰，替换为用户材料。适用于套模板、保持格式换文字换图片、栏目定位与排版修复、从指定模板库选版式、科研证据汇报与项目路演 profile，以及按需参考样图制作首页艺术字并回填；不默认重新设计或预设色调。
---

# ppt-SlideFit

论文插图交给 research-diagram-workbench，本技能提供[模板检索与挑图接口](references/paper-figure.md)。

新增版面元素时，避免用字母加竖线、彩色标题条、右上角重复副标题和等宽卡片制造层级。按[图面检查](references/composition-and-review.md)看实渲结果，指定模板原有样式优先。

把已有模板当作可复用的原生 PowerPoint 对象库。默认保留母版、主题、字体、字号、配色、几何位置、段落格式、图片框效果、原有动画和切换。用户的模板优先于个人默认色调或其他设计 skill。内容需来自材料，模板中的旧数据、单位、姓名、页码和图注都不能自动当作事实沿用。

> **红线：严禁手写 `python-pptx` 从零搭版式/画大字报。** 除科研高密度场景明确选用 `workbench.py build-research-deck` 外，**严禁从空白页或删空原页后自己用 `add_shape` / `add_textbox` 拼装整页或画极简金句页**。重做、改版式或新增页面时，复制并原生替换用户模板、从本地库或联网取得的可编辑 PPTX 原页，或通过 `workbench.py import-objects` 借入现成的原生组件。

用户明确说某份 PPTX 可以直接套用时，以该文件的原生页面为版式库，记录输出页所用的原页，优先在原来的可编辑标题、文字区、图框和装饰上替换内容。优先用给定模板的完整图文结构承载内容，再调整有具体需要的局部。

未指定模板且本地没有贴题的候选时，主动联网找可下载、可编辑的 PPTX；按题材、页面用途和放映可读性选，不只看配色。先实渲封面和代表性正文页，确认字号和图文关系，再铺开整稿。详见 [整稿选页与多模板检索](references/page-planning.md#整稿选页与多模板检索)。

整稿先从代表性原页读出模板的版式、字号和用色规律，再决定每页沿用整页、补原生组件还是保持现状。网图由可用的联网搜索工具召回，选图要看原图在实际图框里的裁切和阅读效果。详见 [用原模板做设计决定和主动配图](references/page-planning.md#读懂原模板再选页和选件)。

挑选或更换封面前，读取本地模板库根目录的 `cover-preferences.md`（如有），按其中允许的封面构图、学校和署名规则选择原生模板页。换校徽或院徽时一并检查封面的母版、版式和 PowerPoint 实渲画面。

## 开始

所有脚本路径相对本 skill，运行时解析为绝对路径。先运行 `python scripts/workbench.py doctor`。核心需要 Python 3.10+、lxml、Pillow，Windows 实际渲染需要 PowerPoint 与 pywin32。缺失时可运行 `python -m pip install -r scripts/requirements-core.txt`，不默认装 TeX、Graphviz 或 LibreOffice。`doctor` 的 `skill_install` 必须为 `ok: true`。从源码更新后运行 `powershell -ExecutionPolicy Bypass -File scripts/install_skill.ps1 -Destination "<目标 Codex 目录>\skills\ppt-slidefit"`，目标须指向技能自身的目录。

如果用户问正在用的是不是最新版，从源码运行 `python scripts/workbench.py doctor --against-install <实际加载的技能目录>`。安装清单通过只代表该副本与自己的清单一致。检查宿主实际加载路径，和源码比对后再答。

## 按任务走最短路径

- **快速替换**：按原页号和对象 ID 建填充计划，执行 `workbench.py apply`，用 `workbench.py deliver --slides <改动页>` 渲染并核对。这条路径适用于不增删页的普通局部换内容。
- **整稿制作**：先打开 [逐页规划所用的上游原文](references/page-planning.md#从材料到每页的论证)，按原文组织材料和大纲。通用稿先定听众和立意，按需要轻量调研，画面默认省去出处标注。科研稿按 [科研调研与证据梳理](references/scientific-template.md#科研调研与证据梳理) 读取科研资料与大纲原文。大纲就绪后，优先在用户给定的模板里自主挑原生页和组件。有已填内容的参考成稿时，[从成稿学习讲法](references/page-planning.md#从填好内容的成稿学习讲法)。用 `workbench.py recommend` 看全稿组合，有多份模板或组件需求时加 `--pool`，看过原页和证据图再确认 storyboard、填充与实渲。
- **资料与媒体搜集**：按 [素材搜索与交接](references/media-sourcing.md) 落盘原始资料、图片和可获取的完整视频，附来源与索引。用户要人工剪辑时，交付完整片源和看片定位，剪辑与嵌入交给人工。
- **局部精修**：确认用户最新底稿和授权页，按 [局部原生试排](references/verification.md#局部原生试排) 调整定位、字号或图框，用目标页的 PowerPoint 前后对比复测。需证明其他页一致时，按 [局部修订验收](references/verification.md) 跑整稿差异检查。

多栏、分阶段或嵌套组的填充，在计划中绑定审阅过的区域再 apply。交付入口先生成逐页观察任务，实际看过渲染并记录后用同一命令带观察文件复验。[绑定与交付](references/verification.md#统一交付门禁)

科研双图和多项定量解读可在 brief 指定 `main_image_aspect_ratio`（主图宽除以高），结合候选页的 `visual_fit` 审阅。完整交付时查阅 `delivery.json` 中的 `object_audit`，按页号和组内路径核对遗留图表。跨模板原生文字组件需要沿用来源主题时，参见 [跨模板导入](references/verification.md#可见对象与主题显式化)。

陌生模板不必先入库：运行 `workbench.py portrait`，把画像直接交给 `recommend` 或 storyboard。整稿的导航、徽标和中西文排版可按 [整稿一致性](references/fill-plan.md#整稿一致性) 显式同步；科研、答辩和路演交付会阻断内部稿件注脚和未替换的占位文字。先核对画像推断，再批量修改。

## 先选工作 profile

- 普通套模板、换文字和图片：`general`，沿用下面的默认流程。
- 论文、组会、答辩和科研进展：`research`。先读 [设计承诺与对象蓝图](references/design-brief.md) 和 [科研模板模式](references/scientific-template.md)。
- 创赛、融资、项目答辩和合作路演：`roadshow`。先读 [设计承诺与对象蓝图](references/design-brief.md) 和 [项目路演](references/roadshow.md)。
- 职规赛、个人成长与职业发展答辩：用 [职业发展答辩](references/career-defense.md) 组织内容，技术项目作为个人能力的证据。单页精修沿用 `general` 的局部工作流。

科研和路演任务在内容匹配前运行：

```text
python scripts/profile.py analysis/content-brief.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json -o analysis/profile-audit.json
```

有 errors 时先修正。科研页面必须有可辩护的行动标题、SO WHAT、证据 ID、版式家族/变体、预期对象和设计承诺；路演还必须有 SCR 叙事。模板仍然优先，不因 profile 自动重做配色或字体。
科研整稿在选页排版前，先按 [科研模板模式](references/scientific-template.md) 顺讲一遍每页的问题、回答、主证据与转场。裁切的证据图在实际放映画面大小下检查图边、图例和坐标轴。交付前执行 [科研成稿绑定验收](references/verification.md#科研成稿绑定验收)，让内容、图表观察、渲染与所交付的文件对应。

用户说“按我现在改的版本继续”时，先根据可用文件、修改时间和用户所述手改内容找到实际底稿，记录路径及哈希。找到多个疑似版本时核对他们提到的手改痕迹。老师建议或参考 PPT 提供背景，实际动哪些页由用户当前批准范围决定。增删页后记录原页号与成稿页号的对应。

1. 在任务目录创建独立项目，使用 `sources/`、`analysis/`、`exports/`、`validation/`。把用户输入复制到 sources，保留原件，不移动文件。项目产物不要写进 skill 目录。
2. 读懂用户材料；提取要保留的结论、数字、单位、图片和引用。整稿按 [逐页规划](references/page-planning.md#从材料到每页的论证) 把查证结果写进 `analysis/content-brief.json` 后再匹配模板页。论文 PDF 的原图先按 [PDF 配图](references/pdf-assets.md) 查看原页、核对图号和裁取完整证据，接入现有素材和证据清单。保密材料只在本地处理。
3. 先检查是否已有与本次模板完整 SHA256 匹配的本地注册记录；命中且哈希校验通过时复用缓存分析和原稿预览，不重复解析。用户指定已入库模板时，可直接使用只读缓存原稿，并在任务中记录 template_id。没有匹配缓存时，对提供的 PPTX 执行分析并渲染原稿：

```text
python scripts/workbench.py analyze sources/template.pptx -o analysis/library.json
python scripts/render_powerpoint.py sources/template.pptx -o validation/original
```

4. 查看原稿缩略图及候选页，结合 library 的对象、文字片段、段落、图片、表格和图表结构，将材料匹配到合适模板页。材料较多或需要挑版式时，按 [内容与版式匹配](references/content-matching.md) 整理带来源的内容单元，并用 `scripts/recommend.py` 生成候选页与容量提示。如模板已按哈希入库，优先使用注册返回的 `analysis` 与 `page_catalog`，将后者传入 `--page-catalog` 参与排序，再结合预览决定。少量明确的替换不必走推荐流程。
   制作多页整稿时，按 [逐页规划与主动配图](references/page-planning.md) 先确定全稿叙事、每页结论、表达方式与图片用途。使用 `media_assets.py` 提取材料图片并看联系表和原图，按真实需要自主选原图、搜索补图或生成非事实插图；不等用户逐页指定，也不强制每页有图。用 `storyboard.py draft/check/compile` 将审核后的整页选择、标题槽和图文绑定接入现有执行器。模板旧照片、图表和表格必须显式更新或说明保留原因；未完成配图不当作完成稿。
   已入库模板的 storyboard 自动读取原页用途。用户未指定底稿时，按题材和所需页型查看 `workbench.py select-template` 的本地候选，结合 `donor_libraries` 判断哪些只适合作供体。本地候选若只是配色相近或缺少承载主线的页型，不硬用排名第一的结果，直接联网找对应题材的原生模板。所选主模板应能覆盖整份提纲的主要页面用途。
   插图前可运行 `workbench.py trim-margins <figs> --out analysis/figs --auto-layout auto --target-ratio 1.7` 自动去白边并在竖图进宽框时按安全白带自动横拼/提示窄框。
   原页确需补局部组件时，先量出安全区域并列出要保护的主图、标题和页脚。按用途和真实容量选件，选中后在 storyboard 填写组件参数与材料来源。跨稿局部只调用通过兼容检查且适合当前视觉的对象。见 [组件用途与边界](references/components.md)。
5. 编写 `analysis/fill-plan.json`，按 [填充接口](references/fill-plan.md) 设置来源哈希、页面顺序和替换内容。记录每页用途及选用理由，材料充分时直接制作，无需强制访谈或逐步确认。
   - **前置适配门禁（Pre-Flight）**：在写入 PPTX 前先运行 `python scripts/workbench.py preflight sources/template.pptx analysis/fill-plan.json --auto-trim-dir analysis/figs -o analysis/preflight.json`（也可在 `apply` 时加 `--preflight`），提前拦截超字数槽位、溯源字样、旧词残留、图片大白边及竖图进宽框，把问题消灭在生成前。
   - **样板页 3 页先行校准**：整稿 `>= 6` 页时，先按 [样板页先行校准与独立视觉挑刺](references/visual-critic.md) 跑通 3 页代表页（封面 + 核心图文/证据页 + 多栏/流程页）并实渲锁定节奏，再扩展其余页面。
   对多栏、阶段、卡片或组合页，按 [对象定位与版式关系](references/layout.md) 看原图确认区域、容器与内容对象的一一对应，保存哈希绑定的区域标注与填充后绑定。先用 `layout.py analyze --focus top` 找区域/容器，再用 `--focus all` 或 `--ids` 核对组内槽位；不能只按对象遍历顺序分配文字，无法确认的对象保留为库存。
6. 执行填充，然后实际渲染并检查：

```text
python scripts/workbench.py apply sources/template.pptx analysis/fill-plan.json --preflight -o exports/filled.pptx
python scripts/workbench.py deliver exports/filled.pptx --template sources/template.pptx --plan analysis/fill-plan.json --aesthetic-gate -o validation/delivery
```

若 `deliver` 报出轻微文字溢出、宽字距或东亚避头尾问题，先运行 `python scripts/workbench.py auto-polish exports/filled.pptx -o exports/polished.pptx --delivery validation/delivery/delivery.json --plan analysis/fill-plan.json` 做受控原生微修并复渲，超出可读字号下限的槽位按报告精简文案。
整稿视觉验收推荐按 [独立视觉挑刺协议](references/visual-critic.md) 在干净上下文中只看 `visual-review-tasks.json` 与渲染图出具 `observations.json`，再带 `--observations` 复验 `deliver`。

输出必须用新路径。局部修订用 `--slides` 或 `--from-plan` 只渲染相关页，配 `--compare-dir` 看调整前后。用 `audit-deck` 找跨页对齐、字号层级和低密度构图问题，再按 [检查规范](references/verification.md) 全量渲染验收。
现有原生页要同时改文案、摆图、移动结论框时，可用 [局部原生试排](references/verification.md#局部原生试排) 的 `reflow.py` 记录一份可重跑计划。先理清这页回答什么、主证据和前后转场，再填框。试排只渲染计划中的页。

同一大稿反复修改，可用 `workbench.py workspace init/revise/publish` 追踪同一基稿的多轮修订。只有需要减小文件或受上传限额约束时才调用 `gc` 或 `export`，命令和边界见 [工作区与交付](references/workspace-delivery.md)。

给 deliver 传入重复的 `--stale-term`，扫描本次必须清除的旧项目名、数据表述和单位。逐页看 PowerPoint 渲染，检查文字槽位、标题换行、重叠、科研图可读性及内容疏密。发现问题先改文案、换框或换页并重渲染。已有审核区域标注时可用 `layout.py plan/check/apply` 定点调整。用户允许时按 [构图与视觉验收](references/composition-and-review.md) 适度调整字号和框。最多修两轮，再复验最终整稿并报告剩余问题。

用户给出满意的参考页时，选一页同类关键内容做 PowerPoint 同尺度对照。先对齐标题、主证据和解读，让关键图及其图例占据合理尺寸。候选页须在读图、字号及证据对应上至少保持原有效果，退化时回到已认可的结构再试。门禁结果与画面是否可交付分别记录。详见 [科研结果页对照](references/composition-and-review.md#科研结果页对照)。

把信息密度的**充要性**（能进一页就进一页）和投影可读性当作交付条件：
- 上下双子图按页面结构二选一：若为「左图右解读」同主题页（如 `P04` 或任意模板宽图框），优先用 `trim-margins --restack-horizontal` 重排成「顶部单份居中图例 + 左右并排宽图」原地铺满左侧，保留右侧定量解读卡片；若左右两图各自独立对比（如 `P02`），再用 `--split-panels` 拆成左右各半宽并分别配下方解读。不能安全拆图时换窄竖框（图约 35%–40%，解读或表格约 60%），不要把竖图塞入宽横框。先以用户指定模板布局为主；蓝白高密度页只作可选版式或局部结构。
- **充分性（不空洞、不拆散）**：同一论点或同一研究问题的背景约束、方法步骤、主图证据、关键量化指标与结论边界，能同屏读清就合进一页；禁止“单页只放一个孤立要点/概念”或“一页只放两张大图配两行短图注”的低信息量水页。每页写清它增加了什么判断、实际展开了哪几项证据。一张主图或复合双图可以讲充分，原图、图例、单位和关键解释要能同屏读懂。
- **必要性（不堆砌、不重复）**：只保留推动当前判断成立的数据、口径与机制，删掉标题与正文互相复述、过渡废话和无信息增量的装饰堆叠；高密度靠结构化表达（主图 + 量化对比/小表 + 结论条），不靠缩成小字硬塞，更**严禁在页面最底边挂一行孤立句子来拉大包围盒应付留白检测**。**用户提供的图片、实拍现场照、案例配图与本人图表，PPT 画面默认一律不印“图片来源 / 拍摄地 / 摄于…… / 文件出处 / 来源：稿件 §x.x”等溯源字样**（溯源只留在后台清单或备注；仅在学术汇报引用他人已发表文献图表，或用户明确要求时才在画面标出处）；标题用中文大数字或模板原生层级（不用 `01`/`04` 装饰前缀），取模板/品牌同系深色与卡片拉开区分，注意收紧母版宽字距（`spc="0"`）并避开可变字体加粗发虚。用 PowerPoint 实渲图逐页目视排查文字叠压、中部大块空腔和版式/母版层残留的第三方校徽。反复套用图文对开，或只是左右换边，同样按实质构图复查。见 [构图与视觉验收](references/composition-and-review.md)。

## 怎样套模板

- 用户指定的底稿或品牌用于统一整稿风格。按这一页的讲述任务，在本稿和可用本地库中比较完整页与原生组件。见 [模板库与跨模板复用](references/template-library.md)。
- 整页、同稿组件与跨稿组件按内容匹配度选用。一次比较适合一套对照结构，分叉方法可以借流程组，数据与工程口径可以借可编辑表格或指标栏。按目标稿字体、色系、线条和留白调整可改样式，保留组件的内部结构和可编辑性。按材料逻辑定页序，并记录来源页和对象。
- 三个并列观点用三栏页；六个观点可复用两页。不要把六条硬塞进三栏或重新画一个六栏布局。
- 普通文字直接换；富文本先判断原强调是否仍适用于新句子。原 `a:t` 分段只是技术边界，不能把旧字体和粗斜体机械分配给新句子的每几个字。不要用 `shape.text = ...` 或清空 text frame 后重写。
- 字体优先保持原模板的实际风格、字重与强调层次。替换前与填充后均按 [字体资源](references/font-resources.md) 运行字体预检，核对完整字体安装、新字符覆盖及嵌入子集；不能用“原稿能显示”或“字体名称一致”代替检查。只有嵌入子集而缺少完整字体时，先补装原字体；确实不可获取，再显式替换指定家族并实际渲染。未解决的主题继承、缺字和逐字回退不能宣称字体验收通过。当前用户字体库及安装流程见该文档，不因缺字体直接把整套模板换成通用字体。
- 替换后检查同句字体与居中。按新内容对应原有正文和强调片段，保留有意的字体组合，消除无意混杂、缺字回退及错位。确需修正时按 [字体与对齐](references/typography.md) 使用 `scripts/typography.py` 定点处理；不要默认对整页或全稿套用一种角色字体表，也不固定宋体、黑体或行楷组合。选择以模板协调、内容适合和实际好看为准。
- 用户要求首页艺术字、参考图换字或丝绸/金属等材质时，按 [首页艺术字](references/cover-art.md) 选择字形、排布与材质，生成并核对独立透明素材，再用 `scripts/cover_art.py` 显式回填原标题区域。继续保留原模板背景、副标题和装饰；艺术字图片的可移动性不等于逐字可编辑，不默认把普通标题/正文图片化，也不预设颜色。生成工具按环境可用性调用，不默认安装模型。
- 文字放不下：先精简冗余但保留事实；用户允许时可在保持整体构图和可读性的前提下适度调整字号与框大小，再考虑换原页或拆页。不为了塞下内容连续缩字，不堆密集小字，不默认挪动背景装饰。
- 图片换内容、保留原框和效果。普通图片和带图片填充的原生矩形都可直接替换。照片可用裁剪填充与焦点；科研证据图用 `fit: contain` 保住图例和坐标，按图的阅读尺寸选择矩形框或换页。图片替换不能污染其他复用页上的同源图片。
- 装饰按页的需要借用。导入整页或组件前检查画幅、字号、主题、线条和圆角。可适配的原生组件对齐目标稿的样式后实渲，检查与前后页的节奏和视觉一致性。
- 跨模板借文字框、组合或原生表格时，用 [workbench.py import-objects](references/object-import.md) 读入同一份多来源计划。需要从当前主模板和供体库查找整页或组件时，先运行 `python scripts/workbench.py find-assets --query "..." --profile <profile> --target sources/template.pptx --contact-sheet validation/contact-sheet.png` 查看候选预览。优先用 `pages` 找整页，`components` 只列已审阅且结构可复用的组件。`inventory` 仅用于查看原物件。跨稿先传入 `--target`。仅对 `import_status` 为 `style_checked` 的候选按 [本地检索](references/registry.md#快速检索和复用) 补全 `import_hint`，其余参考 `import_note` 在原稿回填或换用整页。导入支持 `"auto_theme_adapt": true`（自动对齐目标主模板主色系与字体并保留明暗层次）及安全等比缩放 `"scale"`（`0.75–1.15`）。按页面用途、尺寸和单元格结构检索，实际看过供体预览后再决定。表格可以回填单元格、改列宽行高和替换旧表。成稿用 PowerPoint 查排版和可编辑性。
- 普通表格和受支持的原生图表可更新数据；不改行列结构。SmartArt、复杂组合图表、链接图片、特殊效果和空文字框的限制见填充接口；不要静默栅格化或擅自重画。
- 标题、正文、关键数字、原生图表、表格、公式、标签、来源和页脚必须保持可编辑。论文原图、真实截图、照片和复杂非文字视觉可以是独立图片；不把整页图片当作正式内容页。
- 不额外加载一整套从零设计/科研流程。公式密集时可使用已有科学工具准备公式，尽量匹配模板；需要新增公式对象时单独验证，不承诺图片公式可编辑。
- 论文、组会、科研与答辩材料使用 [科研模板模式](references/scientific-template.md) 的证据、图表、引用和公式检查；仍以用户模板和原页面为核心，不强制 Nature 风格或更换字体体系。需要高信息密度蓝白科研版式直出（16 页型）、文献精读、图片去白边或导出 Word 答辩讲稿时，配合 [蓝白高密度科研版式](references/research-info-style.md) 与 [文献精读与讲稿导出](references/paper-close-reading.md) 使用。

## 检查与交付

按 [检查规范](references/verification.md) 对比原稿与新稿。结构校验通过、样式指纹通过、PowerPoint 能打开、人工或模型视觉检查通过是不同结论。

只改指定页时，用 `page_design.py verify-revision` 对照这份底稿和交付版，检查保留页和最新点名的文案是否在交付文件中。预览、报告及讲稿必须指向同一版成稿，给用户一个清楚的当前 PPTX 链接，并注明是否需要在 PowerPoint/WPS 切换到新文件。操作见 [检查规范](references/verification.md)。

至少检查文字完整性、数字单位、残留旧内容、溢出、图片裁剪、图表数据和样式漂移。按 [放映字号](references/verification.md#放映字号) 核对实际字号，各类汇报以 20 pt 为默认目标；排版合适时可小幅调整，以实际放映清楚为准。封面、主图、细节证据和视频封面，在成稿中按实际放映大小检查裁后清晰度；记录无法换到更清晰版本的页码。查看实际 PNG；不能只看脚本成功或 JSON 报告。静态导出不等于动画播放测试。

整稿还按 [构图、模板页语义与视觉验收](references/composition-and-review.md) 维护看图确认的页面用途和构图标签，用 page_design.py catalog 接入候选页；最终对照逐页主判断、图文关系、整体模板特征和投影可读性填写绑定渲染的观察报告，再用 page_design.py review 汇总。观察由模型看图完成，脚本不冒充视觉理解。

科研和路演还要对照 `profile-audit.json`、`expected_objects` 和 `design_commitments`：缺证据、缺对象、标题不可辩护、SO WHAT 越界、整页图片化或视觉构图被降级时，不按通过处理。

最终提供可编辑 PPTX 链接、预览链接及简短调整/限制说明。未做的视觉或播放检查必须明确写出。现有工具无法安全编辑时，保留原件，指出具体对象并请求必要的内容或选择，不换成整页图片交差。

## 实现来源

MIT 许可的 slide-master 克隆/分析/表格/图表引擎固定在 `references/upstream.json` 所列提交，许可证保存在 `scripts/vendor/LICENSE.slide-master.txt`。本地适配保留原有备注和切换，不使用上游的强制确认或默认淡入流程。新增 pptx-automizer 0.9.4 可选对象后端，版本与依赖由 package-lock.json 固定。

借鉴 SlideAgent 的“页面结构理解 → 材料内容映射 → 执行后验证”思路，未复制其代码或安装其数据库/模型服务。来源与整合边界记录在 `references/fusion-sources.json`。其余脚本为本 skill 的实现；未复制 Anthropic 专有代码。

科研与路演 profile 参考 ScholarFlow 的原图与证据追溯、PPT-ING 的设计承诺和对象蓝图、CyberPPT 的 SCR 与 SO WHAT、frontend-slides 的讲述/阅读密度、归藏的网格与演讲节拍，以及 ppt-master 的原生对象边界。只吸收规则，不引入外部运行时、模板包或逐页确认流程。
