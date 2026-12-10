# 样板页先行校准与独立视觉挑刺协议

本指南用于提高多页整稿的**一次成稿命中率**并消除同上下文自审的确认偏误，不删减任何原有门禁或检查项。

## 一、样板页 3 页先行校准（Golden 3-Slide Calibration）

制作 `>= 6` 页的整稿时，禁止一口气填完所有页面再首次渲染。按以下顺序先跑通 3 页样板：

1. **选定 3 个代表页**：
   - 第 1 页：封面页（检验主标题、副标题、背景与艺术字/字体覆盖）；
   - 第 2 页：核心图文/证据页（检验主图宽高比、白边裁剪、右侧或下方定量解读字数密度）；
   - 第 3 页：多栏/流程/对比页（检验卡片槽位绑定、行距、字体层级与留白节奏）。
2. **跑通前置适配与自动微修闭环**：
   - `python scripts/workbench.py preflight sources/template.pptx analysis/golden-plan.json --auto-trim-dir analysis/figs -o analysis/golden-preflight.json`
   - 修正 `preflight` 报出的超字数、竖图进宽框、溯源字样或旧词残留后再 `apply`；
   - `python scripts/workbench.py apply sources/template.pptx analysis/golden-plan.json --preflight -o exports/golden.pptx`
   - `python scripts/workbench.py deliver exports/golden.pptx --template sources/template.pptx --plan analysis/golden-plan.json --aesthetic-gate -o validation/golden`
   - 若出现轻微溢出、宽字距或东亚避头尾问题，运行 `python scripts/workbench.py auto-polish exports/golden.pptx -o exports/golden-polished.pptx --delivery validation/golden/delivery.json --plan analysis/golden-plan.json` 并复渲核对。
3. **锁定模板参数再扩全稿**：
   - 根据这 3 页实渲图确认该模板的实际安全字数密度、最佳字号下限与图文比例，锁定后再批量生成其余页面。

## 二、独立视觉挑刺协议（Fresh-Context Visual Critic）

完成整稿渲染并生成 `validation/delivery/visual-review-tasks.json` 后，**不要在撰写文案和填表 JSON 的同一个长上下文里顺手给每项填 `true`**。应开启一个干净上下文的独立审稿任务（Fresh-Context Critic），按以下输入与规则执行：

### 1. 审稿人只读输入（严禁传入作者自辩说明）
- `validation/delivery/visual-review-tasks.json`（含 `geometry_findings`、`occupancy_warnings`、`audit_warnings` 与 `planned_takeaway`）；
- `validation/delivery/previews/slide-XXX.png`（实际 PowerPoint 渲染图）；
- `validation/original/slide-YYY.png`（对应模板原页参考图）。

### 2. 缺陷优先检查清单（Defect-First）
对每一页按以下 6 项逐一挑刺，任何一项存疑即把对应 `checks` 设为 `false`，并在 `note` 写明具体对象与现象：
1. **文字重叠或溢出**：文本框边缘切字、文字压到装饰线/图片/底部页码；
2. **中部大块空腔或图文失衡**：图框未撑满、大片无意义留白、或“两张大图 + 两行短字”水页；
3. **图片模糊、错切或白边残留**：图例/坐标轴字号过小不可读、裁切掉关键曲线/标注、周围仍有大块纯白冗余边；
4. **违禁字样与占位残留**：画面出现“图片来源 / 拍摄地 / 来源：稿件 §x.x”、`01/04` 装饰前缀、模板旧项目名或第三方校徽；
5. **字体与排版断裂**：中西文混排错位、孤字换行、行首标点、宽字距发散、可变字体加粗发虚；
6. **连续同构图疲劳**：相邻多页机械重复同一图文或卡片版式，且未带来信息结构变化。

### 3. 输出契约
审稿任务直接输出绑定本次 `render_report_sha256`、`plan_sha256` 与 `source_sha256` 的 `observations.json`，交由 `python scripts/workbench.py deliver ... --observations ... --aesthetic-gate` 复验。若未通过，执行层先修再复审，直到通过后再交付给用户。
