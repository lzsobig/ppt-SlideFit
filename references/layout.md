# 对象定位与版式关系

用于填充后标题堆叠、栏目错配、组内位置错误、居中不生效、文字溢出，或加入艺术字/组件后需要核对阅读顺序的任务。仍优先原页面；没有看过模板并确认区域关系时，只分析库存，不自动布局。

## 页面坐标与归属

`layout.py analyze` 输出每个对象的 ID、父子路径、层级、局部框、页面框及限制。组的子坐标由 `chOff/chExt` 定义，不能把组内 `off` 直接当页面坐标；脚本使用有理数组合平移与缩放，再反算局部位置。普通占位符若本地没有 `xfrm`，会按 `idx/type` 从版式再向母版解析继承坐标，并在实际平移时写入同尺寸的本地 `xfrm`，不改字体、字号、文字或外框尺寸。无法唯一匹配、旋转、翻转或无效几何只标限制，不自动修复。图表/表格框可作为保护对象，首版不重排其内部内容。

```text
python scripts/render_powerpoint.py sources/template.pptx -o validation/template
python scripts/layout.py analyze sources/template.pptx --previews validation/template --focus top -o analysis/layout-baseline.json
```

`--previews` 必须是该完整文件哈希与画幅对应的实际渲染目录。`--focus top` 只标注顶层对象，适合先找区域和容器；需要看组内文字/图片时改用 `--focus all`，或用 `--ids 20,21,22` 只标注已筛选的 ID。命令同时输出 `review_candidates` 清单，位置有效且无变换限制的对象才进入候选。看图后标注“区域—槽位—内容”，例如四栏分别有图片区、标题胶囊和正文，不按对象遍历顺序推断对应关系。

## 标注与绑定

基线取原模板或已经人工修好版式的模板，不用当前错位稿作为位置基线。区域标注绑定基线完整 SHA256，`review_note` 记录实际看图判断。示例 ID 必须改为实际 ID：

```json
{
  "source_sha256": "原模板SHA256",
  "review_note": "已查看原页，四个胶囊分别属于四个阶段，正文在各自下方",
  "slides": [{
    "slide": 1,
    "regions": [{
      "id": "stage-1",
      "anchor_shape_id": "20",
      "slots": [
        {"id": "stage-1-title", "role": "title", "anchor_shape_id": "21", "content_shape_id": "22", "placement": "center", "align": "ctr", "valign": "ctr", "wrap": true},
        {"id": "stage-1-body", "role": "body", "content_shape_id": "23", "placement": "baseline", "wrap": true}
      ]
    }],
    "protected_shape_ids": ["2", "3"],
    "allowed_overlap_pairs": []
  }]
}
```

- 区域 `anchor_shape_id` 是原稿中覆盖该栏的原生框或简单组；槽位 `anchor_shape_id` 是标题胶囊、图片框等容器，省略时取原内容框。
- `content_shape_id` 是基线内容对象。`baseline` 沿用其位置；`center` 将当前对象等比不变的原框置于容器中央，不改变宽高。当前对象放不进原容器时明确失败。
- `role` 支持 `title/body/image/component`。标题默认水平、垂直居中并自然换行；正文默认保留原对齐，仅启用原宽度换行。图片、组合默认只平移；组合内部文字要对齐时显式绑定子文字，不能同时绑定父组和子对象。
- 每槽默认必填，可设 `required: false`。可选空槽不分配内容；剩余旧文字仍须复核。一个槽只能对应一个内容对象，同一对象不得重复占用。
- `protected_shape_ids` 使用当前填充页的稳定对象 ID，包含不能被内容覆盖的校徽、肖像、页脚等。保护对象边界不明时不自动修复。背景或装饰与内容本来重叠时，在 `allowed_overlap_pairs` 逐对记录真实对象 ID；不能无差别放行所有重叠。
- 普通完整页克隆通常保留原 ID；借入组件、艺术字新增对象必须以实际输出 ID 重新绑定，不能假定 ID 没变。

填充后的内容绑定单独保存，绑定当前稿哈希，允许输出页顺序与模板不同：

```json
{
  "source_sha256": "当前填充稿SHA256",
  "slides": [{
    "slide": 1,
    "template_slide": 1,
    "assignments": [
      {"slot_id": "stage-1-title", "shape_id": "22"},
      {"slot_id": "stage-1-body", "shape_id": "23"}
    ]
  }]
}
```

四栏要分别标四个区域和对应槽位，逐个确认内容语义。未知对象保留在分析库存；不能凭空生成文字或机械把几个标签切分成阶段名。漏绑定、错类型、空必填文字、过期输入、重复占用、未知 ID 均在执行前拒绝。

## 编译、检查与受控修复

```text
python scripts/layout.py plan exports/filled.pptx analysis/layout-baseline.json analysis/regions.json analysis/layout-bindings.json -o analysis/layout-plan.json
python scripts/layout.py check exports/filled.pptx analysis/layout-plan.json -o validation/layout-before.json
python scripts/layout.py apply exports/filled.pptx analysis/layout-plan.json -o exports/layout-fixed-v1.pptx
python scripts/render_powerpoint.py exports/layout-fixed-v1.pptx -o validation/layout-fixed-v1
python scripts/layout.py check exports/layout-fixed-v1.pptx analysis/layout-plan.json --previews validation/layout-fixed-v1 -o validation/layout-after-v1.json
```

