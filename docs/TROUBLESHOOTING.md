# 排查

| 现象 | 处方 |
|---|---|
| `init.py` 报「目标已存在且非空」 | 换空目录，或加 `--force`（会覆盖同名件） |
| 控制台中文乱码 | `set PYTHONIOENCODING=utf-8` |
| `nb.py verify` 报 `missing: 01-记录档案/xxx` | 从 `kernel-skeleton/` 把缺件复制过去 |
| `nb.py verify` 报 `host name in ...` | 记录面出现了宿主真名。改成 `h_<uuid>` 代号 |
| `nb.py ask` 报 `not_found` | 先跑 `nb.py index`；仍无则确实没有这条记录——不是索引坏了 |
| `nb.py ask` 命中了很多无关文件 | **不是索引故障**——词法检索的固有噪声（中文按单字＋二元组切分、无停用词）。重建索引**无效**。缩小查询词，或按 `MANIFEST §②` 直接读对应文件 |
| `nb.py get` 报「路径越界」 | 只能读库根内的相对路径 |
| 宿主读不到库 | 确认读的是库根 `AGENTS.md`，且同目录有 `01-记录档案/` |
| 换机后助手不记得库 | 把 `接上我.md` 拖进对话框 |
| 速读包内容是旧的 | 跑 `nb.py brief` 重新生成 |
| 发现 `xxx 的冲突副本.md` | 跑 `nb.py scan-conflicts` 列出全部，然后你决定留哪份、删哪份 |
