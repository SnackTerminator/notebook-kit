#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""nb —— notebook-kit 的唯一工具（零依赖 · 无常驻 · 只写派生物）。

命令：
  python tools/nb.py index [--root R]            建倒排索引（派生物 08-索引/inverted.json）
  python tools/nb.py ask <关键词> [--root R] [--top-k N]   BM25 相关度检索（先索引，无索引则回退 grep）
  python tools/nb.py get <相对路径> [--root R]   原样输出该件
  python tools/nb.py brief [--root R]            从台账＋最近3天流水＋当日通告生成速读包（派生物）
  python tools/nb.py trace <查询> <候选数> <读取数> <引用数> [--root R]  追加一行召回 trace
  python tools/nb.py scan-conflicts [--root R]   列出同步冲突副本（人裁定，不自动合并）
  python tools/nb.py verify [--root R]           自检：必读件在位、无宿主真名

退出码：0 成功/有命中 ｜ 1 无命中 ｜ 2 FAIL ｜ 3 参数错 ｜ 4 找不到该件

★ 读命令一律不改库；写命令只写 08-索引/、记忆工程/速读包.md、记忆工程/trace.log —— 全是派生物或运行态，不碰真源。
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # 保证「代码根只读」

INDEX_REL = Path("08-索引/inverted.json")
BRIEF_REL = Path("01-记录档案/记忆工程/速读包.md")
TRACE_REL = Path("01-记录档案/记忆工程/trace.log")
LEDGER_REL = Path("01-记录档案/记忆工程/台账.md")
NOTICE_DIR = Path("01-记录档案/记忆工程/通告")
FLOW_DIR = Path("02-流水")

REQUIRED = (
    "01-记录档案/SOUL.md",
    "01-记录档案/USER.md",
    "01-记录档案/IDENTITY.md",
    "01-记录档案/记忆工程/速读包.md",
    "01-记录档案/carrier.yaml",
)

IDX_VERSION = 1
K1, B = 1.5, 0.75
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_ASCII = re.compile(r"[a-z0-9]+")

# 2026-12-08 加（外部检索落地）：中文最小虚词停用表。
# 依据：业界实测一致指出「分词 ＋ 停用词过滤」是降假命中的关键组件（本库零依赖不引 jieba，
# 只保留最小虚词集）。**不采**「不／无／未／有」等有实义字——本库语境里它们是语义关键。
STOP_CJK = frozenset("的了是在和与也都就而但着过之其此该等啊呀吧呢吗你我他她它们")


# ────────────── 基础 ──────────────

def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def tokenize(text: str) -> list:
    """零依赖分词：英文/数字按词元；中文按单字＋二元组；单字虚词丢弃。"""
    t = (text or "").lower()
    out = [m.group(0) for m in _ASCII.finditer(t)]
    for m in _CJK.finditer(t):
        s = m.group(0)
        if len(s) == 1:
            if s not in STOP_CJK:
                out.append(s)
        else:
            out.extend(s[i:i + 1] for i in range(len(s)) if s[i:i + 1] not in STOP_CJK)
            out.extend(s[i:i + 2] for i in range(len(s) - 1))
    return out


ITER_ROOTS = ("01-记录档案", "02-流水")


def iter_md(root: Path):
    """产出 (rel_path, abs_path)。

    索引面 ＝ 记录档案（**含 .learnings**）＋ 流水。
    2026-12-08 修：旧版只走 01-记录档案 且跳过隐藏目录 ⇒ 经验库与流水检索不到。
    """
    for name in ITER_ROOTS:
        base = root / name
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.md")):
            yield p.relative_to(root).as_posix(), p


def _strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("\n---", 1)
        if len(parts) == 2:
            return parts[1]
    return text


# ────────────── index ──────────────

def cmd_index(root: Path) -> int:
    docs = {}
    for rel, p in iter_md(root):
        text = _strip_frontmatter(_read(p))
        toks = tokenize(text)
        if toks:
            docs[rel] = toks
    n = len(docs)
    avgdl = sum(len(t) for t in docs.values()) / n if n else 0
    df = {}
    for toks in docs.values():
        for w in set(toks):
            df[w] = df.get(w, 0) + 1
    inv = {w: {} for w in df}
    for rel, toks in docs.items():
        tf = {}
        for w in toks:
            tf[w] = tf.get(w, 0) + 1
        for w, c in tf.items():
            s = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            inv[w][rel] = round(s * (c * (K1 + 1)) / (c + K1 * (1 - B + B * len(toks) / avgdl)), 6)
    out = {
        "version": IDX_VERSION,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "docs": n,
        "avgdl": round(avgdl, 2),
        "postings": inv,
    }
    dst = root / INDEX_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"indexed {n} docs -> {dst.relative_to(root).as_posix()}")
    return 0


