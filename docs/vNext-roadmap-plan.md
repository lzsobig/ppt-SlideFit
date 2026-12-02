# `ppt-slidefit` vNext 迭代规划文档

> **文档状态**：最终规划基线（Final Roadmap Baseline）
> **适用基线**：已融合 `slide-master`、`pptx-automizer 0.9.4`、`ScholarFlow` / `PPT-ING` / `CyberPPT` / `ppt-master` 语义规则与 `page_design.py` 视觉验收契约之后的新一轮工程化与质量审计升级。

---

## 一、文档定位与核心边界约束

### 1.1 问题缘起

`ppt-slidefit` 在科研汇报与比赛答辩场景中已经建立了“原生模板对象复用 + SHA256 证据链 + PowerPoint 真机渲染验收”的强工程壁垒。但在实际支撑一套 **18 页、170MB+ 大体积多轮精修 PPT（中文模板 + 50MB 赛会上传约束）** 时，仍暴露出两类突出短板：

1. **效率与交付痛点**：
   - 国内模板大量采用“带圆角/倒影/阴影的矩形形状填充图片（`p:sp` + `a:blipFill`）”，无法走现有 `fill-plan.json` 的 `image_edits`；
   - 局部微调 1–3 页时，全量 COM 渲染与 PDF 导出耗时过长；
   - 多轮精修每轮新建独立工程并复制 170MB 原稿，导致目录体积爆炸；
   - 换图/删页后缺乏按需媒体垃圾回收（`gc`）与 `<50MB` 可编辑瘦身导出。
2. **质量与全球一致性缺口（对照 AI PPT 7 层面问题与 SlideAudit 缺陷体系）**：
   - 缺少渲染前中文折行高度与同页碰撞预警；
   - 缺少基于 OOXML 确定性规则的全稿跨页锚点漂移、字号层级分裂、硬编码杂色、低清 DPI（`<120 DPI`）与图片拉伸变形审计。

### 1.2 不可违背的工程边界

1. **100% 向后兼容**：现有 CLI（`analyze` / `apply` / `validate` / `doctor` / `render_powerpoint.py` / `layout.py` / `page_design.py` / `storyboard.py` / `registry.py`）与既有 JSON schema 全部保持兼容，原有调用无需修改即可继续运行。
2. **模板原生可编辑优先**：不引入 SVG 重建路线、不引入外置生图/模型推理运行时或第三方云服务，不默认覆盖用户的模板字体、配色、母版与装饰。
3. **按需显式触发**：媒体 GC（`gc`）、`<50MB` 压缩导出（`export`）、单工程多修订工作流（`workspace`）与全稿深度审计（`audit-deck`）均为按需显式调用的子命令，不强行侵入常规 `apply`。
4. **预警不误杀**：静态排版预检与设计一致性审计在 `validate()` 中仅以非阻塞 `warnings` 形式提示，绝不改变原有 `errors` 与 `passed` 布尔门禁。
5. **诚实声明可编辑性**：如用户因比赛现场无字体环境而显式指定 `--mode rasterized-4k` 导出纯图应急版，旁路 `.audit.json` 必须显式标注 `"editable": false`，严禁伪装为可编辑交付件。

---

## 二、7 层面问题与开源资料吸收对账

结合社区实践与学术基准（EMNLP 2025 **PPTAgent** 的 Content/Design/Coherence 三维评价、**SlideAudit** 2400 页 27 类缺陷体系、**Anthropic 官方 PPTX Skill** 溢出与修复规范、**MiniMax PPT Generator Pitfalls** 常见陷阱清单，以及 **Assertion–Evidence 论断—证据**结构），以下梳理 `ppt-slidefit` 现有能力与本轮 vNext 补齐项：

