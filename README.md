# ppt-SlideFit

**让内容贴合模板。** 用自己的文字和图片填充现成 PPTX，保留原有风格。

这是可安装到 Codex 的 skill，同时提供可独立调用的 Python 工具。适用于已有模板的报告、答辩和项目展示。

## 主要能力

- 分析原有页面、文字框、富文本、图片框、表格和图表
- 按材料选择与复用模板页面，替换文字和图片，保留母版、装饰、动画和切换
- 同一份 PPT 建立带上下文预览的组件目录，看图标注用途后按内容类型和条目数检索，复用原生组并显式平移
- 完整本地模板缓存、按哈希去重、组件参数 JSON Schema、真实来源变体，以及组内文字和图片填充
- 避免新文字机械继承旧片段造成字体混杂，按原稿有意强调进行映射
- 检查字体家族和新字符覆盖，支持用户指定字体资源库的按需补装流程
- 显式修正字体、对齐与局部文本框，记录审计结果
- 通过已审核区域/槽位绑定修复错栏和堆叠，支持嵌套组坐标反算、版式/母版占位符继承；保留常见自动适配和普通对象动画，核对实际文字边界，不自动缩字或改框大小
- 按需参考样图制作首页艺术字，组合字形、排布和材质；透明 PNG 等比回填标题区域，保护原页其余对象
- 使用 PowerPoint 和可选 WPS 导出静态预览，支持逐页视觉检查
- 可选 pptx-automizer 后端用于受支持对象的跨模板借用
- 科研材料补充证据、图表、引用和公式检查，继续沿用用户模板
- 内置 `research` 与 `roadshow` profile：科研原图、证据哈希、行动标题、SO WHAT、SCR、设计承诺和预期对象门禁
- 逐页论证和配图规划：提取材料内图片、查看带来源的联系表，明确每页版式、标题槽和图片用途后编译到现有原生执行器；图片获取由模型调用已有工具，不另装生图服务
- 带原稿预览绑定的页面语义目录、8 类构图用途和最终视觉观察验收；允许在保持大体构图的前提下适度同比例调字号，避免密集小字

字体预检与 Windows 当前用户单文件安装由 `scripts/fonts.py` 提供，可选依赖在 `scripts/requirements-fonts.txt`。网络查找和下载仍由模型按实际来源执行；版式推荐也需要结合实际预览判断。
组件语义标签由模型或人工查看原页后填写，脚本不会自动理解任意 PPT 的组件用途，也不自动重排或避让。优先原页面，同稿组件补充，其次才考虑其他模板。

## 科研与路演 profile

`content-brief.json` 顶层可使用 `profile: general | research | roadshow`，缺省为 `general`。科研和路演任务先生成设计 brief、内容 brief 和证据 manifest，再校验：

```powershell
python scripts/profile.py analysis/content-brief.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json -o analysis/profile-audit.json
```

- `research`：结果图表/表格必须有证据 ID；原图必须记录页码、图号、资产 SHA256、裁切、面板和支持结论；禁止 `redrawn: true`。
- `roadshow`：必须有 Situation、Complication、Resolution，默认包含 `problem`、`solution`、`evidence`、`ask`，evidence/traction 页必须有证据和 SO WHAT。
- 两种 profile 都要求行动标题、版式家族/变体、narrative job、expected objects 和 design commitments；15 页以上至少 8 个版式变体。
- 标题、正文、关键数字、图表、表格、公式和标签保持原生可编辑；论文原图、真实截图和照片作为独立图片。

规范入口：[设计承诺与对象蓝图](references/design-brief.md)、[科研模板模式](references/scientific-template.md)、[项目路演](references/roadshow.md)。

整稿规划与配图入口：[逐页规划与主动配图](references/page-planning.md)。`media_assets.py` 提取图片与出处，`storyboard.py draft/check/compile` 把审核后的页面决策编译为填充计划；草稿候选不等于已选版式，脚本通过不等于视觉通过。

## 安装为 Codex skill

