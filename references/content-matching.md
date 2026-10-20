# 内容与版式匹配

借鉴 SlideAgent 的分层思路：先从原页面恢复可编辑对象结构，再把有来源的材料匹配到这些对象，最后检查填充结果。这里没有接入其论文实验、数据库或模型调用；当前会话中的模型负责阅读材料和预览，脚本只提供可核对的候选结构。

## 内容单元

模型先读材料，形成 `analysis/content-brief.json`。不要从模板的旧文案、旧数据推断项目事实。

```json
{
  "messages": [
    {
      "id": "advantages",
      "kind": "points",
      "title": "项目的三个优势",
      "points": ["材料中明确写出的优势一", "优势二", "优势三"],
      "images": 0,
      "source": "sources/project.docx 第三章 2至4段"
    },
    {
      "id": "fieldwork",
      "kind": "image-text",
      "title": "现场工作",
      "body": "根据原材料整理的简短说明",
      "images": 1,
      "source": "sources/report.pdf 第8页 和 sources/site.jpg"
    }
  ]
}
```

kind 支持 cover、section、points、comparison、steps、image-text、table、chart。id 唯一，source 必填；images 为非负整数。source 是给复核者的材料定位，不是脚本已经验证材料真实性的证明。数字、单位、口径与引用必须保留。

## 候选页

```text
python scripts/recommend.py analysis/library.json analysis/content-brief.json -o analysis/layout-shortlist.json
```

本次模板确实不够且已有指定模板库索引时，可以加：

```text
python scripts/recommend.py analysis/library.json analysis/content-brief.json --library-index analysis/template-index.json -o analysis/layout-shortlist.json
```

脚本检查库存来源哈希，按原生文字框/段落数量、图片框、表格、可编辑图表和保守文字容量生成候选，返回原页索引、文字框 ID、容量、风险与来源。它不修改 PPT、不搜索网络、不调用模型服务，也不生成最终填充合同。

本次模板有估计能容纳内容的页面时，不展开库候选。本次没有可行候选时，再展示库候选或提示拆页。语义不合适但容量能放下时，模型可以在看预览后明确扩大搜索，不能把候选评分当成自动决策。

## 模型的最终匹配检查

- 三项并列内容是否真对应三栏，而不是三个散落的装饰文字。
- 图文页中的图片是否承担用户材料需要的角色，而不是页脚图标或徽标。
- 保留的表格/图表、页码、章节名和图注是否仍有正确含义；不明的旧内容不能悄悄保留。
- 看原图确认多栏、流程、对比的阅读顺序；推荐脚本不具备视觉语义理解。
- 填写 fill-plan 的 purpose，并按原富文本片段分配替换内容。超过容量时换页或拆页，不能靠缩小字体硬塞。

推荐只能缩短找页时间，不能代替视觉检查和事实核对。