计划固定基线、标注、绑定、当前稿及上一轮审计的哈希。执行时重新编译核对，拒绝手工篡改坐标来绕过约束。输出与 `.layout.json` 审计均不覆盖已有文件；同一文件的修复最多两轮。第二轮用新的绑定文件与计划路径，输入第一轮输出，并保留其旁附审计。超过两轮报告遗留问题，不通过改名或删审计重置轮数。

修改范围仅为对象平移、段落对齐及居中缩进、文本框水平/垂直锚定与自然换行；不改宽高、字号、字体、文字、富文本 runs、段落数量、图片、颜色、主题及层级。组内移动由页面目标反算局部坐标；组合优先整体平移。原生填充器及旧计划仍保持兼容，没有新标注就不启用自动定位。

`spAutoFit` 和 `normAutofit` 不会被删除或改写；它们允许平移/对齐，但计划会写入 `spAutoFit_preserved_review_text_bounds` 或 `normAutofit_preserved_review_renderer_font_scale` 警告，最终必须用实际渲染核对文字边界和字体缩放。普通入场、强调或退出动画允许保留，计划记录 `object_animation_preserved`；运动路径（`animMotion`）目标、其祖先/后代、连接线引用和 `mc:AlternateContent` 仍会明确拒绝。字段和超链接可以随文本框平移，但会留下警告，不能声称内容已重新校对。不要删除这些依赖或清空字体来绕过拒绝。继承几何或原框不足时回到原生编辑流程、精简内容、换合适原页或拆页，不能擅自缩字或扩大框。

单独使用 `typography.py` 修对齐时已不强制填写 font；本阶段优先用 layout 入口，避免对整框重新指定字体。

用户已允许适度调整大小时，不再把“不缩字”当作全流程禁令：layout 本身仍保持宽高和字号，尺寸/字号适配另用 [typography](typography.md) 和 [构图与视觉验收](composition-and-review.md) 记录，保持模板整体构图与可读性。

## 检查结果如何读

- `geometry_passed`：已绑定对象的框是否归属正确、位置一致、无异常相交；不等于排版完整通过。
- `layout_passed`：只有实际渲染且所需文字测量可用、无检查问题及待核对的疏密/未归属文字时才是 true。无渲染时为 null，缺失/过期测量不能按通过处理。`warnings` 不自动阻断几何修复，但自动适配、普通动画、字段、超链接和继承占位符警告必须在视觉复核中逐项处理。合法静态文字应显式列入保护对象；其有意重叠单独标注，不能把遗留旧标签当成已检查。
- 逐项检查计划要求的对齐、锚定、缩进与换行是否已执行，不仅判断文字是否还在框里。
- PowerPoint 报告保存对象路径、原始坐标、文字实际边界及可用空间。COM 框与 OOXML 页面框核对后，才把文字边界用于页面判断；组坐标未核实时要求人工复查。整组绑定会检查其子文字，不丢弃子对象溢出。
- 标题文字中心检查是启发式：容差为 2pt 与相应框尺寸 2.5% 中较大者，用于容纳字体侧承与测量误差；不是光学居中的保证。字号、字体缺失另按字体流程处理。
- `density_warnings` 提醒正文占用明显不均，`unassigned_text_review` 列出未归属文字，帮助发现落在栏外的“分阶段”等旧标签。它们不触发自动删字或改写，必须在视觉复核中说明处理结果。
- `visual_review` 始终待模型或人工看实际图。整体看阅读顺序与留白，再放大问题区域；不能用结构、边界数值或零问题报告代替视觉判断。

首版不自动修改语义或完成任意复杂模板的重排。WPS 可辅助导出和视觉对照，但没有 PowerPoint 对象文字测量时，不能声称通过同等自动容量检查。

## 艺术字与组件的连接

艺术字回填后，从 `.art.json` 取新增图片 ID。基线仍用原标题所在模板：将其设为 `role: image`，`content_shape_id/anchor_shape_id` 指向原来的标题容器，`placement: center`，当前绑定指向新增图片 ID。图片只平移，保留回填阶段的比例和宽高；把校徽、副标题、作者栏列为保护对象，检查遮挡。图片里的字形、透明边缘和笔画完整性仍须看图。

同稿借入组件同样绑定实际新 ID；原页自身的框不合适时应重新选择组件，不自动缩放组件或挪开原装饰。

## 验证依据

`tests/test_layout.py` 用合成四栏页复现标题堆叠，覆盖嵌套组坐标与反算、字体保留、漏绑/重绑/过期输入、保护表格、普通动画保留与运动路径拒绝、自动适配文字平移、版式/母版占位符继承、缺失测量、子文字溢出及两轮限制。测试中的模拟渲染用于验证检查分支，不代表真实视觉通过；交付另需 PowerPoint/WPS 实际导出。

坐标与测量参考：[Microsoft DrawingML TransformGroup](https://learn.microsoft.com/en-us/dotnet/api/documentformat.openxml.drawing.transformgroup)、[PowerPoint TextRange2.BoundLeft](https://learn.microsoft.com/en-us/office/vba/api/powerpoint.textrange2.boundleft)。使用现有 OOXML 与 Pillow 依赖，没有引入新绘图引擎或布局模型服务。