| 层面 | 对应 AI PPT 典型缺陷 | `ppt-slidefit` 现有覆盖（已实现） | 本轮 vNext 补齐方案 |
| :--- | :--- | :--- | :--- |
| **01 叙事逻辑** | 有信息无观点；堆砌流水账；无证据支撑 | `profile.py` 强制 `research`/`roadshow` 行动标题、SO WHAT、SCR 叙事与证据 ID；`storyboard.py` 强制逐页结论 | **M5 (`deck_audit.py`)**：汇总全稿演讲备注（`notes`）字数，按 320 字/分估算总口播时长并与 `--target-minutes` 比对 |
| **02 AI 式审美** | 滥用三/四/六宫格卡片；图标抢空间；连续同版式 | `page_design.py review` 已有 8 类构图语义、`layout_group` **连续 ≥3 页同版式拒收**、禁止等尺寸卡片切碎证据 | **M5 (`deck_audit.py`)**：增加单页卡片密度与连续同构型结构提示（静态 `info/warning` 辅助人工 `observations`） |
| **03 排版与空间** | 文本溢出遮挡页脚/底栏；局部对齐抖动；跨页基准不统一 | `layout.py`（组坐标对齐与换行检查）；`page_design.py geometry`（COM 实测边界 + `GUIDE_CLEARANCE_PT=5` 压线保护 + `text-fit`） | **M5 (`preflight` 规则)**：① 渲染前中英文折行高度与同页下方碰撞预警；② **跨页锚点漂移检测**（主标题/页眉/页码相对中位数偏移） |
| **04 字体与配色** | 同级标题多字号；为塞字不断缩字；随机用色失去语义 | `fonts.py`（字体安装/缺字/子集预检）；`typography.py`（85%–110% 受控缩放与 24/18/12pt 审慎下限） | **M5 (`deck_audit.py`)**：① **全稿字号层级分裂统计**；② **非主题硬编码 `a:srgbClr` 杂色分布审计** |
| **05 图表与素材** | 图片拉伸变形；低清糊图；假造实验数据；模板照片填充不兼容 | `media_assets.py`（SHA256 去重与联系表）；`profile.py`（禁 `redrawn: true` 冒充原图）；原生图表/表格受控编辑 | **M1 (`blipFill` 形状换图)** 完整支持 `p:spPr/a:blipFill` 与 `contain/cover/stretch`；**M5** 自动计算有效 DPI（`<120` 预警）与无裁切拉伸畸变（`>8%` 预警） |
| **06 全局一致性** | 单页精致但整套像拼接而成 | `contact-sheet.png` 全局缩略图人工复核 | **M5** 用跨页锚点、字号离散度、色板分布量化指标配合 `contact-sheet.png`，实现“量化信号 + 看图复核”双闭环 |
| **07 工程与交付** | 局部改稿慢；原稿拷贝体积爆炸；孤儿媒体超 50MB；残留占位符 | 原生可编辑导出、`save_package` 原子写入、`readback` 文本/图片/占位符回读 | **M2** `--slides`/`--from-plan` 定点渲染；**M3** 按需 `gc` 与 `<50MB` `export`；**M4** `workspace` 单工程多修订与零删除 `archive` |

---

## 三、总体架构与模块依赖

```mermaid
flowchart TD
    subgraph A["主线 A · 编辑保真与交付工程"]
        M1["M1: p:sp a:blipFill 形状换图<br/>workbench.py + native_review.py"]
        M2["M2: 定点渲染与前后对比<br/>render_powerpoint.py + page_design.py + layout.py"]
        M3["M3: 按需媒体 GC 与 <50MB 导出<br/>media_gc.py + workbench.py"]
        M4["M4: 单工程多修订工作流<br/>workspace.py + workbench.py"]
    end

    subgraph B["主线 B · SlideAudit 风格确定性审查"]
        M5["M5: 全稿静态预检与设计审计<br/>deck_audit.py + workbench.py"]
    end

    M1 --> M2
    M2 --> M4
    M3 --> M4
    M1 --> M5
    M4 --> M6["M6: 文档同步 + test_vnext_features.py + install_skill.ps1"]
    M5 --> M6
```

---

## 四、分模块详细技术设计

### 模块 1（M1）：形状内图片填充（`p:sp` + `a:blipFill`）一等支持

#### 1.1 设计目标
让 `fill-plan.json` 的 `image_edits` 统一支持常规图片对象 `p:pic` 与带图片填充的形状对象 `p:sp`（例如带圆角、边框、阴影或倒影的矩形框），替换图片后完整保留原形状的所有视觉效果，且默认通过等比自适应防止图片拉伸。

#### 1.2 接口与 Schema 扩展
`fill-plan.json` 中 `slides[].image_edits[]` 保持向后兼容并新增可选参数：

