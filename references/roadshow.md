# 项目路演：SCR 与行动标题

用于创赛路演、融资路演、项目答辩、合作洽谈和 demo day。核心不是把材料做成卡片，而是让听众在有限时间内理解问题、相信方案、看到证据，并知道下一步要什么。

## SCR 叙事

路演 brief 必须有：

- `situation`：听众已经接受、需要被明确说出的稳定背景。
- `complication`：正在变化、造成损失或需要决策的冲突。
- `resolution`：由项目证据支持的选择、路径和行动。

SCR 不是三个装饰标题。每一页都要回答“上一页留下什么问题”和“下一页为什么出现”。

```json
{
  "profile": "roadshow",
  "narrative": {
    "situation": "山区农户需要提高收入，但不能继续扩大高成本投入",
    "complication": "单点技术有效，却缺少把生产、证据和需求连起来的村级系统",
    "resolution": "用全息自然农法组织生产，以可追溯结果连接合作方和稳定需求"
  },
  "required_roles": ["problem", "solution", "evidence", "ask"],
  "messages": []
}
```

## 页面角色

允许：

`cover, section, hook, problem, solution, product, evidence, advantage, traction, business-model, roadmap, team, ask, closing`

默认必须出现：

`problem, solution, evidence, ask`

常见顺序：

`hook → problem → solution/product → evidence/traction → advantage → business-model/roadmap → team → ask → closing`

不是所有路演都需要同样页数。材料不足时减少页数，不要用空卡片、通用图标或无来源市场数字填满。

## 行动标题与 SO WHAT

- 标题必须是可被证据支持的结论句，不写“项目介绍”“市场分析”“商业模式”这类栏目名。
- 每个 evidence 或 traction 页必须填写 `so_what`，说明这条证据对决策、优势或下一步意味着什么。
- 一页只放一个主要判断。多个无关结论拆页；重复证据合并。
- 弱标题：“市场分析”“产品优势”“运营数据”。
- 强标题：“试点收入提升 18%，模型在不增加土地的情况下改善农户现金流”。
- 强标题仍要保留 caveat。不能把单点试点写成全行业已证实。

## 内容 brief

```json
{
  "id": "pilot-evidence",
  "kind": "chart",
  "role": "evidence",
  "title": "试点收入提升 18%，且未增加单位土地投入",
  "so_what": "这证明模式具备从单点示范走向村级复制的经济基础",
  "source": "sources/pilot.xlsx 试点汇总",
  "evidence_ids": ["pilot-fig1"],
  "layout_family": "evidence",
  "layout_variant": "evidence-chart-v1",
  "narrative_job": "用真实试点数据支撑方案有效性",
  "expected_objects": ["title", "main-chart", "source", "so-what"],
  "design_commitments": [
    {
      "id": "native-pilot-chart",
      "statement": "试点数据保持原生图表",
      "object_ids": ["main-chart"],
      "acceptance_check": "图表类别、数值、单位和来源与试点材料一致"
    }
  ]
}
```

## 视觉与密度

- 路演默认 `talk` 密度：一页一个判断，低密度大字留白，关键数字和证据承担视觉焦点。
- 评审阅读型材料可用 `reading` 密度，但仍要保留行动标题、证据和 SO WHAT，不能把正文缩成小字。
- 优先使用主视觉、关键数字、对比、路径、系统关系、证据图和收束页；不要把所有页面做成等权卡片。
- 允许封面、产品、场景和收束页使用克制的主视觉；核心数字、图表、标签和正文仍保持原生可编辑。
- 图片比例必须匹配槽位。产品截图、真实场景和用户证据优先于装饰性插画。
- 无模板时先锁定三种视觉方向；有模板时沿用模板并检查页面家族是否足够。

## 动效

- 默认 `M1-calm-reveal`；需要前后页连续关系时用 `M2-narrative-continuity`。
- Morph 只连接相邻页同语义、同角色的原生对象，例如标题、关键数字、流程节点、产品模块或遮罩。
- 不同图片、视频内容和语义变化的对象用淡入或切换，不伪装成 Morph。
- 默认不做逐页确认、8 套样张或全页 ImageGen 蓝图。高风险封面和关键视觉可先看样张。

## 证据与可编辑门禁

- 所有事实、数字、排名、用户反馈、市场规模和财务预测必须来自用户材料或明确可追溯来源。
- 生成图只能做概念视觉，不能承载事实数字、Logo、引文、论文图表或最终正文。
- 证据页和 traction 页必须有 `evidence_ids`；证据 manifest 中的资产必须哈希匹配，裁切有效。
- 主标题、正文、关键数字、图表、表格、标签、来源和页脚必须原生可编辑。
- 不把整页图片作为正式 PPT 主体；图片内部内容不宣称可编辑。

## 检查

```text
python scripts/profile.py analysis/content-brief.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json -o analysis/profile-audit.json
python scripts/recommend.py analysis/library.json analysis/content-brief.json -o analysis/layout-shortlist.json
```

逐页核对：标题是否是结论、证据是否支持 SO WHAT、是否缺少 caveat、是否真的需要这张图、页面是否变成卡片墙、诉求页是否明确，以及实际渲染后文字、图表和来源是否清楚。
