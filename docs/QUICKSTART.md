# 快速上手

## 建库

```bash
python install/init.py --target D:/我的笔记本
```

跑完会看到 `-- 已写入 15 件`（入口 3 ＋ 骨架 11 ＋ 工具 1；`README`／`docs/`／`VERSION`／`发行清单` 属发行件，不进库根）。库根出现 `AGENTS.md`、`MANIFEST.md`、`01-记录档案/`——内容为空是正常的。

## 让宿主接入

多数宿主没有「启动自动读某文件」的接口，所以这一句必须由你交给宿主：

> 启动时读 `D:/我的笔记本/AGENTS.md`。

宿主读到 `AGENTS.md` 后会按 `MANIFEST.md` 的「① 本轮必读」依次读 SOUL／USER／IDENTITY／速读包。

## 第一次见面

宿主会问你怎么称呼、给不给你留画像。不答也行——它有默认值。

## 日常

- 宿主每次会话结束自动写流水（需要宿主有 Stop 钩子；没有就手工写）
- 你觉得该记下来的事，让宿主写进 `01-记录档案/` 下对应的文件，并填来源
- 每周跑一次 `python tools/nb.py index --root <库>` 重建索引
- 拔盘前 `python tools/nb.py carry --write-baseline --root <库>` 建基线；插盘后 `python tools/nb.py carry --root <库>` 核少件／多件／内容变
- 换机前跑一次 `python tools/nb.py netcheck --root <库>`（应报 0 处网络面）
- 发版前跑一次 `python tools/nb.py preflight --root <套件根>`（白名单，多一件即 fail）
- 要删记录：先 `purge --target <相对路径> --preview` 看清单与指纹，看过再 `--expect <指纹> --yes`；删后 `audit` 核验
- 找东西：`python tools/nb.py ask "关键词" --root <库>`

## 换机

把库根的 `接上我.md` 拖进新宿主的对话框。

## 不要做

- 不要手改 `速读包.md`——它是生成的，下次会被覆盖
- 不要两个宿主同时写——会丢数据
- 不要在 `01-记录档案/` 里写宿主真名——用代号