```json
{
  "shape_id": "18",
  "path": "../sources/agent-arch.png",
  "fit": "contain",
  "pad_color": "#FFFFFF",
  "crop_center": [0.5, 0.5],
  "image_sha256": "可选：规划时记录的源图哈希"
}
```

- `fit` 合法取值：`cover`（默认，保持旧行为）、`contain`（等比留白/透明填充居中放入）、`stretch`（显式允许拉伸铺满）。
- `pad_color`（可选，仅 `fit="contain"` 生效）：支持 `"transparent"` 或 6 位十六进制颜色（如 `"#FFFFFF"`）。`p:pic` 未传时默认 `"transparent"`；`p:sp` 若原图无透明需求且未传，默认 `"transparent"`（或在规划中显式指定 `"#FFFFFF"` 以匹配白底图表）。

#### 1.3 具体代码改造

1. **`[MODIFY] scripts/workbench.py`**
   - 新增辅助函数 `blip_fill_node(node)`：
     - 当 `node` 为 `p:pic` 时返回 `node.find(f'{{{P}}}blipFill')`；
     - 当 `node` 为 `p:sp` 时返回 `node.find(f'{{{P}}}spPr/{{{A}}}blipFill')`；
     - 其他情况返回 `None`。
   - **`analyze(path)`**：
     - 将 `'image': bool(node.xpath('./p:blipFill/a:blip', namespaces=NS))` 扩展为同时检查 `blip_fill_node(node)` 是否含 `a:blip`；
     - 新增 `'image_fill_kind': 'pic' if ... else ('shape_fill' if ... else None)`，使规划阶段一眼识别该对象属于形状填充图。
   - **`replace_image(data, part, root, edit, plan_dir)`**：
     - 统一通过 `blip_fill_node(node)` 查找 `fill` 与 `a:blip`；
     - 保持严格安全拒绝边界：
       - 若存在 `r:link` 外链、`a:extLst`（SVG 替代表达）、`a:tile`（平铺纹理填充）、动图 GIF/WebP 或不可解码 EMF/WMF，一律抛出确定性 `ValueError`；
     - 当 `fit == 'stretch'` 时，按目标图像素或参考尺寸直接缩放至目标框比例；
     - 当 `fit == 'contain'` 时调用扩展后的 `contain_picture(node, source, pad_color=...)`；
     - 替换只写入新媒体并更新 `a:blip/@r:embed`（以及 `contain` 时清理 `srcRect`/`fillRect` 属性），**不改动** `p:spPr/a:prstGeom`、`p:spPr/a:effectLst`（倒影/投影/柔化边缘）及 `p:spPr/a:ln`（描边）。
   - **`contain_picture(node, image, pad_color=None)`**：
     - 兼容 `./p:blipFill` 与 `./p:spPr/a:blipFill`；
     - 若原 `a:blipFill` 含 `a:srcRect` 但无 `a:stretch` 且属于 `p:spPr/a:blipFill`，允许在更新时补写或保持标准 `a:stretch/a:fillRect`；
     - 允许 `prstGeom/@prst` 为 `'rect'` 或 `'roundRect'`（继续拒绝 `custGeom` 与非均匀缩放 `grpSp`）。
   - **`fingerprint(node, image_ids=False, contain_ids=())` 与 `apply()`**：
     - `fingerprint()` 对 `contain_ids` 同步清理 `./p:spPr/a:blipFill/a:srcRect | ./p:spPr/a:blipFill/a:stretch/a:fillRect`；
     - `apply()` 中 `contains_replaced_image` 判定同时纳入组合内 `p:sp` 的 `@id` 集合（`.//p:sp/p:nvSpPr/p:cNvPr/@id`）。

2. **`[MODIFY] scripts/native_review.py`**
   - **`picture_bytes(data, part, node)`**：兼容 `./p:blipFill/a:blip/@r:embed` 与 `./p:spPr/a:blipFill/a:blip/@r:embed`；
   - **`planned_errors(...)`**：`crop_signature(node)` 的 `boxes` XPath 同步包含 `./p:spPr/a:blipFill/a:srcRect | ./p:spPr/a:blipFill/a:stretch/a:fillRect`，确保 `readback` 对 `p:sp` 换图完成同等级别回读核验。

