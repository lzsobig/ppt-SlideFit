# 构图、模板页语义与视觉验收

本指南借鉴固定版本 ppt-master 的 image-layout-patterns、template-designer 和 visual-review 思路，适配现成原生 PPT。迁移的是表达方式和审阅合同，不搬入 SVG 重建、强制调色或无上限改版。

## 图面检查

对照模板原页，去掉后加的装饰编号、竖分隔符、成排色条和重复转述标题的副文案。清理未传达实际关系的大外框与长回线。图中已有标注时，页上只保留必要的解读。只有正文明确引用分图、期刊有规定或用户指定时才补分图编号。按放映尺寸复看，保证画面中心是证据、对象和关系。

## 图片构图如何用于套模板

先判断本页论证，再在模板里找对应结构，不按内容页统一套卡片：

| pattern | 适用关系 | 选图与模板约束 |
|---|---|---|
| hero-explanation | 一个主要对象加解释 | 选主体清晰的原图，用原页主图片框；解释不能喧宾夺主 |
| overview-detail | 整体与局部证据 | 总览和细节来自同一原图或已核实同一对象；保留局部位置对应 |
| equal-comparison | 前后、对照、方案比较 | 尽量同尺度和视角，不能靠不同裁切夸大差异 |
| image-sequence | 实验步骤、时间过程 | 明确图片与步骤一一对应，不用装饰图片冒充操作记录 |
| evidence-takeaway | 核心证据支撑判断 | 主图、坐标/图例和结论都可读；不把论文图缩到卡片角落 |
| native-process | 关系与步骤 | 优先模板原生箭头、流程对象，不强行配照片 |
| title-led | 封面、章节或一句关键判断 | 允许留白，不用小字填空；艺术字按现有透明素材流程 |
| native-data | 数值、比较、定量关系 | 原生图表或表格；只有原图时如实保留图片属性 |

这是用途词汇，不是自动重画指令。模板只有一张图片框时，不凭空改成九宫格。模板缺少对应结构时先选另一原页、复用同稿组件或拆页。

## 标注真实模板页

先分析模板并实际渲染；看原页后写 `analysis/page-labels.json`：

```json
{
  "source_sha256": "模板实际SHA256",
  "render_report_sha256": "所查看的原稿render-report.json的SHA256",
  "pages": [{
    "slide": 3,
    "pattern": "hero-explanation",
    "purpose": "展示装置照片与实验方法",
    "uses": ["实验方法"],
    "primary_shapes": ["12"],
    "review_note": "看过原页，右侧是主图，左侧两段说明；照片中的主体须居中"
  }]
}
```

```text
python scripts/page_design.py catalog analysis/library.json --previews validation/original --labels analysis/page-labels.json -o analysis/page-catalog.json
python scripts/storyboard.py draft analysis/library.json analysis/content-brief.json analysis/media/assets.json --page-catalog analysis/page-catalog.json -o analysis/storyboard.json
```

科研/路演继续加原有 evidence/design 参数。目录记录全部页面：已看图标注的页带语义，未标注页仍是库存；不能给未看过的页面补一个“已理解”标签。目录绑定原稿、渲染报告及 PNG 哈希；更新模板或预览后重新生成。候选页会带语义提示，完整目录可供模型另选原页；脚本不自动替模型决定哪页最好。

有些背景页与结果页都采用「主图＋解读」。可在页标注里用 `uses` 写清用途，例如「项目背景」「结果解读」，并在逐页内容 brief 用 `page_use` 指定同一用途。容量评估通过的候选中，优先匹配已审阅的用途，再比较构图。

## 尺寸与字号：大体保持，允许适度适配

用户允许局部调整时，可以改变文字/图片/文字框大小或位置，但先保留标题轴、栏目数量、主图关系、品牌区、背景和主要装饰。尺寸改动必须有明确对象和原因、记录前后参数并重新渲染，不默认重设字体或颜色，不改变科研坐标轴与图例的含义。

正文讲不清优先删冗余、提炼主结论、换原页或拆页；缩字只是适配最后几行的手段。不能把大段材料压成密密麻麻的小字。字号下限还需结合画幅、听众、投影和原模板视觉判断，不把一个数字当作可读性证明。

