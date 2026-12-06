# 模板库与跨模板复用

## 选择顺序

选型优先级固定为：**用户自带模板 > 用户指定色系/风格 > `workbench.py select-template` 自动选型**。重复使用同一份模板时，先按 [注册表](registry.md) 检查完整哈希匹配的本地缓存，使用其原稿、预览和已核实组件；缓存命中不是另找风格或跨模板拼装的理由。不同模板仍按下列优先级处理。

1. 本次提供的 PPT 内找合适版式，先看缩略图，再看可编辑对象与容量。
2. 未自带底稿时，用 `select-template` 按场景（`research`/`defense`/`paper-review`/`roadshow`/`career`/`work-report`）、无第三方校徽优先（`clean_branding`）、指定色系（`--tone`）及配图宽高比（`--images`）自动推荐 Top 3 主模板，并把标为 `donor_only` 的纯流程图/组件库单独归入 `donor_libraries` 供局部借页：

```text
python scripts/workbench.py select-template --profile research --images figs/*.png -o analysis/template-choice.json
```

3. 不够用时索引用户明确指定的本地模板库：

```text
python scripts/workbench.py index "D:/用户指定模板库" -o analysis/template-index.json
```

索引只读原模板；不可自动扫描全部磁盘或下载目录。生成的索引含模板文字，按用户材料保密管理。目录内坏文件单独记录在 errors，不把部分成功说成全库正常。

3. 本地仍无合适页面时使用当前可用的公开搜索，查找允许使用的模板。只上传搜索词，不上传用户原 PPT 或保密材料。访问/download 受限时不绕过。记录下载 URL、作者和使用许可，将文件放 sources。只从公开页面读素材，不执行下载包里的宏或程序。

## 蓝白模板

用户点名使用蓝白套装时，优先从默认本地注册表使用以下名称。其他环境未入库时先确认本地文件，不假定模板已随技能安装。

| 模板 | 适用范围 |
| --- | --- |
| 蓝白高密度科研母版（20 页全集） | 融合自 `research-ppt-skill`（MIT）的 16 种高密度科研正文页型（`P01`–`P16`）+ 封面/目录/过渡/结尾，已剥离第三方高校校徽。适合开题、答辩、组会、文献精读，也可配合 `workbench.py build-research-deck` 直接生成。 |
| 蓝白工作汇报页库 | 36 页原生页库。仅用于工作看板、甘特计划与复盘场景（第 9、12 页含组合图表，不走自动数据替换），**不作为科研汇报默认模板**。 |
| 蓝白大创答辩通用模板 | 4 页，含封面、八项目录、三图证据页、致谢。仅作竞赛备用；有学校或赛事模板时优先用用户模板。 |

来源为 [bluewhite-ppt-skills](https://github.com/dminghao12-dotcom/bluewhite-ppt-skills/tree/50ebd9584e261081dc7ac2e35eaa0a9bf4e46a30)。本地库 `third-party/bluewhite-ppt-skills/` 保留 MIT 许可、上游路径和源文件哈希；许可不覆盖机构标志。无需安装或执行上游 Skill。使用 SlideFit 的选页、原生填充和实渲验收，不把模板自带示例当成用户事实。模板文件、试套成品和预览不进入 Git。

## 跨模板的最小改动方法

优先同一套模板，跨模板只补确实缺少的版式。用户只说“套这个模板”不意味着可以任意加入风格不同的页面。

对每个来源单独 analyze、填写计划、apply。将生成的小 deck 按最终顺序作为 inputs 合并：

```text
python scripts/assemble.py exports/part-a.pptx exports/part-b.pptx exports/part-c.pptx -o exports/assembled.pptx
```

每个 part 可以含一页或多页。合并递归复制依赖，分别保留原母版和主题，不套用目标主题；母版与版式统一分配不冲突的编号，全局表格样式合并时检测冲突。画幅必须完全相同；不自动缩放不同宽高的模板。具备自定义放映、演示文稿扩展、评论、人物元数据或嵌入字体的外部模板暂不自动合并，明确说明并改用经过验证的 PowerPoint 路线。

合并后再次渲染，特别检查主题字体、颜色和图表。数学公式依赖字体支持，原生 OMML 不以 LibreOffice 渲染为唯一依据。

## 只借装饰或文字框

同模板对象借用见填充接口。跨模板单对象可通过 [兼容对象导入](object-import.md) 的可选适配器执行：先校验继承样式、主题和画幅，再在暂存稿导入并只写回新对象。主题不兼容、来源对象带动画或占位符时，不自动强行复制；改用整页路线或在 PowerPoint 中明确处理并对照原稿验证。

## 整套模板筛选、用途隔离与品牌资产替换

- **整套优先、组件为辅**：科研模板库以能覆盖封面、导航/过渡、方法、图文/表格结果、总结与结尾的完整 PPT 模板为主体；流程图与路线图仅作配套组件，商业涂鸦/插画页剔出科研推荐池。
- **用途隔离（`profiles`）与结尾页召回**：混合库在 `template-labels.json` 中显式标注 `profiles`（如 `research`、`roadshow`、`career`），按当前任务 profile 排序加权，避免职规或路演模板挤占科研前排；结尾/致谢页在 `page_use` 标为“结尾/致谢”时，无需显式指定 `role: closing` 也应正常召回。
- **用户品牌资产替换**：复用外部模板时，先识别品牌区的旧校徽与商业水印，替换为本地品牌资产库（如 `brand-assets/`）中的透明校徽/院徽；同一套模板不同页面上的校徽可能分别是矢量组合（`p:grpSp`）或位图（`p:pic`），需逐页核对替换。