从仓库同步到 Codex skill 目录，避免手工只复制部分文件：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install_skill.ps1 -Destination "$env:CODEX_HOME\skills\ppt-slidefit"
```

未设置 `CODEX_HOME` 时省略 `-Destination`，脚本默认使用 `~/.codex/skills/ppt-slidefit`。安装脚本只复制 skill 源文件，排除 `.work`、`node_modules`、用户 PPTX 和临时产物，并写入 `.install-manifest.json`。在 Codex 中调用 `$ppt-slidefit` 并提供模板与内容材料。不要覆盖已有个性化配置；可先备份再更新。

核心依赖 Python 3.10+：

```powershell
python -m pip install -r scripts/requirements-core.txt
python scripts/workbench.py doctor
```

`doctor.skill_install.ok` 必须为 `true`；如果缺失 `layout.py`、`layout.md` 或清单哈希不一致，先重新运行安装脚本，不要继续用旧副本做版式修复。

Windows 实际渲染需要已安装的 Microsoft PowerPoint 或 WPS，以及 `pywin32`。仅运行结构分析和填充不需要 Office。测试示例额外需要 `python-pptx`。

可选跨模板对象后端需要 Node.js/npm：

```powershell
cd backends/automizer
npm ci
```

## 独立使用

```powershell
python scripts/workbench.py analyze template.pptx -o analysis/library.json
python scripts/workbench.py apply template.pptx analysis/fill-plan.json -o exports/filled.pptx
python scripts/workbench.py validate exports/filled.pptx -o validation/package.json
python scripts/render_powerpoint.py exports/filled.pptx -o validation/powerpoint
python scripts/render_wps.py exports/filled.pptx -o validation/wps
```

填充计划格式见 [填充接口](references/fill-plan.md)。填充前必须整理内容与来源，不能把旧模板的数据自动当成新项目的事实。

输出使用新路径，原文件不覆盖。预览目录必须为空，避免把旧截图当成新结果。字体与居中修复方法见 [字体与对齐](references/typography.md)，资源库说明见 [字体资源](references/font-resources.md)。

首页艺术字流程、样式选择和参数见 [首页艺术字](references/cover-art.md)。`cover_art.py inspect` 检查 PNG 透明通道，`cover_art.py apply` 在明确框和对象 ID 后替换原标题；生成由当前可用的图像工具完成，不新增模型依赖。艺术字为独立图片，改字需重新生成；其余原生文字保持原样。

## 验证与能力边界

```powershell
python tests/test_typography.py
python tests/test_fonts.py
python tests/test_cover_art.py
python tests/test_profile.py --output .work/profile-test
python tests/test_layout.py
python tests/test_components.py --output .work/component-test
python tests/test_registry.py --output .work/registry-test
python tests/test_workbench.py --output .work/core-test
python tests/test_fusion.py --output .work/fusion-test
```

结构校验、原对象保真审计、Office 能打开和逐页视觉验收是不同结论。静态导出不代表动画播放已验证。SmartArt、特殊图表和复杂效果有编辑限制，见 [检查规范](references/verification.md) 和 [对象导入](references/object-import.md)。

当前方案已经过合成样例验证，以及四页实际模板的 PowerPoint/WPS 静态导出检查；未对任意模板作兼容性保证。
同稿组件升级另用实际 17 页模板建立对象清单，并对跨页组合稿执行 PowerPoint/WPS 静态检查。字体注册安装有合成字体和 mock 回归；实际模板的缺字体会单独报告，不能把此回归测试当成所有字体都已补齐。

同稿组件流程见 [组件目录与组合](references/components.md)，科研任务见 [科研模板模式](references/scientific-template.md)，路演见 [项目路演](references/roadshow.md)。每份交付仍需核对材料并逐页验收，不能用结构通过代替视觉检查。

定位与排版使用 [区域绑定与受控修复](references/layout.md) 的 `layout.py analyze/plan/apply/check`。`analyze --focus top` 先给区域/容器减噪，`--focus all` 或 `--ids` 再核对组内槽位。区域语义仍由模型或人工看原图确认，脚本不自动理解任意页面。无标注保持旧流程；旋转、运动路径、连接线、复杂依赖及缺失边界明确限制，最多两轮自动修复后报告余项。常见 `spAutoFit`/`normAutofit` 和普通动画只产生待复核警告，不阻止平移；实际文字边界仍须渲染检查。普通对齐修复不再要求指定 font。

可重复使用的模板库和严格组件参数填充见 [注册表使用说明](references/registry.md)。可选依赖安装：`python -m pip install -r scripts/requirements-registry.txt`。默认缓存仅保存在用户本地数据目录，完整模板按 SHA256 去重；原文件移动后仍可从缓存执行。

## 数据与第三方来源

仓库只包含 skill、工具和合成测试代码，不包含用户论文、演示稿、现场照片或字体文件。字体授权由具体字体来源决定。

MIT 许可的 slide-master 子集保留在 `scripts/vendor/`，原许可证及固定提交见 [第三方说明](THIRD_PARTY_NOTICES.md)。可选依赖由 `package-lock.json` 固定。个人本机路径不进入此仓库。