使用 [typography.py 的比例缩放](typography.md) 可保留混合字体和字号比例，默认单次 85%-110%。按 [放映字号](verification.md#放映字号) 以 20 pt 作为选页和试排目标。整页构图协调时可微调字号，缩放和自动微修后均以实际放映画面复核文字是否读得清。

`layout.py` 仍只负责坐标、对齐与换行，保持已有保真审计口径；尺寸/字号另用 typography 阶段记录。组内 box 为局部坐标，涉及图片裁切、连接线、动画和复杂组合时先核对依赖，不自动挪动背景。

## 验收重点从“没有爆框”扩展到“表达成立”

看最终整稿联系表，再看各页实际 PNG，逐页记录：

- focus_matches_plan：视觉最突出的对象是否就是计划中的主证据/判断。
- image_text_relationship：图片、解释和图注是否对应；没有图的页，其原生关系是否明确。
- readable_at_projection：标题、正文、图表标签按实际展示距离能否辨认。
- template_identity_preserved：整体仍像用户提供的模板，允许的局部调整是否合适。
- no_tiny_body_text：没有为了塞材料把正文、结论或标签缩成小字。
- evidence_complete：科研图的坐标、图例、单位和面板是否完整；非证据页检查没有冒充事实的素材。用户自带的实拍现场照、案例配图与本人图表，画面默认一律不标注“图片来源 / 拍摄地 / 文件出处”（溯源留后台清单或备注；仅引用他人已发表文献图表或用户明确要求时才标出处）。
- no_unintended_overlap：按最终 PowerPoint 渲染查看文字、图注、图片、表格、边框和图形有无非预期遮挡。查到可疑对象时用对象 ID 和实际坐标定位，修改后重新渲染。

正文要按实际渲染记录版式组和信息密度，按**充要性（能进一页就进一页）**判定 `density`：
- `low`（充分性不足）：单页只有单个孤立要点、纯两张大图配极短图注、或大面积留白而缺乏定量差值/口径/结论解读 → 必须与同论点前后页合并、换用高承载复合原页，或补足量化对照与机制结论。
- `overloaded`（必要性不足/过载）：堆砌冗余套话、标题正文重复复述，或为塞材料把正文/图注压成小字 → 删掉无增量表述、改用结构化要点或把次要推导移到附录。
- `appropriate`（充要平衡）：证据链闭环（主图/数据 + 关键差值与口径 + 机制或边界同屏可读），且无冗余废话、投屏清晰。

同构图使用同一个 `layout_group`。整稿同一正文构图最多出现两页，隔页和跨章节都累计。确需对齐比较时可复用坐标尺度、图例或局部组件。低密度的左右双图仍需合页、换构图或补足证据解释。封面、章节、结束及附录页不计入。

科研正文通常让关键原图、数据表或实际界面占据主要空间。正文解读应解释图中的差值、对应关系或工程含义。定量定义和公式与相关图像、实验步骤或结果安排在同页，展开推导可留给需要推导本身的正文或附录。界面截图裁去无关导航和留白，保留可辨认的操作对象与状态，按实际步骤选取少量关键画面。套原 PPTX 时优先复用原稿已有的整块图文结构和可编辑元素。同一组分析可放在原有连续文字区内，使用主标题、行间距与少量关键词突出差异。若新加的等尺寸卡片反复切断证据和解读，应回到原页重新组织。

`page_design.py geometry final.pptx --previews validation/final -o validation/geometry.json` 使用已经与原生页面坐标对齐的 PowerPoint 实际文字和图框坐标，列出重叠候选、对象 ID、尺寸及 PowerPoint 的溢出提示。坐标不可靠的组合对象单独列出并查实图。模板为了对照、图中标注或边框叠加而产生的有意交叠由逐页观察确认。

### 页眉页脚避让与局部试排

几何报告将页边缘有明确填充或描边的通栏细横线（含扁圆角矩形）作为保护对象。文字与横线重叠或相距不足 5 pt 时列出页号、文字 ID、横线 ID 和间距，并阻止该稿通过视觉验收。学校标志、栏间装饰、复杂组、原生表格内部和图内文字仍需看图核对。对于选定的普通原生文字框，可生成至多 18 pt 的纵向微调计划。移位会加重图文遮挡或涉及动画、连接线时，重新选择框位并人工复查：

```text
python scripts/page_design.py guide-plan draft.pptx --previews validation/draft --slide 10 --text-id 901 --guide-id 47 -o analysis/guide-move.json
python scripts/typography.py draft.pptx analysis/guide-move.json -o exports/adjusted.pptx
python scripts/render_powerpoint.py exports/adjusted.pptx -o validation/adjusted
python scripts/page_design.py text-fit --slide 10 --text-id 901 --candidate draft.pptx validation/draft --candidate exports/adjusted.pptx validation/adjusted -o validation/text-fit.json
```

对标题或正文过挤的页，按保留原版位置与字号的优先级列出候选，分别渲染，再用 `text-fit` 以同一页号和对象 ID 比较可用宽高、压线与重叠。优先缩短长标题、调整留白或选容量更大的原页，再考虑受控缩放。换页时重新绑定对象并检查完整页面。素材图优先保留完整坐标、图例和标注，用原图框试排并查看投屏大小。量化结果和实图的检查一起决定最终采用哪版。

这些结论由看图的模型或人工填写，脚本只校验覆盖和绑定。不能批量把 true 写满来代替看图。每份 observations 必须绑定最终 PPT、storyboard 和当前渲染报告哈希：

```json
{
  "source_sha256": "最终PPT的SHA256",
  "storyboard_sha256": "storyboard文件SHA256",
  "render_report_sha256": "render-report.json的SHA256",
  "pages": [{
    "slide": 1,
    "planned_takeaway": "与storyboard该页takeaway一致",
    "note": "记录实际看到的主次、图文关系和可读性依据",
    "page_kind": "content",
    "layout_group": "双图并排对照",
    "density": "appropriate",
    "two_half_images": true,
    "checks": {
      "focus_matches_plan": true,
      "image_text_relationship": true,
      "readable_at_projection": true,
      "template_identity_preserved": true,
      "no_tiny_body_text": true,
      "evidence_complete": true,
      "no_unintended_overlap": true
    }
  }]
}
```

```text
python scripts/page_design.py review exports/final.pptx --previews validation/final --storyboard analysis/storyboard.json --observations validation/visual-observations.json -o validation/visual-acceptance.json
```

漏页、重复页、过期渲染或不完整观察会拒绝；任一检查为 false，验收不通过。每次改文字、字号、图片或位置后重渲染并重新观察，最多沿原有流程修两轮。仍未解决时报告具体页和原因。该报告不证明动画播放，也不是脚本自动识别像素后的客观评分。

`page_kind` 可填 `cover`、`section`、`content`、`closing` 或 `appendix`。正文填 `density` 为 `low`、`appropriate` 或 `overloaded`，并标明是否左右各占约半页且以两张独立图片为主。
## 信息密度与投影检查

`audit-deck` 的 `picture_box_underfilled` / `low_canvas_occupancy` 是静态预警。`deliver` 用哈希匹配的 PowerPoint PNG 核对 `ink_ratio`、`content_bbox_ratio`、连续空白带（含中部水平空腔 `interior_horizontal_gap`），以及候选图框的局部像素。`whitespace_candidates` 是待看页和位置，不当作证据缺失的定论；封面、目录、章节和致谢不应用正文阈值。科研任务可加 `--strict-whitespace`，拦截错配图框及实渲空白；静态正文面积不足仍只提示。**严禁靠底边新增孤立句子拉大包围盒过检**，也不要为了消除预警加装饰或删掉定量证据；每次实渲后必须目视确认无文字叠压、无中部大空腔、且版式/母版层无第三方高校校徽残留。

宽屏处理上下双子图分两类：同一结论的「左图右解读」页优先用 `--restack-horizontal` 合成「顶部单图例 + 左右并排宽图」，直接填满原宽图框并保住右侧双卡片；两图各自独立对比时才用 `--split-panels` 分成左右半宽（上图下文）。两者均保留子图标签、坐标、单位和图例。不存在安全分割谷底时用窄竖框，图约占 35%–40%、解读约 60%。套用用户模板，不因检测或拆图切换成蓝白母版。

先在缩略图看全稿节奏，再在实际放映画面逐页看字和证据。一页承担一个主判断，可以同时呈现必要的过程、数字、原图、比较和解释。相邻页问的是同一问题时先试合。合并后主图的坐标、图例和标注仍需可读。

- 用实际使用的论据写 `content_units`，用 `contribution` 写这一页让听众多知道了什么。一张图里的尺度、对照和关键解释足以承担内容时可以保留整页。只写图名或同义复述要合并或补证据读法。
- 全稿复看重复的实质构图。图文左右翻转、换色或换照片仍属于同一类，用相同的 `visual_family`。参考优秀原页的重点分布，把有明确作用的小组件移过来。
- PowerPoint 报告记录实际读取的字号。高 540 pt 的普通宽屏从 16 pt 开始筛正文小字，其他画幅按高度换算。细脚注可以小些，事实、主指标和图注要在实际画面读清楚。包含小字的科研原图按投影画面检查，字号字段无法反映位图内的文字。
- 常见返工点包括主图被文字挤小、段落溢出、旧模板项目名残留、卡片过多、数字在多页不同口径、坐标和图例被裁以及装饰挡住对象。到最终版再按页号和对象 ID 回查。

### 科研结果页对照

有同稿旧版时，选一个核心结果任务做实际 PowerPoint 对照。保持同一论点、数据、图件和展示尺寸，分别记录主图的可见尺寸、图例和坐标单位、关键数字及其评测口径、结果文字的实际字号，以及图和结论能否顺着读完。双图共用图例时，图例放在两图之间或正上方，能直接对应各条曲线。正文保留支撑判断的数字和必要解释，读图细节可放在对应面板下方。先改构图或合并支撑同一结论的薄页，再考虑缩字。

用户认可的左图右解读页可直接作为试排基线。先保留同模板原生主图框、标题和解读组件，再按新内容决定保留几组解读。共用坐标或图例的子图并排比较，右栏按证据作用分组，例如主要结果与独立复验，或机制解释与适用边界。右栏用小标题和少量数字强调建立层级。底栏只有在承接本页的工程判断或限制时才保留。方法页、证据对照页、结尾页各按自己的讲述任务选原页。

放映核对按「标题的判断 → 图上定位 → 数字与试验口径 → 实际含义」读一遍。每一组数字都要能在本页找到来源位置。图中直接读数与来自其他试验或数据切分的结果，应紧邻标明各自指标及样本口径。新版若把坐标或图例缩小、把解释推成底边孤句、留下空导航，或让结尾文字叠压，就按具体页判为退化，修正后再用 PowerPoint 复看。检查整稿导航时核对标签、顺序、当前栏高亮，以及版式和母版的继承对象。

验收记录分别写出当前渲染证明的结果、仍待盲评的判断和可复现的页号。原生对象回归使用工程夹具，投影可读性与信息密度使用真实任务的实际画面。
