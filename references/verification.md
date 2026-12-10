# 保真与质量检查

## 统一交付门禁

```text
python scripts/workbench.py apply sources/template.pptx analysis/fill-plan.json -o exports/filled.pptx
python scripts/workbench.py deliver exports/filled.pptx --template sources/template.pptx --plan analysis/fill-plan.json -o validation/delivery
```

第一次检查核对来源、对象保真、计划内容和旧占位符，并实际用 PowerPoint 渲染。对照 `visual-review-tasks.json` 打开每张 PNG。复制任务文件，逐页填写 `planned_takeaway` 对应的画面观察 `note`、`page_kind`、内容页的 `layout_group`、`density` 和 `two_half_images`，以及 `required_checks` 所列的布尔项 `checks`。有几何提示的页说明实际观察，并记录 `geometry_reviewed: true`。保留文件顶部的哈希，用 `--observations` 重跑同一命令。整稿按实质正文构图累计，同一构图最多两页，跨章节也累计。

- 交付通过需要结构、内容、对象保真、PowerPoint 渲染和逐页视觉观察全部通过。`--stale-term` 可重复传递须清除的内容。`--check-only` 只用已有证据，`--previews` 指定匹配成稿的现有渲染。
- 科研整稿还要传 `--research-observations`。已编译 storyboard 内的材料合同自动读取，也可显式给 `--brief`、`--design`、`--evidence`。填充计划的每张曲线、子图或共用图例绑定其实际使用资产的证据 ID 和哈希。图边、图例、坐标单位和投影尺寸的记录方式见 [科研成稿绑定验收](#科研成稿绑定验收)。
- 5 页及以上的整稿还要为每张正文记录 `contribution`、至少两项具体的 `content_units` 和推荐列表中的 `visual_family`。主图的读法和由它支持的解释可以是两项内容。低于 20 pt 的正文候选会提示 `below_projection_text_target`。按放映尺寸核实，在 `small_text_review` 写明对象和处理结果，读得清可以保留。
- `--slides 5,8` 用于普通快速替换、局部试排或组件调入。要求覆盖计划中的所有改动。reflow 会按原生编辑重放并逐部件核对，导入计划核对供体、目标、组件文字与适用的样式证据。
- `delivery.json` 给出失败阶段、定位及按对象列出的原生操作能力。独立图片可替换，原生图表及其内嵌数据簿单独记录。实际视觉记录和修复后成稿的哈希需一致。静态快照只支持放映画面检查。

## 结构检查

apply 自动检查来源哈希、源页存在性、表格/图表能力、原对象结构与样式指纹，并输出 filled.audit.json。validate 检查 XML 可解析性、内部 relationship 目标和 shape ID 冲突，不等于完整 OOXML XSD 校验或 Office 无需修复证明。

不允许源文件覆盖；同一输出名已存在时应使用版本文件名。审计中的 styles_preserved 表示原对象的结构和样式属性通过检查，不表示文字长度、图片主体或事实正确。

从源码更新 skill 后先运行 `python scripts/workbench.py doctor`，确认 `skill_install.ok`、`skill_install.missing` 为空且 `.install-manifest.json` 校验通过。缺文件或哈希不一致时用 `scripts/install_skill.ps1` 重新同步，不能把旧安装副本的运行结果当成当前实现。

## Profile 内容与证据检查

科研和路演任务先运行：

```text
python scripts/profile.py analysis/content-brief.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json -o analysis/profile-audit.json
```

- errors 非空时停止，不进入选页或填充。
- `research` 的结果图表和表格必须有证据 ID；`roadshow` 的 evidence/traction 页必须有证据 ID 和 SO WHAT。
- evidence manifest 的资产必须存在、SHA256 匹配、裁切有效；科研原图 `redrawn` 必须为 false。
- figure 资产必须记录非空图号；图片类资产缺少显式 `redrawn` 会拒绝。页面家族在设计合同中声明，家族和变体数量作为节奏提示。看图确认布局安排有助于讲述。
- `design-brief.json` 必须锁定页面角色、网格、色板、字体角色、版式家族、图片政策、动效 profile 和原生可编辑政策。
- 每个科研/路演页面必须有 action title、layout family、layout variant、narrative job、expected objects 和 design commitments。
- `profile-audit.json` 通过只证明合同和资产一致，不证明论文图完整、标题科学、视觉语义正确或渲染无溢出。

## 实际 PowerPoint 检查

render_powerpoint.py 使用独立 COM 实例、禁用宏、临时副本和只读打开，导出每页 PNG、contact-sheet.png、preview.pdf 和 render-report.json，不保存或关闭用户已打开的其他演示文稿。

检查步骤：

1. 看原稿和填充稿的联系表，检查整体风格与页面选择。
2. 逐页查看实际图片，检查标题、强调文字、段落、标点、数字单位、图片主体和裁剪、原模板中的旧姓名/日期/图注/占位符。封面、主图、细节证据和视频封面按[放映清晰度](media-sourcing.md#放映清晰度)核对。对实际模糊或难辨认的图，先换原图或调整版式，变更后复看。
3. 检查 render-report 的可能溢出；脚本使用 PowerPoint 实际文字边界但仍是启发式。超出页面的装饰可能本来如此，需对照原稿，不能一律挪动。
4. 长文字优先改写冗余或拆分到复用页，再跑 apply 和渲染；不得通过关闭溢出检查交付。
5. 合并模板后的图表/主题和复杂公式需要重点复核。静态图片无法验证对象动画播放、视频、交互超链接；实际播放过才写“播放验证通过”。
6. 对照 `expected_objects` 和 `design_commitments` 检查对象是否真实存在。主要文字、关键数字、图表、表格、标签、来源和页脚被整页图片化时，不按通过处理。
7. 科研原图与 evidence manifest 对照页码、图号、面板、坐标、图例、单位、误差条和比例尺；路演证据与 SO WHAT 对照，不能超出材料支持范围。

定位排版专项见 [对象定位与版式关系](layout.md)：先确认区域/槽位归属，再用 `layout.py` 检查并受控修复。PowerPoint 报告附 `object_metrics`；文字边界不可获取、组坐标未核实或槽位未绑定均不能视为自动验收通过。标题堆叠、错栏、未生效的居中和子对象溢出须检查；背景装饰的有意重叠按显式标注保留。两轮后仍有问题就报告未解决，不自动缩字或挪装饰。

### 放映字号

课程、日常和科研汇报的正文、小标题、关键数字和必须读到的原生图表文字，统一以 20 pt 为默认目标，按这个目标选原页和图框。页面构图已经协调时，可小幅调整个别字号，依据 PowerPoint 实际放映画面判断是否清楚。文字仍拥挤或难读时，精简文案、换宽一些的原生版式、给主图腾空间或拆页，再重新渲染。当次指定的字号要求优先。页码等辅助文字及嵌在原图里的坐标、图例按实际放映尺寸检查可辨性，必要图例读不清时优先放大原图或换图框。

交付前根据语义确认哪些对象承担上述阅读任务，对照 `render-report.json` 的 `object_metrics.font_runs` 核查实际字号，检查的是含文字的具体字号，结合对应 PNG 看实际显示。测不到的对象在 PowerPoint 实际打开核对字号和放映效果，原图内的文字在整页渲染中核对。记录小字页及修正结果，供下一次复验。

`spAutoFit`、`normAutofit`、普通对象动画、字段、超链接和继承占位符的警告不等于通过；几何修复后仍须看实际 PNG。运动路径、连接线和无法唯一解析的占位符不能自动移动。

同稿组合后还须核对：目标原页对象保持、组内原相对布局与强调正确、子 ID 唯一、图片关系及 ContentType 完整、平移后的遮挡与阅读顺序。目录的裁图是上下文预览，最终输出实际渲染才是组合效果证据。新预览报告绑定实际渲染副本、画幅和每张 PNG 的哈希；源稿变化或 PNG 被替换后重新导出，不复用过期视觉结论。

无 PowerPoint 时可用可用的 LibreOffice + Poppler 生成辅助预览，并注明替代渲染器与动画/公式限制；没有可用渲染器时只能报告结构验证，不能声称视觉验收完成。

## 测试脚本

`python scripts/run_tests.py --output <新的验证目录>` 依次运行 unittest 和五组行为回归，将每组结果写入日志。`--unit-only` 只执行 unittest。完整回归需要可选注册库和对象暂存依赖。

`python tests/test_profile.py --output <独立验证目录>` 检查科研与路演 profile、证据哈希、裁切、原图重绘拒绝、SO WHAT、SCR、页面角色、设计承诺、预期对象和设计 brief。该测试只验证合同结构，不证明实际论文图完整或渲染通过。

`python tests/test_registry.py --output <独立验证目录>` 检查完整缓存去重、不重复解析、原稿移动、双进程入库和计划禁止覆盖发布，以及标准参数 schema、必填/静态槽、富文本空片段、真实来源变体、组内换图隔离和旧清单迁移。拒绝过期/篡改注册、损坏缓存、计划改动、图片内容变化和未知参数；生成合成稿仍需实际渲染。

`python tests/test_fonts.py` 用程序生成的合成字体检查家族、缺字、资源/已安装区分及复杂脚本告警；使用 mock 覆盖 Windows 安装成功、幂等、注册失败回滚、回滚中途失败和并发文件保护，不修改真实系统字体。实际补装后仍须在新渲染实例中检查字形。

`python tests/test_layout.py` 用合成四栏页复现标题堆叠，覆盖嵌套组坐标与反算、字体保留、漏绑/重绑/过期输入、保护表格、普通动画保留与运动路径拒绝、自动适配文字平移、版式/母版占位符继承、缺失测量、子文字溢出及两轮限制。测试中的模拟渲染用于验证检查分支，不代表真实视觉通过；交付另需 PowerPoint/WPS 实际导出。

`python tests/test_components.py --output <独立验证目录>` 检查同稿语义标注检索、图片哈希绑定的上下文图集、原生组合/空 run/强调/图片 ContentType 恢复、显式平移、子 ID 和原页保真；覆盖动画子对象、越界、过期图片与请求的拒绝。生成的合成稿仍需通过 PowerPoint/WPS 静态导出并实际查看。

`python tests/test_workbench.py --output <独立验证目录>` 生成不含用户数据的中文/英文模板与示例，验证富文本、图片隔离、重复页、表格、图表、切换、动画、对象借用、跨模板依赖与拒绝不安全编辑。依赖 python-pptx 仅用于构造测试输入，不用于实际模板保存。

`python tests/test_fusion.py --output <另一个独立验证目录>` 检查新对象后端：跨模板标签颜色、组合富文本与图片、未修改目标部件的字节一致性、来源文件哈希、动画对象与不同主题的拒绝，以及带来源的本次模板优先版式推荐。该测试需要可选 Node 后端已安装。之后用实际 PowerPoint 打开并渲染 imported.pptx，检查借入对象和原有页面。

## 局部试排与整稿复验

```text
python scripts/render_powerpoint.py exports/r02.pptx -o validation/r02 --slides 4,8-9 --compare-dir validation/r01
python scripts/render_powerpoint.py exports/r02.pptx -o validation/r02-plan --from-plan analysis/r02.json
python scripts/workbench.py audit-deck exports/r02.pptx -o validation/deck-audit.json --markdown validation/deck-audit.md
```

`--from-plan` 核对原生 `apply` 回执的成稿与计划哈希。重排、删页、重复页、没有识别到改动或缺少有效回执时回退全量。局部回执列出真实输出页码和截图哈希，默认跳过 PDF，可用于对应页的 `geometry`、`guide-plan`、`text-fit` 或覆盖所需页的 `layout.py check`。终稿 `page_design.py review` 需要全量渲染。旧版全量回执仍按原截图哈希验收。

`validate` 追加非阻塞的文本、遮挡和占位词预警。`audit-deck` 再检查跨页标题偏移、字号、颜色、同位置重复卡片、稀疏双图、有效 DPI 和拉伸，可用 `--target-minutes` 粗估备注时长。静态估算会受真实字体、动画、复杂占位继承、自动适配和图像裁切影响。视同找问题的线索，逐页看 PowerPoint 图验证实际观感。

重点先看预警对应页和对象。文字压线时，按实际渲染比较精炼文字、调整原框和小幅调字号三个方案，核对边缘间距。有用的图放大到评委能看清，公式与解释该公式的证据放在同一页。发现连续使用相同构图时，按流程、对照、结果或案例重新匹配原生版式。把确实解释同一论点的低密度相邻页合并，再复验整稿节奏。

## 局部改稿的交付核对

先记录本轮指定底稿路径、SHA256 和允许修改的页。为底稿和成稿生成同一渲染器的全量预览，可复用哈希一致的既有全量预览。用下列命令比较其余页的像素，并核对本轮承诺写入的原生文字。

```text
python scripts/page_design.py verify-revision base.pptx final.pptx --before validation/base --after validation/final --changed-slide 9 --expect-text 9 "自动巡检 Agent" -o validation/revision.json
```

增删或重排时用 `--page-map map.json`。JSON 数组按输出页排列，保留页填写基稿页号，批准修改或新增页填写 `null`。例如 `[1, null, null, 3]` 表示拆改原第 2 页后，原第 3 页移到新第 4 页。映射须与本轮批准范围核对。

报告列出异常页及有差异的像素范围，也会报告承诺文字缺失。被标记为改动的页继续看实际截图。原生文字核对和静态像素比较分别有各自的适用范围，图片中的字、动画播放及修改页的信息表达须单独检查。交付前打开准备给用户的那份 PPTX，核对最后一次修改。若讲稿一起交付，核对页号、身份、数字与成稿一致。


## 局部原生试排

在现稿增加导语、重新安排结论或放大原图时，先写清每个修改页回答的问题、主证据和接前启后的句子。先用讲述顺序决定信息摆放，再在计划里绑定现有对象。结论和两个支撑案例可一起讲；轴或图例读不清时优先给图留空间。

```json
{
  "schema": "ppt-slidefit-reflow.v1",
  "source_sha256": "<基稿 SHA256>",
  "pages": [{
    "slide": 5,
    "narrative": {"in": "接上页的句子", "talk": "本页讲述", "out": "引向下一页", "source": "论据出处"},
    "placements": [
      {"shape_id": 174, "box": [69, 109, 820, 30], "text": "可编辑的导语"},
      {"shape_id": 164, "box": [50, 148, 533, 348], "fit": "contain"}
    ]
  }]
}
```

框值是相对整页左上角的点数，顺序为 x、y、宽、高。文本沿用原 run 格式与字号。可用 `node_texts` 明确富文本分段。普通图片居中按原框比例完整放入新框，原有素材、裁切和效果保持原样。原稿已裁掉的区域需另行换图。组内、旋转、翻转、连接或带动画的对象需要专门检查。

```text
python scripts/reflow.py base.pptx analysis/reflow.json -o exports/trial.pptx --preview-dir validation/trial
```

可用同一基稿和计划输出到另一新路径复演。增加预览参数时，PowerPoint 只渲染计划页，输出原稿与候选并排截图及几何报告。在实际画面检查压线、图例、阅读顺序和信息密度。局部候选通过后，若作为正式交付稿再做整稿验收。计划的讲述字段供人核对连贯性，不会写进演示文稿备注。

## 科研成稿绑定验收

定稿后按最终页号同步 content brief 的标题、讲述要点和证据引用。如果一同交付 PDF，用同次 PowerPoint 渲染输出的 PDF。保留修订历史在工作目录，交付入口指向本次验收的 PPTX 和 PDF。

先逐页查看 PowerPoint 全量预览，再写观察 JSON。根对象记录 `source_sha256`、`render_report_sha256`、`content_brief_sha256`、`evidence_manifest_sha256` 和 `design_brief_sha256`。按输出顺序给出 `pages`。每页填写 `slide`、标题对象 `title_shape_id` 和 `figures`。例如：

```json
{"slide": 6, "title_shape_id": "2", "figures": [
  {"evidence_id": "fig5", "picture_ids": ["30", "31", "32"],
   "checks": {"edges": "pass", "legend": "pass", "axes_and_units": "pass", "readable_at_display_size": "pass"},
   "note": "放映尺寸下两幅子图的四边、样本量轴、误差百分比和共用图例均能读清。"}
]}
```

图片证据逐项填写对象；无图片证据的页面用空数组。图例或坐标轴不适用时用 `not_applicable` 并在备注说明原因。检查未通过时先修稿，再重做受影响的观察。讲述要点填写在对应 brief 的 `narrative`。

```text
python scripts/page_design.py verify-delivery final.pptx --previews validation/final --brief analysis/content-brief.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json --observations validation/observations.json --pdf validation/final/preview.pdf -o validation/delivery.json
```

命令重新运行科研 profile 校验，逐页对照原生标题，核对图片对象存在、观察覆盖及输入哈希。未提供 PDF 时省略参数。旧渲染报告若没有 PDF 哈希，重新导出并复核。切换成稿、修改 brief 或替换预览后重新检查并记录观察。脚本只能核对观察记录及其版本，图表可读性、科学表述和叙事连贯度仍需实际审阅。


## 可见对象与主题显式化

填充计划的每页可用 `retained_images`、`retained_data_objects` 指明对象 ID 和保留理由，用 `remove_shapes` 显式删除多余对象。科研结果图片编辑携带 evidence_id、asset_sha256 和 image_sha256，核对报告列出对象的组内路径。旧计划缺少声明时，请检查 needs_review。导出的文件或渲染发生变化后重新核验视觉观察。

跨模板导入在 explicit_native 条目上可用 `materialize_styles: true`，并指定 `latin_font` 和 `ea_font`。在供体的临时副本解析颜色映射，保留颜色变换的顺序，再应用 fill_colors。复杂继承、动画和占位符继续走整页复用。验收时核对渲染、文字可编辑性、供体与目标文件哈希。