---

### 模块 2（M2）：定点渲染（`--slides` / `--from-plan` / `--compare-dir`）与验收门禁衔接

#### 2.1 设计目标
多轮精修经常只改动 1–3 页，此时按秒级只渲染改动页并生成“修改前 vs 修改后”左右对比图，同时在报告元数据上与“终稿全量验收”严格隔离。

#### 2.2 CLI 与报告契约

```powershell
# 按显式页码或区间定点渲染
python scripts/render_powerpoint.py exports/r02.pptx -o validation/r02 --slides 9,10,17

# 根据 fill-plan.json 自动推断改动页并生成前后对比图
python scripts/render_powerpoint.py exports/r02.pptx -o validation/r02 --from-plan analysis/r02-plan.json --compare-dir validation/r01
```

- **`[MODIFY] scripts/render_powerpoint.py`**
  - 新增参数解析函数 `parse_slide_selection(spec, max_slides)`：支持 `9,10,17` 与 `9-11` 混合语法，校验越界页码。
  - 新增 `--from-plan <path>`：读取 `fill-plan.json`，收集存在任意非空 `replacements` / `image_edits` / `borrow_objects` / `table_edits` / `chart_edits` / `notes` 的**输出页序号**；若 `fill-plan` 改变了源页面顺序（`[s['source_slide'] for s in slides] != [1..N]`）或未指定有效编辑页，自动回退为全量渲染并记录原因。
  - 新增 `--skip-pdf`：局部渲染时默认不触发 `deck.SaveAs(..., 32)` 导出全稿 PDF（全量渲染时保持默认导出）。
  - 新增 `--compare-dir <prev_dir>`：对每个本次渲染的 `slide-XXX.png`，若 `<prev_dir>/slide-XXX.png` 存在且尺寸一致（或等高缩放对齐），左右拼接生成 `diff-slide-XXX.png` 并标注 `Before | After` 标题条。
  - 联系表 `contact-sheet.png` 在局部渲染时仅包含本次渲染页，避免缺失页占位误导。
  - `render-report.json` 新增字段：
    ```json
    {
      "render_scope": "partial",
      "rendered_slides": [9, 10, 17],
      "compare_images": {
        "9": "diff-slide-009.png"
      }
    }
    ```
    （全量渲染时 `"render_scope": "full"`，与旧报告完全兼容；旧版缺失 `render_scope` 且 `len(slide_images) == slides` 视为 `"full"`）。

- **`[MODIFY] scripts/page_design.py` & `scripts/layout.py`**
  - **`page_design.py review`**：强制要求 `render-report.json` 的 `render_scope`（缺省按全量图像数兼容）必须为 `"full"`，若为 `"partial"` 直接报错拒绝通过终稿视觉验收；
  - **`layout.py check`**：允许 `render_scope == "partial"`，但核对本次检查涉及的所有页号均出现在 `rendered_slides` 中。

---

### 模块 3（M3）：按需媒体垃圾回收（`gc`）与 `<50MB` 交付导出（`export`）

#### 3.1 设计目标
保持常规 `apply` 流程轻量纯粹；仅当用户明确提出“清理冗余体积”或“赛会/平台限制 50MB 以内提交”时，显式运行独立子命令。

#### 3.2 新增模块与命令

