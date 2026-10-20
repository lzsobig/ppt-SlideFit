# PPT Template Workbench

把现成 PPTX 当作原生对象库，用自己的文字和图片套模板，尽量保留原有风格。

这是可安装到 Codex 的 skill，同时提供可独立调用的 Python 工具。适用于已有模板的报告、答辩和项目展示。

## 主要能力

- 分析原有页面、文字框、富文本、图片框、表格和图表
- 按材料选择与复用模板页面，替换文字和图片，保留母版、装饰、动画和切换
- 避免新文字机械继承旧片段造成字体混杂，按原稿有意强调进行映射
- 检查字体家族和新字符覆盖，支持用户指定字体资源库的按需补装流程
- 显式修正字体、对齐与局部文本框，记录审计结果
- 使用 PowerPoint 和可选 WPS 导出静态预览，支持逐页视觉检查
- 可选 pptx-automizer 后端用于受支持对象的跨模板借用

字体库查找和安装是 skill 指导的操作流程，不是已经实现的一键字体安装器；版式推荐也需要结合实际预览判断。

## 安装为 Codex skill

把仓库放在 `~/.codex/skills/ppt-template-workbench`，保留 `SKILL.md` 位于该目录根部。在 Codex 中调用 `$ppt-template-workbench` 并提供模板与内容材料。不要覆盖已有个性化配置；可先备份再更新。

核心依赖 Python 3.10+：

```powershell
python -m pip install -r scripts/requirements-core.txt
python scripts/workbench.py doctor
```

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

## 验证与能力边界

```powershell
python tests/test_typography.py
python tests/test_workbench.py --output .work/core-test
python tests/test_fusion.py --output .work/fusion-test
```

结构校验、原对象保真审计、Office 能打开和逐页视觉验收是不同结论。静态导出不代表动画播放已验证。SmartArt、特殊图表和复杂效果有编辑限制，见 [检查规范](references/verification.md) 和 [对象导入](references/object-import.md)。

当前方案已经过合成样例验证，以及四页实际模板的 PowerPoint/WPS 静态导出检查；未对任意模板作兼容性保证。

## 数据与第三方来源

仓库只包含 skill、工具和合成测试代码，不包含用户论文、演示稿、现场照片或字体文件。字体授权由具体字体来源决定。

MIT 许可的 slide-master 子集保留在 `scripts/vendor/`，原许可证及固定提交见 [第三方说明](THIRD_PARTY_NOTICES.md)。可选依赖由 `package-lock.json` 固定。个人本机路径不进入此仓库。
