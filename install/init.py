#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""init —— 在目标目录生成一个空笔记本（N0 新生儿态）。

做什么：复制入口件（AGENTS.md / MANIFEST.md / 接上我.md）、kernel-skeleton/ 全部文件、tools/nb.py 到目标目录；
        生成 carrier.yaml 的 principal_id / instance_id / host_id。
不做什么：不联网、不装依赖、不改环境、不生成任何内容——出生时它是空的。

用法：python install/init.py --target <库目录> [--dry-run] [--force]
退出码：0 成功 ｜ 3 目标已存在且非空（需 --force）｜ 4 IO 错误
"""
import argparse
import shutil
import sys
import time
import uuid
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
ENTRY_FILES = ("AGENTS.md", "MANIFEST.md", "接上我.md")
SKELETON = "kernel-skeleton"
TOOLS = ("tools/nb.py",)
CARRIER_REL = Path("01-记录档案/carrier.yaml")


def collect(kit_root: Path):
    items = []
    for name in ENTRY_FILES:
        src = kit_root / name
        if src.is_file():
            items.append((src, name))
    skel = kit_root / SKELETON
    if skel.is_dir():
        for p in sorted(skel.rglob("*")):
            if p.is_file():
                items.append((p, p.relative_to(skel).as_posix()))
    for rel in TOOLS:
        src = kit_root / rel
        if src.is_file():
            items.append((src, rel))
    return items


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--kit-root", default=str(KIT_ROOT))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)

    kit_root = Path(a.kit_root).resolve()
    target = Path(a.target).resolve()
    items = collect(kit_root)
    if not items:
        print(f"[FAIL] 套件根未找到可出厂件：{kit_root}")
        return 4
    if target.exists() and any(target.iterdir()) and not a.force:
        print(f"[FAIL] 目标目录已存在且非空：{target}（确要覆盖加 --force）")
        return 3

    written, total = 0, 0
    for src, rel in items:
        dst = target / rel
        size = src.stat().st_size
        if a.dry_run:
            print(f"  [dry] {rel}  ({size} B)")
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        written += 1
        total += size

    # 生成三层身份
    if not a.dry_run:
        carrier = target / CARRIER_REL
        if carrier.is_file():
            txt = carrier.read_text(encoding="utf-8")
            # 2026-12-08 修：旧版凭空生成一个 host_id 填 last_host ⇒ 建库前就"已有一个宿主"，
            # 语义脏。首次接入前应为 h_none，由宿主在首次接入时写入自己的 h_<uuid>。
            txt = (txt.replace("p_pending", f"p_{uuid.uuid4().hex[:12]}")
                      .replace("i_pending", f"i_{uuid.uuid4().hex[:12]}")
                      .replace("h_pending", "h_none")
                      .replace("待安装日", time.strftime("%Y-%m-%d")))
            carrier.write_text(txt, encoding="utf-8")

    verb = "将写入" if a.dry_run else "已写入"
    print(f"-- {verb} {written} 件 / {total} B -> {target}")
    print("-- 下一步：让你的宿主读库根 AGENTS.md")
    print("-- 自检：python tools/nb.py verify --root <库目录>")
    print("-- 出生时记录为空是正常的（N0：不崩 / 不装懂 / 主动索要）")
    return 0


for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if __name__ == "__main__":
    sys.exit(main())