- **`[NEW] scripts/media_gc.py`**
  1. **`gc_package(src_pptx, dst_pptx, *, overwrite=False)`**：
     - 参考并扩展 `native_review.prune()` 的关系图遍历，覆盖全部部件根：`ppt/_rels/.rels`、`ppt/presentation.xml` 关联部件、全部 `ppt/slides/_rels/*`、`slideLayouts/_rels/*`、`slideMasters/_rels/*`、`notesSlides/_rels/*`、`notesMasters/_rels/*`、`charts/_rels/*`、`diagrams/_rels/*`、`theme/_rels/*`、`embeddings/*`；
     - 收集所有仍被引用的内部目标集合 `reachable`；
     - 删除未在 `reachable` 中的孤儿 `ppt/media/*`、孤儿 `ppt/embeddings/*` 等非核心残留，并同步清理 `[Content_Types].xml` 中失效的 `<Override>`；
     - 输出 JSON 审计：`{"bytes_before": ..., "bytes_after": ..., "bytes_saved": ..., "removed_parts": [...]}`。
  2. **`export_delivery(src_pptx, dst_pptx, *, max_mb=50.0, mode="editable", target_dpi=220, min_dpi=130)`**：
     - **模式 1：`mode="editable"`（默认）**
       1. 先执行 `gc_package` 到内存包，检查包体积是否已 `<= max_mb`；
       2. 若仍超出：扫描全稿所有被实际引用的位图及其在幻灯片上的物理展示尺寸（EMU → 英寸），计算有效 DPI 与字节占比，按**体积降序**分级优化：
          - 阶段 A：像素尺寸远超展示所需 DPI（`> target_dpi`）的图片，使用 `Image.Resampling.LANCZOS` 重采样至 `target_dpi`（透明 PNG 保持 RGBA PNG，非透明大 PNG/BMP 转 `quality=90` JPEG 并同步更新 `.rels` 目标扩展名与 `[Content_Types].xml`）；
          - 阶段 B：若仍超 `max_mb`，逐档下调至 `180 DPI / quality=84` → `min_dpi (130 DPI) / quality=76`；
       3. 全程**不触碰**任何文字框、原生图表、表格、形状几何或动画 XML，保持 100% 可编辑；
       4. 若已触及画质底线仍超出 `max_mb`，在输出报告中明确提示 `limit_not_met` 与剩余最大图片清单，不擅自破坏文字或降级为整页图片。
     - **模式 2：`mode="rasterized-4k"`（显式应急）**
       - 仅当用户在无字体/跨设备防错位场景**显式**传入 `--mode rasterized-4k` 时启用；
       - 通过 PowerPoint COM 逐页导出 3840×2160（或自适应高质量 JPEG）图像并写入标准 16:9 PPTX，生成 `.audit.json` 明确写入 `"editable": false, "delivery_mode": "rasterized-4k", "warning": "All slides flattened to images; not editable"`。

- **`[MODIFY] scripts/workbench.py`**
  - 注册两个按需子命令：
    - `workbench.py gc <input.pptx> -o <output.pptx>`
    - `workbench.py export <input.pptx> -o <output.pptx> --max-mb 50 [--mode editable|rasterized-4k] [--dpi 220]`
  - 保持原子写入与不覆盖源文件的保护契约。

---

### 模块 4（M4）：单工程多修订工作流（`workspace init | revise | publish | archive`）

#### 4.1 设计目标
把“同一份大体积 PPT 的 5–6 轮反复迭代”收拢进单个 `_slidefit_work/` 工程内：基准原稿只存一份，每一轮修订只产生轻量增量目录，交付根目录只保留最终成果与一键归档目录。

#### 4.2 目录结构与状态契约

```text
交付根目录/
├── 职业发展展示_终稿.pptx      <-- 仅在 publish 后出现
├── 职业生涯发展答辩稿.docx
└── _slidefit_work/                                <-- 单工程目录
    ├── workspace.json                             <-- schema: ppt-slidefit-workspace.v1
    ├── sources/
    │   └── base.pptx                              <-- 仅存一份基准原稿（不再每轮复制）
    ├── analysis/
    │   └── library.json
    └── revisions/
        ├── r01/
        │   ├── fill-plan.json
        │   ├── output.pptx
        │   ├── output.audit.json
        │   └── validation/                        <-- 局部或全量渲染截图
        └── r02/
            ├── fill-plan.json
            ├── output.pptx
            ├── output.audit.json
            └── validation/                        <-- 含 diff-slide-*.png 前后对比
```

#### 4.3 具体实现（`[NEW] scripts/workspace.py` + `[MODIFY] scripts/workbench.py`）

- **`init <template.pptx> --dir <_slidefit_work>`**：
  - 校验工程目录不存在或为空，拷贝唯一基准原稿到 `sources/base.pptx`，执行 `analyze`（若本地注册表已有同 SHA256 缓存则直接复用），写入 `workspace.json`。