# ────────────── ask ──────────────

def _ask_grep(root: Path, q: str, top_k: int) -> list:
    """无索引时的回退：逐行子串匹配。"""
    hits = {}
    for rel, p in iter_md(root):
        for line in _strip_frontmatter(_read(p)).splitlines():
            if q in line:
                hits[rel] = hits.get(rel, 0) + 1
    return sorted(hits.items(), key=lambda x: -x[1])[:top_k]


def _ask_index(root: Path, q: str, top_k: int) -> list:
    idx = json.loads(_read(root / INDEX_REL) or "{}")
    inv = idx.get("postings", {})
    toks = tokenize(q)
    scores = {}
    for w in toks:
        for rel, s in inv.get(w, {}).items():
            scores[rel] = scores.get(rel, 0.0) + s
    return sorted(scores.items(), key=lambda x: -x[1])[:top_k]


def cmd_ask(root: Path, q: str, top_k: int) -> int:
    if not q.strip():
        print("[FAIL] 关键词为空", file=sys.stderr)
        return 3
    if (root / INDEX_REL).is_file():
        hits = _ask_index(root, q, top_k)
        mode = "index"
    else:
        hits = _ask_grep(root, q, top_k)
        mode = "grep"
    if not hits:
        print(f"not_found | mode={mode} | query={q!r}")
        return 1
    print(f"mode={mode} | hits={len(hits)} | query={q!r}")
    for rel, s in hits:
        print(f"  {s:.4f}  {rel}" if mode == "index" else f"  {s:>4}  {rel}")
    return 0


# ────────────── get ──────────────

def _crosses_link(root: Path, target: Path) -> bool:
    """检查 root→target 各路径段上是否有符号链接／目录联接（junction）。

    2026-12-08 加（外部检索落地）：CVE-2025-53110／CVE-2026-35397 同族教训——
    仅做「前缀归属性」校验不足以拦住「链接把解析结果改到库外」这一族。
    本机多处目录为 junction 直指网盘，此非理论风险。
    """
    try:
        parts = target.relative_to(root.resolve()).parts
    except ValueError:
        return False
    cur = root.resolve()
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return True
        if hasattr(cur, "is_junction") and cur.is_junction():
            return True
    return False


def cmd_get(root: Path, rel: str) -> int:
    p = (root / rel).resolve()
    # 2026-12-08 修：旧版用字符串 startswith 比前缀 ⇒ "lib" 是 "lib2" 的前缀，可读库外件
    try:
        p.relative_to(root.resolve())
    except ValueError:
        print("[FAIL] 路径越界", file=sys.stderr)
        return 3
    if _crosses_link(root, p):
        print("[FAIL] 路径经符号链接／目录联接跳转", file=sys.stderr)
        return 3
    if not p.is_file():
        print(f"[FAIL] 找不到：{rel}", file=sys.stderr)
        return 4
    sys.stdout.write(_read(p))
    return 0


# ────────────── brief ──────────────

def _tail_lines(p: Path, n: int) -> list:
    lines = [ln for ln in _read(p).splitlines() if ln.strip()]
    return lines[-n:]


_OWN_SECTION = re.compile(r"^## 当前在做什么[ \t]*\n(.*?)(?=\n## |\Z)", re.S | re.M)


def _carry_own_section(root: Path) -> list:
    """保留手写节「当前在做什么」。

    2026-12-08 修：本节是速读包里**唯一不可派生**的信息，旧版 brief 重生成时会把它抹掉。
    生成器只搬运、不改写；无该节时补空壳，提醒主人手填。
    """
    m = _OWN_SECTION.search(_read(root / BRIEF_REL))
    body = m.group(1).strip() if m else ""
    return ["## 当前在做什么", "",
            body if body else "（待主人填写；本节由 brief 保留，重生成不覆盖）", ""]


