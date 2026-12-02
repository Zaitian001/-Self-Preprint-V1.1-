#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Self-Preprint Journal-Grade Lightweight PDF Generator (V2.2)
特性：
1. 完美支持数学公式及下标中的中文字符渲染（如金、木、水、火、土），自动启用 xeCJK CJKmath=true 并自动包裹裸中文为 \\text{}。
2. 期刊投稿级排版：第 1 页直接为标题、作者与正文，无冗余前置封面与破坏版面的全局目录。
3. 轻量化末页单页存证：不嵌入大体积纸币图像，改为提供纸币水印图像与存证 JSON 的 GitHub 仓库直链及 SHA-256 哈希，大幅减小 PDF 体积。
4. 支持命令行参数：
   - 指定单个或多个 .md 文件：python scripts/generate_pdf.py PREPRINTS/DW58553921.md
   - --force：强制重新编译所有 PDF（忽略时间戳缓存）
   - --no-proof：生成纯正文期刊投稿版（不附加末页存证）
"""

import os
import sys
import json
import re
import subprocess
import glob
import tempfile
import shutil
from pathlib import Path
from datetime import datetime

# 路径配置
BASE_DIR = Path(__file__).resolve().parent.parent
PREPRINTS_DIR = BASE_DIR / "PREPRINTS"
REGISTRY_DIR = BASE_DIR / "CURRENCY_REGISTRY"
OUTPUT_PDF_DIR = BASE_DIR / "public" / "pdf"
SITE_URL = os.getenv("SITE_URL", "https://Zaitian001.github.io/-Self-Preprint-V1.1-").rstrip("/")


def detect_repo_url() -> str:
    """获取 GitHub 仓库基础 URL（优先读取 REPO_URL 环境变量，其次尝试 git remote）"""
    env_url = os.getenv("REPO_URL", "").strip().rstrip("/")
    if env_url:
        return env_url
    try:
        res = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=5
        )
        if res.returncode == 0:
            remote = res.stdout.strip()
            if remote.startswith("git@github.com:"):
                remote = "https://github.com/" + remote[len("git@github.com:"):]
            if remote.endswith(".git"):
                remote = remote[:-4]
            if remote.startswith("http"):
                return remote.rstrip("/")
    except Exception:
        pass
    return "https://github.com/Zaitian001/-Self-Preprint-V1.1-"


REPO_URL = detect_repo_url()


def extract_metadata_and_body(md_content: str):
    """提取 YAML Frontmatter 元数据并返回剥离了 Frontmatter 的正文"""
    content = md_content.replace("\r\n", "\n")
    meta = {}

    pattern = r"^---\s*\n(.*?)\n---\s*\n"
    match = re.search(pattern, content, re.DOTALL)

    if match:
        yaml_str = match.group(1)
        body = content[match.end():]
        for line in yaml_str.split("\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                k = k.strip()
                v = v.strip().strip("\"'")
                meta[k] = v
    else:
        body = content

    return meta, body


def extract_author(meta: dict) -> str:
    """从 meta 中提取作者字符串"""
    author = meta.get("author", meta.get("authors", "Baoliin (Zaitian) Wu"))
    if isinstance(author, list):
        return ", ".join(author)
    return str(author)


def wrap_cjk_in_math_segment(math_str: str) -> str:
    """
    扫描单段 LaTeX 数学表达式内部，将所有未包裹在 \\text{...} / \\mbox{...} / \\mathrm{...}
    中的连续中文字符（如 金、木、水、火、土 等）自动包裹为 \\text{...}，
    防止 XeLaTeX 数学模式下丢失中文下标或符号。
    """
    protected_tokens = []

    def protect_cmd(m):
        idx = len(protected_tokens)
        protected_tokens.append(m.group(0))
        return f"__MATH_PROTECTED_{idx}__"

    math_protected = re.sub(
        r"\\(?:text|mbox|textrm|textbf|textsf|mathrm|mathbf)\{(?:[^{}]|\{[^{}]*\})*\}",
        protect_cmd,
        math_str
    )

    math_wrapped = re.sub(
        r"([\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+)",
        r"\\text{\1}",
