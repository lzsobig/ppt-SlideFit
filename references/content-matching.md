# 内容与版式匹配

借鉴 SlideAgent 的分层思路：先从原页面恢复可编辑对象结构，再把有来源的材料匹配到这些对象，最后检查填充结果。这里没有接入其论文实验、数据库或模型调用；当前会话中的模型负责阅读材料和预览，脚本只提供可核对的候选结构。

## Profile 与设计合同

顶层 `profile` 支持 `general`、`research`、`roadshow`，缺省为 `general`。科研和路演任务必须先读 [设计承诺与对象蓝图](design-brief.md)，科研再读 [科研模板模式](scientific-template.md)，路演再读 [项目路演](roadshow.md)。

正式推荐前先校验：

```text
python scripts/profile.py analysis/content-brief.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json -o analysis/profile-audit.json
```

`profile-audit.json` 有 errors 时先修正，不把结构不合格的内容送进选页。`--strict` 会把非阻断警告也作为失败。

## 内容单元

模型先读材料，形成 `analysis/content-brief.json`。不要从模板的旧文案、旧数据推断项目事实。

```json
{
  "profile": "research",
  "messages": [
    {
      "id": "advantages",
      "kind": "points",
      "role": "conclusion",
      "title": "项目的三个优势",
      "so_what": "这三项优势共同构成可复制的村级模式",
      "points": ["材料中明确写出的优势一", "优势二", "优势三"],
      "images": 0,
      "source": "sources/project.docx 第三章 2至4段",
      "evidence_ids": ["interview-01"],
      "layout_family": "three-forces",
      "layout_variant": "three-forces-v1",
      "narrative_job": "把三个分散优势收敛为一个可复制模式",
      "expected_objects": ["title", "three-forces", "source", "so-what"],
      "design_commitments": [
        {
          "id": "keep-three-forces",
          "statement": "三个优势保持并列但不同权重",
          "object_ids": ["three-forces"],
          "acceptance_check": "三项在渲染后都能独立阅读，主优势明确"
        }
      ]
    },
    {
      "id": "fieldwork",
      "kind": "image-text",
      "role": "result",
      "title": "现场工作覆盖三个样点",
      "so_what": "样点覆盖支持下一阶段村级验证",
      "body": "根据原材料整理的简短说明",
      "images": 1,
      "source": "sources/report.pdf 第8页 和 sources/site.jpg",
      "evidence_ids": ["site-fig2"],
      "layout_family": "result",
      "layout_variant": "result-image-text-v1",
      "narrative_job": "用现场图说明样点覆盖范围",
      "expected_objects": ["title", "site-image", "caption", "so-what"],
      "design_commitments": [
        {
          "id": "preserve-site-image",
          "statement": "现场照片保持原始主体和比例",
          "object_ids": ["site-image", "caption"],
          "acceptance_check": "主体未被裁掉，图注可定位到材料"
        }
      ]
    }
  ]
}
```

`kind` 支持 `cover`、`section`、`points`、`comparison`、`steps`、`image-text`、`table`、`chart`。`id` 唯一，`source` 必填，`images` 为非负整数。`source` 是给复核者的材料定位，不是脚本已经验证材料真实性的证明。数字、单位、口径与引用必须保留。

科研和路演 profile 还必须填写 `role`、`layout_family`、`layout_variant`、`narrative_job`、`expected_objects` 和 `design_commitments`。15 页以上至少八个不同 `layout_variant`；同一版式家族不连续超过三页。`general` profile 保持旧接口，不强制这些字段。

科研结果图表和表格必须有 `evidence_ids`；路演 evidence/traction 页必须有 `evidence_ids` 和 `so_what`。证据资产由 [科研模板模式](scientific-template.md) 的 evidence manifest 校验，哈希一致不等于科学含义已通过。

## 候选页

```text
python scripts/recommend.py analysis/library.json analysis/content-brief.json -o analysis/layout-shortlist.json
```

本次模板确实不够且已有指定模板库索引时，可以加：

```text
python scripts/recommend.py analysis/library.json analysis/content-brief.json --library-index analysis/template-index.json -o analysis/layout-shortlist.json
```

脚本检查库存来源哈希，按原生文字框/段落数量、图片框、表格、可编辑图表和保守文字容量生成候选，返回原页索引、文字框 ID、容量、风险与来源。它不修改 PPT、不搜索网络、不调用模型服务，也不生成最终填充合同。

短名单同时透传 `profile`、`role`、`so_what`、`evidence_ids`、`layout_family`、`layout_variant`、`expected_objects` 和 `design_commitments`。候选评分没有改变，模型仍要结合预览确认语义。

本次模板有估计能容纳内容的页面时，不展开库候选。本次没有可行候选时，再展示库候选或提示拆页。语义不合适但容量能放下时，模型可以在看预览后明确扩大搜索，不能把候选评分当成自动决策。

## 模型的最终匹配检查

- 三项并列内容是否真对应三栏，而不是三个散落的装饰文字。
- 图文页中的图片是否承担用户材料需要的角色，而不是页脚图标或徽标。
- 保留的表格/图表、页码、章节名和图注是否仍有正确含义；不明的旧内容不能悄悄保留。
- 看原图确认多栏、流程、对比的阅读顺序；推荐脚本不具备视觉语义理解。
- 页面标题是否是结论句，`so_what` 是否由当前证据支持。
- `layout_family` 和 `layout_variant` 是否与页面结构相符，不能只换颜色或图片。
- `expected_objects` 和 `design_commitments` 是否能在模板中找到真实对象，不能把复杂构图降级成普通卡片。
- 填写 fill-plan 的 purpose，并按原富文本片段分配替换内容。超过容量时换页或拆页，不能靠缩小字体硬塞。

推荐只能缩短找页时间，不能代替视觉检查和事实核对。