def cmd_brief(root: Path) -> int:
    today = time.strftime("%Y-%m-%d")
    parts = [
        "---",
        "title: 速读包 — 当前在做什么",
        "schema: notebook-brief/1",
        f"generated: {time.strftime('%Y-%m-%dT%H:%M:%S')}",
        "generator: tools/nb.py brief",
        "---",
        "",
        "# 速读包",
        "",
        "> 本件是派生物，由 `python tools/nb.py brief` 从台账、最近 3 天流水、当日通告生成。",
        "> 可全删重建；不得手改。事实真源在台账与流水，不在本件。",
        "",
    ]
    # 未闭环：台账里「待补」或「未闭环」的行
    ledger = _read(root / LEDGER_REL)
    open_items = [ln for ln in ledger.splitlines() if ln.startswith("|") and ("待补" in ln or "未闭环" in ln)]
    parts += _carry_own_section(root)
    parts += ["## 未闭环事项", ""]
    parts += open_items if open_items else ["（无）"]
    parts.append("")
    # 最近 3 天流水
    parts += ["## 最近 3 天", ""]
    # 最近 3 天流水（只认 YYYY-MM-DD.md，README 不算）
    _day = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    flow = sorted(p for p in (root / FLOW_DIR).glob("*.md") if _day.match(p.stem))[-3:]
    if not flow:
        parts.append("（无流水）")
    for p in flow:
        parts.append(f"### {p.stem}")
        for ln in _tail_lines(p, 6):
            parts.append(ln)
        parts.append("")
    # 当日通告
    parts += ["## 当日通告", ""]
    notice = root / NOTICE_DIR / f"{today}.md"
    if notice.is_file():
        parts.append(_strip_frontmatter(_read(notice)).strip())
    else:
        parts.append("（无）")
    parts.append("")
    dst = root / BRIEF_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"brief -> {dst.relative_to(root).as_posix()}")
    return 0


# ────────────── trace ──────────────

def cmd_trace(root: Path, q: str, cands: int, reads: int, cited: int) -> int:
    dst = root / TRACE_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M')} | query={q!r} | candidates={cands} | read={reads} | cited={cited}\n"
    with dst.open("a", encoding="utf-8") as f:
        f.write(line)
    print(f"trace -> {dst.relative_to(root).as_posix()}")
    return 0


# ────────────── scan-conflicts ──────────────

_CONFLICT_PAT = re.compile(r"(sync-conflict|冲突|的副本|conflicted copy)", re.I)


def cmd_scan_conflicts(root: Path) -> int:
    found = []
    for p in root.rglob("*"):
        if p.is_file() and _CONFLICT_PAT.search(p.name):
            found.append(p.relative_to(root).as_posix())
    if not found:
        print("no conflict copies")
        return 0
    print(f"conflicts={len(found)}")
    for f in found:
        print(f"  {f}")
    print("→ 人裁定：保留哪份、删哪份。本工具不自动合并。")
    return 0


# ────────────── carry（承诺①「随盘走」的对应物）──────────────

BASE_REL = Path("12-运维/带走基线.json")
# 入基线会漂移的件（可重建派生物与运行态）——2026-12-08 端到端实测后补：
# 不排除则 carry 每次都报「内容变」，噪声淹没真信号。
_BASE_SKIP = (
    "08-索引/",
    "12-运维/",
    "01-记录档案/记忆工程/trace.log",     # 运行态：每次召回都追加
    "01-记录档案/记忆工程/速读包.md",      # 派生物：brief 重生成
)


def _snapshot(root: Path) -> dict:
    """库内真源件 → md5。跳过可重建派生物与运行态（见 _BASE_SKIP）。"""
    out = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel.startswith(_BASE_SKIP):
            continue
        out[rel] = hashlib.md5(p.read_bytes()).hexdigest()
    return out


_KIT_ONLY = ("BOOTSTRAP.md", "README.md", "VERSION", "发行清单.md", "docs/", "install/", "LICENSE")
# 条件表述（原文写「若有」「存在才读」「purge 后才会生成」）⇒ 不是断链，不报
_CONDITIONAL = ("adapters/", "12-运维/")
# 裸文件名的三个允许落点（MANIFEST 里作简写用）
_BARE_ROOTS = ("01-记录档案", "01-记录档案/.learnings", "01-记录档案/记忆工程", "02-流水")