- **`revise <work_dir> <fill-plan.json> [--from base|rXX] [--render]`**：
  - 读取 `workspace.json`，按顺序分配 `r01`、`r02`...；
  - 若 `fill-plan.json` 的 `source_sha256` 与选定父版本（默认 `active_revision` 或 `base`）一致，直接基于父版 PPTX 执行 `workbench.apply()`（不额外复制一份 `sources/`）；
  - 传入 `--render` 时自动调用 `render_powerpoint.render()`（带 `--from-plan` 仅渲染改动页，并将上一轮渲染目录传入 `--compare-dir`）；
  - 成功后更新 `workspace.json` 的 `active_revision` 与 `revisions[]`。
- **`publish <work_dir> -o <final.pptx> [--rev rXX] [--gc] [--max-mb 50]`**：
  - 从指定修订版（默认 `active_revision`）独占原子发布到目标交付路径；
  - 若传入 `--gc` 或 `--max-mb`，发布管道串联 `media_gc.gc_package` / `media_gc.export_delivery`；
  - 同步输出带修订溯源信息的发布审计 JSON。
- **`archive <root_dir> --keep <name1> <name2> ... [--archive-dir _过程归档]`**：
  - 在任意根目录执行零删除整理：自动识别 `_slidefit_*` 工程目录（分类入 `SlideFit工程目录/`）、未在 `--keep` 列表中的历史 `.pptx/.pdf/.tmp`（入 `历史PPT版本/`）、历史 `.docx`（入 `历史答辩稿版本/`）、过程 `.png/.jpg/.audit.json`（入 `过程截图与审计/`）；
  - 逐项 `try/except PermissionError` 安全移动，若某历史文件正被 WPS/PowerPoint 打开锁定，记录 `skipped` 列表而不中断其余文件整理。

---

### 模块 5（M5）：SlideAudit 风格全稿静态预检与设计审计（`deck_audit.py`）

#### 5.1 设计目标
在调用 PowerPoint COM 之前或交付收口之前，通过纯 XML + 图像头解析完成对常见 AI 设计缺陷的确定性扫描；既接入 `validate()` 提供零阻塞提前预警，又提供独立 `audit-deck` 命令输出对齐 QA Checklist 的审查报告。

#### 5.2 检查规则集（`[NEW] scripts/deck_audit.py`）

1. **排版与空间检查（渲染前静态估算）**
   - `potential_text_overflow`：
     - 读取顶层及常见容器文本框的 `a:xfrm`（`cx, cy`）、`a:bodyPr` 内边距（缺省上下 `45720` EMU / 左右 `91440` EMU）、各 `a:p` 字体大小 `sz`（回退 `defRPr` 或 `1800` = 18pt 保守估算）及行距 `a:lnSpc`（`spcPct` 或 `spcPts`）；
     - 统计每段字数，按**东亚全角字符 `1.0em`、拉丁/数字/空格 `0.55em`** 计算单行容纳字数与折行数，得到估算总高 `est_h_pt`；
     - 若 `est_h_pt > avail_h_pt * 1.08`，发出 `warning`。
   - `potential_sibling_overlap`：
     - 若估算文本底边 `y_pt + est_h_pt` 越过同页下方另一可见形状（排除装饰背景底层大矩形）的 `top_pt`，且两者 X 轴区间重叠超过 `10pt`，发出 `warning`。

2. **全局一致性审计（跨页与全稿级）**
   - `anchor_drift`：
     - 识别各内容页顶部区域的标题/导航主文本框，计算 `x, y` 坐标中位数，超过 `12pt` 偏差的页面发出 `warning`（封面与末页不参与）。
   - `font_size_fragmentation`：
     - 统计全稿内容页非脚注文本出现的离散 `sz` 字号种类；若离散字号超过 8 种或出现 `<10pt` 的非角标/页码微小正文，提示检查字号层级。
   - `excessive_srgb_colors`：
     - 统计单页与全稿硬编码 `<a:srgbClr>` 种类数（排除主题色 `a:schemeClr` 与常见黑白灰），单页硬编码杂色 `>=6` 种时发出 `warning`（提示语义用色失控风险）。

