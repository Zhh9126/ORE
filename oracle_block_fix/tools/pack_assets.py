#!/usr/bin/env python3
"""tools/pack_assets.py: build the marketplace submission packages.

Produces, under ``dist/marketplace/``:

    skills/<skill>.zip      one package per capability skill (WorkBuddy 技能)
    INDEX.md                submission checklist (what to upload, where)
    manifest.json           machine-readable inventory (capability -> skill/tool)
    mcp.json                client-side MCP config (stdio + http examples)
    connector-meta.json     connector submission template

Only files needed at runtime are zipped (no __pycache__, no .pyc).

Usage::

    python tools/pack_assets.py                # build
    python tools/pack_assets.py --out /tmp/pk  # custom output
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import constants as C          # noqa: E402
from core.capabilities import CAPABILITIES  # noqa: E402
from mcp import spec as S                # noqa: E402

SKILLS_DIR = os.path.join(ROOT, "skills")
SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache"}


def zip_skill(skill_dir: str, target: str) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for base, dirs, files in os.walk(skill_dir):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in sorted(files):
                if name.endswith(".pyc"):
                    continue
                full = os.path.join(base, name)
                rel = os.path.relpath(full, os.path.dirname(skill_dir))
                zf.write(full, rel.replace(os.sep, "/"))


def mcp_config_snippet() -> dict:
    return {
        "mcpServers": {
            "aidbm": {
                "command": "/opt/aidbm/dist/aidbm",
                "args": ["mcp"],
                "env": {"AIDBM_HOME": "/opt/aidbm"},
            }
        }
    }


def mcp_config_http() -> dict:
    return {
        "mcpServers": {
            "aidbm": {
                "type": "streamableHttp",
                "url": "https://<your-domain>/mcp",
                "headers": {"Authorization": "Bearer <token>"},
            }
        }
    }


def connector_meta() -> dict:
    """Submission template - field names follow the current platform form.

    Marked as a template on purpose: the open-platform form is the authority,
    so verify each field before submitting instead of trusting this file.
    """
    tools = S.build_tools()
    return {
        "_note": "TEMPLATE - verify every field against the open-platform "
                 "submission form before uploading.",
        "name": "aidbm",
        "display_name": "AIDBM 多引擎数据恢复",
        "display_name_en": "AIDBM Multi-Engine Data Recovery",
        "description": "Oracle / MySQL / PostgreSQL / 金仓 / 达梦 与 Linux 文件系统的"
                       "文件级灾难恢复：坏块修复、误删行找回、WAL/binlog 挖掘、"
                       "无字典取证。输出 CSV/JSON 证据并自动落台账。",
        "description_en": "File-level disaster recovery for Oracle, MySQL, "
                          "PostgreSQL, KingBase, DM and Linux filesystems.",
        "version": C.VERSION,
        "category": "database-recovery",
        "author": "AIDBM",
        "homepage": "https://<your-domain>/",
        "privacy_policy_url": "https://<your-domain>/privacy",
        "support_contact": "<email or IM group>",
        "icon": "assets/aidbm.svg",
        "transport": {
            "type": "streamableHttp",
            "url": "https://<your-domain>/mcp",
            "sse_url": "https://<your-domain>/sse",
            "health_url": "https://<your-domain>/healthz",
            "auth_mode": "bearer",
            "timeout_seconds": 30,
        },
        "tools_count": len(tools),
        "tools": [t["name"] for t in tools],
        "data_handling": {
            "files_leave_host": False,
            "writes_source_disk": False,
            "requires_user_confirmation_for": [
                t["name"] for t in tools
                if t["annotations"].get("destructiveHint")
            ],
        },
        "platforms": ["linux"],
    }


def index_md(rows) -> str:
    lines = [
        "# AIDBM 上架包清单（自动生成）",
        "",
        "版本：%s　能力：%d　MCP 工具：%d" % (
            C.VERSION, len(rows), len(S.build_tools())),
        "",
        "| 技能包 | 能力 | MCP 工具 | 大小 |",
        "|--------|------|----------|------|",
    ]
    for row in rows:
        lines.append("| `%s` | `%s` | `%s` | %.1f KB |" % (
            os.path.basename(row["zip"]), row["capability"] or "（路由）",
            row["mcp_tool"] or "—", row["size"] / 1024.0))
    lines += [
        "",
        "## 提交顺序",
        "",
        "1. 先提交 `connector-meta.json`（连接器），拿到正式 HTTPS 域名与 token。",
        "2. 再逐个提交 `skills/*.zip`（技能），描述与 `SKILL.md` frontmatter 一致。",
        "3. 每个资产的图标按平台要求单独上传（不打包进 zip）。",
        "",
        "详细字段、审核清单与避坑说明见 `docs/AIDBM_WorkBuddy_上架指导.md`。",
        "",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="package AIDBM marketplace assets")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist", "marketplace"))
    args = ap.parse_args(argv)

    if not os.path.isdir(SKILLS_DIR):
        sys.stderr.write("skills/ missing - run tools/gen_skills.py first\n")
        return 1

    out_skills = os.path.join(args.out, "skills")
    os.makedirs(out_skills, exist_ok=True)
    rows = []
    for cap in CAPABILITIES:
        skill = "aidbm-" + cap["id"].replace(".", "-")
        src = os.path.join(SKILLS_DIR, skill)
        if not os.path.isdir(src):
            sys.stderr.write("missing skill dir: %s\n" % src)
            return 1
        target = os.path.join(out_skills, skill + ".zip")
        zip_skill(src, target)
        dual = S.STANDARD_TO_DUAL.get(cap["id"], "")
        rows.append({"capability": cap["id"],
                     "mcp_tool": S.tool_name(dual) if dual else "",
                     "zip": target,
                     "size": os.path.getsize(target)})

    # Hand-written skills that are not 1:1 with a capability (the router).
    handled = {"aidbm-" + c["id"].replace(".", "-") for c in CAPABILITIES}
    for entry in sorted(os.listdir(SKILLS_DIR)):
        path = os.path.join(SKILLS_DIR, entry)
        if entry in handled or not os.path.isfile(
                os.path.join(path, "SKILL.md")):
            continue
        target = os.path.join(out_skills, entry + ".zip")
        zip_skill(path, target)
        rows.append({"capability": "", "mcp_tool": "",
                     "zip": target, "size": os.path.getsize(target)})

    with open(os.path.join(args.out, "mcp.json"), "w", encoding="utf-8") as fh:
        json.dump({"stdio": mcp_config_snippet(),
                   "http": mcp_config_http()}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    with open(os.path.join(args.out, "connector-meta.json"), "w",
              encoding="utf-8") as fh:
        json.dump(connector_meta(), fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    manifest = os.path.join(SKILLS_DIR, "manifest.json")
    if os.path.exists(manifest):
        shutil.copyfile(manifest, os.path.join(args.out, "manifest.json"))
    icon = os.path.join(ROOT, "assets", "aidbm.svg")
    if os.path.exists(icon):
        os.makedirs(os.path.join(args.out, "assets"), exist_ok=True)
        shutil.copyfile(icon, os.path.join(args.out, "assets", "aidbm.svg"))
    with open(os.path.join(args.out, "INDEX.md"), "w", encoding="utf-8") as fh:
        fh.write(index_md(rows))

    sys.stdout.write("packaged %d skill(s) + connector template into %s\n"
                     % (len(rows), os.path.relpath(args.out, ROOT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