def _pointers_ok(root: Path) -> list:
    """MANIFEST／AGENTS 里反引号写出的路径是否可达（引用可达性）。

    规则（2026-12-08）：占位符（含 `<` `>`）跳过；套件根专属件在库根不报；
    裸文件名允许落在 `01-记录档案/` 下；目录只判存在。
    """
    miss = []
    for name in ("MANIFEST.md", "AGENTS.md"):
        for m in re.finditer(r"`([^`\n]+)`", _read(root / name)):
            rel = m.group(1).strip()
            if (not rel) or "<" in rel or ">" in rel or " " in rel:
                continue
            if rel.startswith(("python ", "http", "~", ".")):
                continue
            if not (rel.endswith(".md") or rel.endswith("/")):
                continue
            if any(rel.startswith(k) for k in _KIT_ONLY):
                continue
            if any(rel.startswith(k) for k in _CONDITIONAL):
                continue
            if (root / rel).exists():
                continue
            if "/" not in rel.rstrip("/") and any((root / b / rel).exists() for b in _BARE_ROOTS):
                continue
            miss.append(f"{name}: {rel}")
    return miss


def cmd_carry(root: Path, write_base: bool) -> int:
    cur = _snapshot(root)
    bf = root / BASE_REL
    if write_base:
        bf.parent.mkdir(parents=True, exist_ok=True)
        bf.write_text(json.dumps({"built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": cur},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"baseline -> {BASE_REL.as_posix()}（{len(cur)} 件）")
        return 0
    if not bf.is_file():
        print("[FAIL] 无基线：先跑 `nb.py carry --write-baseline`", file=sys.stderr)
        return 2
    base = json.loads(_read(bf)).get("files", {})
    only_now = sorted(set(cur) - set(base))
    only_base = sorted(set(base) - set(cur))
    changed = [k for k in cur if k in base and cur[k] != base[k]]
    miss = _pointers_ok(root)
    if not (only_now or only_base or changed or miss):
        print(f"OK 带走自检：{len(cur)} 件与基线一致，指针全可达")
        return 0
    print("FAIL 带走自检")
    for k in only_base:
        print(f"  - 少件：{k}")
    for k in only_now:
        print(f"  + 多件：{k}")
    for k in changed:
        print(f"  ~ 内容变：{k}")
    for k in miss:
        print(f"  ! 指针不可达：{k}")
    return 2


# ────────────── netcheck（承诺②「不联网」的对应物）──────────────

_NET_PAT = re.compile(
    r"\b(import\s+(socket|urllib|http|requests|httpx|ftplib|smtplib|telnetlib|aiohttp)"
    r"|from\s+(socket|urllib|http|requests|httpx)\b"
    r"|urlopen\(|requests\.(get|post)|socket\.socket)", re.I)


def cmd_netcheck(root: Path) -> int:
    hits = []
    pys = sorted(root.rglob("*.py"))
    for p in pys:
        for i, ln in enumerate(_read(p).splitlines(), 1):
            if _NET_PAT.search(ln):
                hits.append(f"{p.relative_to(root).as_posix()}:{i}  {ln.strip()[:60]}")
    if hits:
        print(f"FAIL 检出网络面 {len(hits)} 处")
        for h in hits:
            print(f"  - {h}")
        return 2
    print(f"OK 无网络面（普查 {len(pys)} 个 .py，网络导入／调用 0 处）")
    return 0


# ────────────── preflight（发行白名单机检：多一件即 fail）──────────────

WHITELIST_REL = Path("发行清单.md")


def _whitelist(root: Path) -> list:
    txt = _read(root / WHITELIST_REL)
    if "```" not in txt:
        return []
    return [ln.strip() for ln in txt.split("```")[1].splitlines() if ln.strip()]


def cmd_preflight(root: Path) -> int:
    wl = _whitelist(root)
    if not wl:
        print(f"[FAIL] 读不到白名单：{WHITELIST_REL.as_posix()}", file=sys.stderr)
        return 2
    act = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    more = sorted(set(act) - set(wl))
    less = sorted(set(wl) - set(act))
    if more:
        print(f"FAIL 多件 {len(more)} 件 —— 判据：实际 ⊆ 白名单，多一件即 fail")
        for k in more:
            print(f"  + {k}")
    if less:
        print(f"WARN 少件 {len(less)} 件（允许渐进构建）")
        for k in less:
            print(f"  - {k}")
    if not more:
        print(f"OK 白名单 {len(wl)} 件 ｜ 实际 {len(act)} 件 ｜ 无多件")
        return 0
    return 2


# ────────────── purge / audit（承诺③「本库内删除可复核」的对应物）──────────────

RECEIPT_REL = Path("12-运维/删除回执.md")
FOUR = ("本库根", "删除文件（不擦除扇区）", "不含库外与宿主侧", "自存证 ≠ 第三方公证")


def _four() -> None:
    print("四要素：" + " ｜ ".join(FOUR))


def _md5_8(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()[:8]


def _copies(root: Path, target: Path, digest8: str) -> list:
    """按**内容同一性**找库内副本（不按同名）。"""
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p == target:
            continue
        try:
            if _md5_8(p) == digest8:
                out.append(p.relative_to(root).as_posix())
        except Exception:
            continue
    return out


def cmd_purge(root: Path, target, operator: str, preview: bool, yes: bool, expect: str) -> int:
    if not target:
        print("[FAIL] 缺 --target", file=sys.stderr)
        return 3
    rel = str(target).replace("\\", "/").lstrip("/")
    tp = root / rel
    try:
        tp.resolve().relative_to(root.resolve())
    except ValueError:
        print("[FAIL] 目标越出库根", file=sys.stderr)
        return 3
    if not tp.is_file():
        print(f"[FAIL] 找不到目标：{rel}", file=sys.stderr)
        return 3
    digest8 = _md5_8(tp)
    dups = _copies(root, tp, digest8)
    if preview:
        print(f"预览（**未删除任何文件**）：{rel}")
        print(f"  内容指纹（md5 前 8 位）：{digest8}")
        print(f"  同内容库内副本 {len(dups)} 处：" + ("、".join(dups) if dups else "无"))
        print(f'  确认删除：purge --target "{rel}" --expect {digest8} --yes --operator <id>')
        print("  回执只存路径与哈希，**不含正文**。"
              "恢复备份后须重放回执或重跑 `audit`，否则删除可能随恢复回退。")
        _four()
        return 0
    if not yes:
        print("[FAIL] 未传 --yes —— preview 与 yes 禁同轮连跑，须经人看过预览再执行", file=sys.stderr)
        return 3
    if expect != digest8:
        print(f"[FAIL] 指纹不符（expect={expect or '空'} 实际={digest8}）⇒ 未先看预览，或目标已变",
              file=sys.stderr)
        return 1
    tp.unlink()
    removed = [rel]
    for d in dups:
        try:
            (root / d).unlink()
            removed.append(d)
        except Exception:
            pass
    rc = root / RECEIPT_REL
    rc.parent.mkdir(parents=True, exist_ok=True)
    fresh = not rc.is_file()
    with rc.open("a", encoding="utf-8") as f:
        if fresh:
            f.write("# 删除回执\n\n"
                    "> 只存路径与内容哈希前 8 位，**不含正文**。\n"
                    "> 用备份恢复本库后，须重放回执或重跑 `nb.py audit`，否则删除可能随恢复回退。\n\n"
                    "| 时间 | 路径 | 哈希前8位 | 同删副本数 | operator |\n"
                    "|---|---|---|---|---|\n")
        f.write(f"| {time.strftime('%Y-%m-%d %H:%M')} | {rel} | {digest8} | "
                f"{len(removed) - 1} | {operator or '未填'} |\n")
    print(f"已删除 {len(removed)} 件（文件系统级删除，不擦除扇区）")
    for r in removed:
        print(f"  - {r}")
    print(f"回执 -> {RECEIPT_REL.as_posix()}")
    print("下一步：`index` 重建索引，随后 `audit` 核验全读取路径不可达。")
    _four()
    return 0


def cmd_purge_audit(root: Path, target: str) -> int:
    rows = [l for l in _read(root / RECEIPT_REL).splitlines()
            if l.startswith("| ") and "---" not in l and "哈希前8位" not in l]
    if not rows:
        print("OK 无回执（尚无删除记录）")
        return 0
    bad, checked = [], 0
    for l in rows:
        c = [x.strip() for x in l.strip("|").split("|")]
        if len(c) < 3:
            continue
        rel, d8 = c[1], c[2]
        if target and rel != target:
            continue
        checked += 1
        if (root / rel).exists():
            bad.append(f"{rel}：路径仍在")
            continue
        hits = []
        for p in root.rglob("*"):
            if p.is_file():
                try:
                    if _md5_8(p) == d8:
                        hits.append(p.relative_to(root).as_posix())
                except Exception:
                    continue
        if hits:
            bad.append(f"{rel}：同内容副本仍可达 → {hits}")
    if bad:
        print(f"FAIL 残留 {len(bad)} 处")
        for b in bad:
            print(f"  - {b}")
        _four()
        return 1
    print(f"OK 回执 {checked} 条，全读取路径不可达")
    _four()
    return 0


# ────────────── verify ──────────────

_HOST_NAME_PAT = re.compile(r"\b(hermes|workbuddy|claude|codex|opencode|cursor|windsurf|cline|roo)\b", re.I)


def cmd_verify(root: Path) -> int:
    fails = []
    for rel in REQUIRED:
        if not (root / rel).is_file():
            fails.append(f"missing: {rel}")
    # 记录面禁宿主真名
    rec = root / "01-记录档案"
    if rec.is_dir():
        for p in rec.rglob("*.md"):
            txt = _read(p)
            for m in _HOST_NAME_PAT.finditer(txt):
                # 允许 carrier.yaml 的字段注释里出现「宿主」二字，但真名命中即报
                ctx = txt[max(0, m.start() - 20):m.end() + 20].replace("\n", " ")
                fails.append(f"host name in {p.relative_to(root).as_posix()}: …{ctx}…")
                break
    if fails:
        print("FAIL")
        for f in fails:
            print(f"  - {f}")
        return 2
    print("OK")
    return 0


# ────────────── main ──────────────

def main(argv=None) -> int:
    # --root 允许出现在子命令之后：先扫出来，再交给 argparse
    argv = list(sys.argv[1:] if argv is None else argv)
    root_val = "."
    if "--root" in argv:
        i = argv.index("--root")
        if i + 1 < len(argv):
            root_val = argv[i + 1]
            del argv[i:i + 2]
    ap = argparse.ArgumentParser(prog="nb", description="notebook-kit 工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    a = sub.add_parser("ask"); a.add_argument("query"); a.add_argument("--top-k", type=int, default=8)
    g = sub.add_parser("get"); g.add_argument("rel")
    sub.add_parser("brief")
    t = sub.add_parser("trace"); t.add_argument("query"); t.add_argument("cands", type=int); t.add_argument("reads", type=int); t.add_argument("cited", type=int)
    sub.add_parser("scan-conflicts")
    sub.add_parser("verify")
    c = sub.add_parser("carry"); c.add_argument("--write-baseline", action="store_true", dest="write_baseline")
    sub.add_parser("netcheck")
    sub.add_parser("preflight")
    pu = sub.add_parser("purge")
    pu.add_argument("--target", default="")
    pu.add_argument("--operator", default="")
    pu.add_argument("--preview", action="store_true")
    pu.add_argument("--yes", action="store_true")
    pu.add_argument("--expect", default="")
    au = sub.add_parser("audit"); au.add_argument("--target", default="")
    args = ap.parse_args(argv)

    root = Path(root_val).resolve()
    if not root.is_dir():
        print(f"[FAIL] 库根不存在：{root}", file=sys.stderr)
        return 3

    if args.cmd == "index":
        return cmd_index(root)
    if args.cmd == "ask":
        return cmd_ask(root, args.query, args.top_k)
    if args.cmd == "get":
        return cmd_get(root, args.rel)
    if args.cmd == "brief":
        return cmd_brief(root)
    if args.cmd == "trace":
        return cmd_trace(root, args.query, args.cands, args.reads, args.cited)
    if args.cmd == "scan-conflicts":
        return cmd_scan_conflicts(root)
    if args.cmd == "verify":
        return cmd_verify(root)
    if args.cmd == "carry":
        return cmd_carry(root, args.write_baseline)
    if args.cmd == "netcheck":
        return cmd_netcheck(root)
    if args.cmd == "preflight":
        return cmd_preflight(root)
    if args.cmd == "purge":
        return cmd_purge(root, args.target, args.operator, args.preview, args.yes, args.expect)
    if args.cmd == "audit":
        return cmd_purge_audit(root, args.target)
    return 3


for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if __name__ == "__main__":
    sys.exit(main())