3. **图片与素材保真审计**
   - 统一遍历全稿全部 `p:pic`（`./p:blipFill`）与 `p:sp`（`./p:spPr/a:blipFill`）：
     - `low_resolution_image`：用底图像素尺寸 ÷ 显示框物理英寸尺寸计算有效 `dpi_x, dpi_y`；若 `min(dpi_x, dpi_y) < 120`（非小图标 `>=1.5 in` 的内容图），发出 `warning`；
     - `aspect_ratio_distortion`：若未设置有效 `a:srcRect` 裁切框，而底图宽高比 `img_w / img_h` 与显示框宽高比 `box_cx / box_cy` 相对偏差 `> 8%`，发出 `warning`（精准捕获无裁切拉伸变形，这也是 M1 需要 `contain/cover` 的直接原因）。

4. **叙事与交付核对**
   - `stale_placeholder_text`：扫描常见未替换占位符正则（`点击此处添加|Lorem ipsum|待补充|TODO|FIXME|XXX`）；
   - `speaker_notes_pacing`（可选 `--target-minutes`）：读取所有 `notesSlides/*.xml` 文本总字数，按 `300–350 字/分` 估算口播时长，超出目标限时 `15%` 以上时提示精简讲稿或拆减赘余。

5. **CLI 接入与 `validate()` 集成（`[MODIFY] scripts/workbench.py`）**
   - `validate(path)`：保留现有全部 XML/关系/ID 结构校验不变，附加 `"warnings": preflight_warnings(path)` 字段（`errors` 与 `passed` 语义不变）；
   - 新增独立命令：`workbench.py audit-deck <input.pptx> -o <audit.json> [--markdown <checklist.md>] [--target-minutes 5]`，输出结构化 JSON 与对照 4 大类 QA Checklist（内容与逻辑 / 视觉与排版 / 图片与图表 / 工程与交付）的 Markdown 自检清单；
   - `install_health()`：将 `media_gc.py`、`workspace.py`、`deck_audit.py` 纳入必需受管脚本核查清单。

---

### 模块 6（M6）：文档同步、全量测试与安装验收

#### 6.1 文档更新范围
- `[MODIFY] SKILL.md`：更新第 5/6 节关于 `p:sp (a:blipFill)` 换图、局部精修用 `--slides`/`--from-plan`、按需 `gc`/`export`、`workspace` 工作流与 `audit-deck` 的工作指引。
- `[MODIFY] references/fill-plan.md`：补充 `p:spPr/a:blipFill`、`fit: "stretch"`、`pad_color` 说明与限制边界（仍禁止 `a:tile` 平铺、外链、SVG 替代表达）。
- `[MODIFY] references/verification.md`：补充 `render_scope: "partial"` vs `"full"` 验收分工、`validate().warnings` 非阻塞解释与 `audit-deck` 4 类 QA 清单说明。
- `[MODIFY] references/fusion-sources.json`：登记对 SlideAudit 缺陷维度、Anthropic 溢出优先原则及 MiniMax Pitfalls 检查点的规则借鉴记录（注明 `code_copied: false, runtime_installed: false`）。
- `[MODIFY] CHANGELOG.md`：补充 vNext 变更日志。

#### 6.2 新增与回归测试（`[NEW] tests/test_vnext_features.py`）
覆盖 M1–M5 的完整正反例自动化测试：
1. **M1 测试**：构造含圆角 `roundRect` + `a:effectLst` 倒影的 `p:sp (a:blipFill)` 模板页，验证 `analyze()` 识别 `shape_fill`、`contain`/`cover`/`stretch` 换图保留倒影与圆角、`fingerprint` 与 `readback` 通过；反例测试外链 `r:link`、`a:tile`、`custGeom` 明确报错拒绝。
2. **M2 测试**：验证 `render_powerpoint.py` 的 `--slides` 区间解析、`--from-plan` 改动页推断、`--compare-dir` 前后拼图生成、`render_scope="partial"` 输出，以及 `page_design.py review` 拒绝 `partial` 报告而 `layout.py check` 允许 `partial`。
3. **M3 测试**：往 PPTX 注入孤儿 `ppt/media/orphan.png` 与超高分辨率大图，验证 `gc_package` 无损清除孤儿图，验证 `export_delivery(..., max_mb=...)` 在 `mode="editable"` 下保留全部文本/图表可编辑的同时压低体积。
4. **M4 测试**：验证 `workspace init -> revise(r01) -> revise(r02) -> publish -> archive` 全流程、基准原稿不重复拷贝、以及零删除归档分类准确性。
5. **M5 测试**：构造超长中文溢出框、下方遮挡框、`<120 DPI` 低清图、无裁切拉伸 30% 图、偏移 >15pt 标题与占位符文字，验证 `deck_audit.py` 精确检出每类问题且 `validate()['passed']` 仍为 `True`。

