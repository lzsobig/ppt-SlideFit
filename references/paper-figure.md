# 模板检索与挑图接口

在 SlideFit 根目录运行以下命令。

~~~powershell
python scripts/workbench.py find-assets --mode paper-figure --profile research --kind pages --query "系统架构" --top-k 9 --contact-sheet analysis/candidates.png -o analysis/pages.json
python scripts/figure_picker.py --open
python scripts/figure_picker.py --ppt --open
python scripts/refresh_navigation.py "本地模板导航"
~~~

- 检索返回 pages 和 contact_sheet，按 diagram-pages.json 限定科研图原页。用 --library 指定共享库。
- 挑图服务仅监听本机。科研图按 figure-preferences.json 中的 keep、hide、only 筛选，--ppt 使用独立的 ppt-preferences.json。测试用 --sandbox 隔离偏好。
- 刷新导航时传入已有的本地导航目录，可加 --library。将重建索引、HTML 和预览。
- 本机科研图页目录权限不足时，按已审阅的导航快照和当前偏好检索。原始 PPTX 哈希匹配后，按需通过 PowerPoint 从只读副本重建预览，独立保存于本机 preview-cache。统计中的 snapshot_catalogs 标明使用快照的目录数。
