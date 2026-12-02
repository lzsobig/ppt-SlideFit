# 设计承诺与对象蓝图

用于科研汇报、项目路演，以及任何需要先锁定视觉系统再复用模板的任务。目标是让页面角色、网格、字体层级、预期对象和验收条件在制作前成为可核对合同，而不是制作后凭感觉补解释。

## 先选模板模式

- `provided`：用户给出本次 PPTX。保留母版、版式、主题、字体、字号、配色和原有动画；设计 brief 描述模板的实际约束，不重新定色。
- `library`：从用户指定的本地模板库选一份完整模板。先看原稿和预览，再选完整页；不把不同主题的页面混成一稿。
- `new`：没有可复用模板。必须先形成三个真正不同的视觉方向，再选一个；方向差异要体现在字体、网格、图像策略、材质和信息密度，不只是换颜色。

有用户模板时，模板优先于本 skill 的个人默认值。只有缺字体、字符覆盖不足、页面语义不适配或用户明确要求换风格时，才调整模板。

## `analysis/design-brief.json`

```json
{
  "audience": "成果评审专家与课题组",
  "duration_minutes": 15,
  "template_mode": "provided",
  "density": "talk",
  "palette": {
    "background": "模板原浅色背景",
    "text": "模板原深色正文",
    "accent": "模板原强调色",
    "strategy": "单一强调色只标记结论、异常和关键数字"
  },
  "grid": {
    "columns": 12,
    "gutter": "沿用模板实际间距",
    "safe_margin": "沿用原页左右内容轴与页脚安全区"
  },
  "directions": [],
  "selected_direction": "Template-led",
  "page_roles": ["cover", "question", "method", "result", "conclusion"],
  "type_roles": {
    "display": "封面主标题",
    "heading": "内容页结论标题",
    "body": "正文",
    "emphasis": "关键判断",
    "data": "数字与图表标注",
    "caption": "图注、来源和页脚"
  },
  "layout_families": ["hero", "method", "result", "comparison", "closing"],
  "image_policy": "科研原图和真实截图独立嵌入；生成图只用于非事实概念视觉。",
  "motion_policy": "按语义组克制出现；只在相邻页同一语义对象之间使用 Morph。",
  "motion_profile": "M1-calm-reveal",
  "native_policy": "标题、正文、关键数字、图表、表格、公式和标签保持原生可编辑。"
}
```

`template_mode: new` 时，`directions` 必须恰好三个对象，每个对象包含 `name`、`rationale` 和 `layout_family`；`selected_direction` 必须等于其中一个名称。

## 字体角色

六个角色只用于建立层级，不强制具体字体：

`display / heading / body / emphasis / data / caption`

- 先继承模板实际字体、字重和段落格式。
- 新字体只在模板缺字、覆盖不足或用户明确要求时引入。
- 同一句的无意字体混杂、缺字回退、单字孤行和正文过小都按视觉缺陷处理。
- 表格正文、图表标签和来源不能为了塞内容降到不可读字号；先改写、换页或拆页。

## 页面角色与版式家族

- 科研常用角色：`cover, section, question, context, method, result, mechanism, comparison, limitation, conclusion, references`。
- 路演常用角色：`cover, section, hook, problem, solution, product, evidence, advantage, traction, business-model, roadmap, team, ask, closing`。
- 10 页及以上实际使用 5-7 个版式家族；15 页及以上至少 8 个不同的 `layout_variant`。前者统计页面实际使用的家族，不统计设计合同中未使用的名称。
- 每页 `layout_family` 必须属于 `design.layout_families`；合同中的家族名称必须唯一。这些是结构门禁，名称不同不证明视觉布局真正不同，仍需逐页看图。
- 同一版式家族不连续超过 3 页；相邻页不能只换颜色或图片却保留同一构图。
- 卡片式页面不能成为默认答案。连续卡片墙、无语义装饰线、空环、空胶囊和只为填满空间的形状直接判视觉不合格。

## 每页对象蓝图

`content-brief.json` 的每个科研或路演页面至少记录：

```json
{
  "layout_family": "result",
  "layout_variant": "result-chart-v1",
  "narrative_job": "用主图证明处理组产量提升，并说明适用边界",
  "expected_objects": ["title", "main-chart", "caption", "source", "so-what"],
  "design_commitments": [
    {
      "id": "native-result-chart",
      "statement": "主图保持可编辑图表，不能替换成截图",
      "object_ids": ["main-chart"],
      "acceptance_check": "PowerPoint 中可打开编辑数据，类别和数值与证据 manifest 一致"
    }
  ]
}
```

- `expected_objects` 是制作和渲染验收的对象清单。
- `design_commitments[].object_ids` 必须来自 `expected_objects`。
- 制作后每个承诺都要有实际对象和验收证据；不能把复杂构图降级成普通卡片。
- 高风险页面可另存视觉底板、版式蓝图、坐标映射和合成预览，但不强制所有页面走四文件流程。

## 密度与动效

- `talk`：讲述优先，低密度、大标题、强视觉锚点；每页一个主要判断。
- `reading`：阅读优先，可用高密度网格、表格、注释和证据块；仍不得溢出、碰撞或缩到不可读。
- `M0-static`：静态。
- `M1-calm-reveal`：按阅读顺序克制出现。
- `M2-narrative-continuity`：M1 加同语义原生对象 Morph。
- `M3-video-synced`：M2 加已批准背景视频；默认不生成视频。
- 一个页面最多一个主要动作和一个次要动作。标题、艺术字、正文和图表按语义组出现，不逐字飞入。
- 静态 PNG 只能证明静态排版，不能证明动画播放或 Morph 锚点正确。

## 原生与图片边界

- 标题、正文、关键数字、原生图表、表格、公式、标签、来源和页脚必须可编辑。
- 论文原图、实验图、真实截图、照片、Logo 和复杂非文字视觉可以是独立图片。
- 不把整页截图当作正式内容页；不把 AI 生成图当作数据、引文、论文图或产品事实。
- 图片内部文字不宣称可编辑；只有用户明确接受时才牺牲局部可编辑性。

## 检查顺序

1. `python scripts/profile.py ...` 校验内容、证据和设计合同。
2. 看原稿和候选页预览，确认页面角色与版式语义。
3. 实际填充和渲染，逐页检查对象、字体、文字边界、图注、来源和视觉节奏。
4. 对比设计承诺和 `expected_objects`；缺对象、视觉降级或整页图片化都不能按通过处理。