---

## 五、QA Checklist 自动化 vs 人工看图分工矩阵

| 检查大类 | 检查条目 | 检查归属 |
| :--- | :--- | :--- |
| **内容与逻辑** | 目标观众、演讲时长、整套叙事与论断—证据结构 | 人工 + `profile.py` + `storyboard.py` + `deck_audit` 时长估算 |
| **内容与逻辑** | 无重复/空话、数据政策可追溯 | 人工 + `profile.py` 证据 ID 与哈希校验 |
| **视觉与排版** | 无溢出、无遮挡、无压线 | `deck_audit` 静态预检 + `render_powerpoint` COM 实测 + `page_design geometry` + 看图 |
| **视觉与排版** | 统一网格/锚点、同级字号一致、主次层级与色彩克制 | `deck_audit`（锚点漂移/字号分裂/sRGB 杂色）+ `page_design review` + 看图 |
| **视觉与排版** | 不滥用圆角卡片/图标、投影清晰可读 | `page_design review`（连续同版式拒收 + 可读性观察）+ `typography.py` |
| **图片与图表** | 不拉伸变形、无低清糊图 | **M1**（`contain`/`cover` 从源头防拉伸）+ **M5**（DPI 与宽高比变形扫描） |
| **图片与图表** | 图表数值与原数据一致、无虚构实验结果、注明来源 | `workbench` 图表工作簿同步校验 + `profile.py` 原图哈希 + 人工核对 |
| **工程与交付** | 保持可编辑、无模板占位符残留、软件正常打开 | `workbench.py apply/validate/readback` + `deck_audit` 占位符扫描 + COM 打开 |
| **工程与交付** | 逐页/定点渲染检查、修复后复核、全局缩略图检查 | `render_powerpoint.py`（`--from-plan` / 全量 / `--compare-dir`）+ `contact-sheet.png` |
| **工程与交付** | 清洁目录与体积达标（`<50MB` 按需交付） | **M3**（`gc` / `export`）+ **M4**（`workspace publish` / `archive`） |

---

## 六、分阶段实施顺序与验收标准

### 6.1 推荐实施节奏（逐模块交付、逐模块跑通单测）
1. **阶段 1（核心痛点立竿见影）**：`M1`（`blipFill` 形状换图）→ `M2`（定点渲染）→ 跑通 M1/M2 单测。
2. **阶段 2（工程体积与目录治理）**：`M3`（按需 `gc` / `export`）→ `M4`（`workspace` 多修订与归档）→ 跑通 M3/M4 单测。
3. **阶段 3（全稿确定性审查与闭环）**：`M5`（`deck_audit.py`）→ `M6`（文档更新、`tests/test_vnext_features.py`、全量回归与安装同步）。

### 6.2 最终验收执行清单

```powershell
# 1. 从仓库根目录运行单测及核心填充回归
python -m unittest discover -s tests
python tests/test_workbench.py --output .work/workbench-regression

# 2. 同步本机 Codex skill 并校验安装清单
$skillPath = Join-Path $HOME ".codex/skills/ppt-slidefit"
powershell -ExecutionPolicy Bypass -File scripts/install_skill.ps1 -Destination $skillPath
python scripts/workbench.py doctor --against-install $skillPath
```

> **实稿验收**：将授权使用的已有成稿复制到被 Git 忽略的 .work 目录内，使用副本验证。
> 1. 用原生 `fill-plan.json` 直接对第 9 页 `矩形 18` 执行 `fit="contain"` 换图并调用 `--from-plan` 单页渲染，确认倒影与白底留白无损保留；
> 2. 执行 `workbench.py gc` 与 `workbench.py export --max-mb 50`，确认输出可编辑版本 `<50MB` 且 PowerPoint 正常打开；
> 3. 执行 `workbench.py audit-deck` 检查 4 大类 QA Checklist 输出与 `validate()` 非阻塞 `warnings` 准确性。
