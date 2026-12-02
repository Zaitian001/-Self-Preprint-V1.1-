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
        math_protected
    )

    for idx, token in enumerate(protected_tokens):
        math_wrapped = math_wrapped.replace(f"__MATH_PROTECTED_{idx}__", token)

    return math_wrapped


def sanitize_latex_math(md_body: str) -> str:
    """
    全面清洗 Markdown 中的 LaTeX 公式：
    1. 将含有 \\tag{N} 的 $$ ... $$ 替换为 \\begin{equation} ... \\end{equation}，避免 XeLaTeX 报错。
    2. 对行间公式与行内公式内部的所有裸中文字符自动添加 \\text{} 包裹。
    3. 清理正文中可能残留的 Emoji 字符，防止期刊排版出现缺字警告。
    4. 修复 XeLaTeX 下 \\boldsymbol 和 \\bm 处理希腊字母时的报错。
    """
    md_body = md_body.replace("🛡️", "").replace("📄", "").replace("✅", "")

    # --- 修复代码：将 \boldsymbol 和 \bm 统一替换为 \symbfit ---
    md_body = re.sub(r"\\boldsymbol\s*\{", r"\\symbfit{", md_body)  # 处理 \boldsymbol{\Gamma}
    md_body = re.sub(r"\\boldsymbol\s*\\", r"\\symbfit\\", md_body) # 处理 \boldsymbol\Gamma
    
    md_body = re.sub(r"\\bm\s*\{", r"\\symbfit{", md_body)          # 处理 \bm{\lambda}
    md_body = re.sub(r"\\bm\s*\\", r"\\symbfit\\", md_body)         # 处理 \bm\lambda
    # -----------------------------------------------

    def replace_double_dollar(match):
        eq_content = wrap_cjk_in_math_segment(match.group(1).strip())
        if r"\tag" in eq_content:
            return f"\n\\begin{{equation}}\n{eq_content}\n\\end{{equation}}\n"
        return f"\n$$\n{eq_content}\n$$\n"

    text = re.sub(r"\$\$\s*\n?(.*?)\n?\s*\$\$", replace_double_dollar, md_body, flags=re.DOTALL)

    def replace_env_math(match):
        env_name = match.group(1)
        inner = wrap_cjk_in_math_segment(match.group(2))
        return f"\\begin{{{env_name}}}{inner}\\end{{{env_name}}}"

    text = re.sub(
        r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?)\}(.*?)\\end\{\1\}",
        replace_env_math,
        text,
        flags=re.DOTALL
    )

    def replace_bracket_math(match):
        inner = wrap_cjk_in_math_segment(match.group(1))
        return f"\\[{inner}\\]"

    text = re.sub(r"\\\[(.*?)\\\]", replace_bracket_math, text, flags=re.DOTALL)

    def replace_inline_dollar(match):
        inner = wrap_cjk_in_math_segment(match.group(1))
        return f"${inner}$"

    text = re.sub(r"(?<!\\)(?<!\$)\$(?!\$)([^\n$]+?)(?<!\\)(?<!\$)\$(?!\$)", replace_inline_dollar, text)

    def replace_paren_math(match):
        inner = wrap_cjk_in_math_segment(match.group(1))
        return f"\\({inner}\\)"

    text = re.sub(r"\\\((.*?)\\\)", replace_paren_math, text, flags=re.DOTALL)

    return text
   

def strip_duplicate_leading_title(body: str, title: str) -> str:
    """避免 Pandoc 渲染标题后正文第一行再重复打印一遍大标题"""
    lines = body.lstrip().split("\n")
    if not lines:
        return body
    first_line = lines[0].strip()
    if first_line.startswith("# "):
        heading_text = first_line[2:].strip()
        if heading_text.lower() == title.strip().lower():
            return "\n".join(lines[1:]).lstrip()
    return body


def load_currency_data(paper_id: str) -> dict:
    """从 CURRENCY_REGISTRY 加载防伪存证数据"""
    json_path = REGISTRY_DIR / f"{paper_id}.json"
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"⚠️ 读取存证 JSON 失败: {json_path} ({e})")
    return {"serial": paper_id, "hash": "N/A"}


def build_latex_header(has_cjk: bool) -> str:
    """构建期刊级 XeLaTeX 导言区配置（含 hyperref 与 xeCJK）"""
    cjk_block = r"""
\usepackage{xeCJK}
\xeCJKsetup{CJKmath=true}
\IfFontExistsTF{Noto Serif CJK SC}{
  \setCJKmainfont{Noto Serif CJK SC}[AutoFakeBold=2.0, AutoFakeSlant=0.2]
}{
  \IfFontExistsTF{Noto Sans CJK SC}{
    \setCJKmainfont{Noto Sans CJK SC}[AutoFakeBold=2.0, AutoFakeSlant=0.2]
  }{
    \setCJKmainfont{WenQuanYi Zen Hei}[AutoFakeBold=2.0]
  }
}
\IfFontExistsTF{Noto Sans CJK SC}{
  \setCJKsansfont{Noto Sans CJK SC}[AutoFakeBold=2.0]
}{}
""" if has_cjk else r"""
\usepackage{xeCJK}
\xeCJKsetup{CJKmath=true}
\IfFontExistsTF{Noto Sans CJK SC}{
  \setCJKmainfont{Noto Sans CJK SC}[AutoFakeBold=2.0]
}{}
"""

    # ================= 关键修改开始 =================
    # 将古希腊语字体块定义放在 return 外面
    greek_font_block = r"""
% 设置支持古希腊语的主字体
\IfFontExistsTF{Noto Serif}{
  \setmainfont{Noto Serif}[Script=Greek]
}{
  \IfFontExistsTF{Liberation Serif}{
    \setmainfont{Liberation Serif}[Script=Greek]
  }{
    \IfFontExistsTF{DejaVu Serif}{
      \setmainfont{DejaVu Serif}[Script=Greek]
    }{
      % 最后的回退选项，如果以上字体都不存在
      \setmainfont{FreeSerif}[Script=Greek]
    }
  }
}
"""
    # ================= 关键修改结束 =================

    # 在 return 中安全地引用 {greek_font_block}
    return rf"""
\usepackage{{amsmath, amssymb, amsthm, bm, mathtools}}
\usepackage{{booktabs, array, longtable, tabularx}}
\usepackage{{graphicx, float, caption}}
\usepackage{{xcolor}}
\usepackage{{fancyhdr}}
\usepackage{{microtype}}
{cjk_block}
{greek_font_block}  <-- 注意这里，直接引用变量
\usepackage{{hyperref}}

\hypersetup{{
  colorlinks=true,
  linkcolor=blue!60!black,
  citecolor=blue!60!black,
  urlcolor=blue!65!black
}}

\setlength{{\parskip}}{{0.45em}}
\setlength{{\parindent}}{{0pt}}
\allowdisplaybreaks[4]
\renewcommand{{\arraystretch}}{{1.25}}

\pagestyle{{fancy}}
\fancyhf{{}}
\fancyfoot[C]{{\small\thepage}}
\renewcommand{{\headrulewidth}}{{0pt}}
\fancypagestyle{{plain}}{{
  \fancyhf{{}}
  \fancyfoot[C]{{\small\thepage}}
  \renewcommand{{\headrulewidth}}{{0pt}}
}}
"""


def build_final_page_proof_latex(
    paper_id: str,
    title: str,
    author: str,
    date_str: str,
    currency_data: dict
) -> str:
    """
    生成置于 PDF 最后单独一页的轻量化防伪存证附录：
    不嵌入图片以大幅减小 PDF 体积，而是提供纸币水印图像与存证 JSON 的 GitHub 仓库直链。
    """
    serial = currency_data.get("serial", paper_id)
    paper_hash = currency_data.get("hash", "N/A")
    gen_at = currency_data.get("generated_at", date_str)

    verify_url = f"{SITE_URL}/preprints/{paper_id}.html"
    watermark_repo_url = f"{REPO_URL}/blob/main/CURRENCY_REGISTRY/{paper_id}.jpg"
    json_repo_url = f"{REPO_URL}/blob/main/CURRENCY_REGISTRY/{paper_id}.json"

    gyro = currency_data.get("gyroscopic_frame", {})
    coords = gyro.get("coordinates", {})
    prec_deg = gyro.get("precession_angle_deg", "N/A")
    guiju = currency_data.get("gui_ju_engine", {})
    geom_salt = guiju.get("geometric_salt", "N/A")

    def tex_escape(s: str) -> str:
        s = str(s)
        for ch, rep in [
            ("\\", "\\textbackslash{}"),
            ("&", "\\&"),
            ("%", "\\%"),
            ("$", "\\$"),
            ("#", "\\#"),
            ("_", "\\_"),
            ("{", "\\{"),
            ("}", "\\}"),
            ("~", "\\textasciitilde{}"),
            ("^", "\\textasciicircum{}"),
        ]:
            s = s.replace(ch, rep)
        return s

    safe_title = tex_escape(title)
    safe_author = tex_escape(author)
    safe_serial = tex_escape(serial)
    safe_hash = tex_escape(paper_hash)
    safe_salt = tex_escape(geom_salt)
    safe_date = tex_escape(gen_at)

    coord_line = ""
    if coords:
        coord_line = (
            rf"\textbf{{Gyroscopic Coordinates:}} & "
            rf"\texttt{{({coords.get('x', 0)}, {coords.get('y', 0)}, {coords.get('z', 0)})}} "
            rf"(Precession: {tex_escape(str(prec_deg))}$^\circ$) \\[0.55em]"
        )

    return rf"""
\clearpage
\thispagestyle{{empty}}
\vspace*{{\fill}}
\begin{{center}}
  {{\Large\bfseries Physical Proof of Existence \& Cryptographic Watermark}} \\[0.45em]
  {{\small\color{{gray}} Self-Preprint Decentralized Academic Archive Verification Sheet}}
\end{{center}}

\vspace{{1.0em}}
\noindent\rule{{\textwidth}}{{0.8pt}}
\vspace{{0.8em}}

\begin{{tabularx}}{{\textwidth}}{{@{{}}l X@{{}}}}
\textbf{{Manuscript Title:}} & {safe_title} \\[0.55em]
\textbf{{Author:}} & {safe_author} \\[0.55em]
\textbf{{Timestamp (UTC):}} & {safe_date} \\[0.55em]
\textbf{{Banknote Serial:}} & \texttt{{{safe_serial}}} \\[0.55em]
\textbf{{Paper SHA-256:}} & {{\small\texttt{{{safe_hash}}}}} \\[0.55em]
\textbf{{Geometric Salt:}} & {{\small\texttt{{{safe_salt}}}}} \\[0.55em]
{coord_line}
\textbf{{Preprint Web Page:}} & \url{{{verify_url}}} \\[0.55em]
\textbf{{Watermark Image URL:}} & \url{{{watermark_repo_url}}} \\[0.55em]
\textbf{{Proof JSON URL:}} & \url{{{json_repo_url}}} \\
\end{{tabularx}}

\vspace{{1.0em}}
\noindent\rule{{\textwidth}}{{0.5pt}}
\begin{{center}}
  {{\footnotesize\itshape
    To maintain a lightweight manuscript PDF suitable for journal submission, the high-resolution\\
    banknote watermark image is archived in the repository at the URL listed above.\\[0.4em]
    \copyright\ {datetime.now().year} {safe_author} $\cdot$ Self-Preprint Archive
  }}
\end{{center}}
\vspace*{{\fill}}
"""


def should_build_pdf(md_path: Path) -> bool:
    """判断是否需要重新编译 PDF"""
    paper_id = md_path.stem
    output_pdf_path = OUTPUT_PDF_DIR / f"{paper_id}.pdf"

    if not output_pdf_path.exists():
        return True

    pdf_mtime = output_pdf_path.stat().st_mtime
    if md_path.stat().st_mtime > pdf_mtime:
        return True

    json_path = REGISTRY_DIR / f"{paper_id}.json"
    if json_path.exists() and json_path.stat().st_mtime > pdf_mtime:
        return True

    return False


def build_pdf(md_path: Path, include_proof: bool = True) -> bool:
    """单篇 PDF 编译（第 1 页直接开始正文，末页单页附加轻量化存证信息与仓库链接）"""
    paper_id = md_path.stem
    output_path = OUTPUT_PDF_DIR / f"{paper_id}.pdf"
    OUTPUT_PDF_DIR.mkdir(parents=True, exist_ok=True)

    with open(md_path, "r", encoding="utf-8") as f:
        raw_content = f.read()

    meta, body = extract_metadata_and_body(raw_content)
    title = meta.get("title", paper_id)
    author = extract_author(meta)
    date_str = str(meta.get("date", datetime.now().strftime("%Y-%m-%d")))

    cleaned_body = strip_duplicate_leading_title(body, title)
    sanitized_body = sanitize_latex_math(cleaned_body)

    has_cjk = bool(re.search(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]", raw_content))

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_dir_path = Path(tmp_dir)
        tmp_md_path = tmp_dir_path / f"{paper_id}_clean.md"
        header_tex_path = tmp_dir_path / "header.tex"
        after_body_tex_path = tmp_dir_path / "after_body.tex"

        with open(tmp_md_path, "w", encoding="utf-8") as f:
            f.write(sanitized_body)

        with open(header_tex_path, "w", encoding="utf-8") as f:
            f.write(build_latex_header(has_cjk))

        cmd = [
            "pandoc",
            str(tmp_md_path),
            "--from=markdown+tex_math_dollars+tex_math_single_backslash+pipe_tables+grid_tables+fenced_code_blocks",
            "--pdf-engine=xelatex",
            "-H", str(header_tex_path),
            "-V", "documentclass=article",
            "-V", "geometry:margin=1in",
            "-V", "fontsize=11pt",
            "-V", f"title={title}",
            "-V", f"author={author}",
            "-V", f"date={date_str}",
            f"--resource-path=.:{PREPRINTS_DIR}:{PREPRINTS_DIR / 'images'}",
            "-o", str(output_path)
        ]

        if include_proof:
            currency_data = load_currency_data(paper_id)
            proof_tex = build_final_page_proof_latex(
                paper_id=paper_id,
                title=title,
                author=author,
                date_str=date_str,
                currency_data=currency_data
            )
            with open(after_body_tex_path, "w", encoding="utf-8") as f:
                f.write(proof_tex)
            cmd.extend(["-A", str(after_body_tex_path)])

        mode_label = "轻量化期刊投稿版 + 末页单页存证链接" if include_proof else "纯正稿期刊投稿版 (无存证页)"
        print(f"📄 正在编译 PDF [{mode_label}]: {paper_id}")

        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=180
            )
            size_kb = output_path.stat().st_size / 1024
            print(f"✅ PDF 生成成功: {output_path} ({size_kb:.1f} KB)")
            return True
        except subprocess.TimeoutExpired:
            print(f"❌ PDF 编译超时 (180s): {paper_id}")
            return False
        except subprocess.CalledProcessError as e:
            print(f"❌ PDF 编译失败: {paper_id}")
            if e.stdout:
                print(f"   STDOUT:\n{e.stdout[-1000:]}")
            if e.stderr:
                print(f"   STDERR:\n{e.stderr[-1500:]}")
            return False


def main():
    """增量或按需编译 PDF 论文"""
    if not shutil.which("pandoc"):
        print("❌ pandoc 未安装，请先安装: sudo apt-get install pandoc texlive-xetex fonts-noto-cjk")
        sys.exit(1)

    args = sys.argv[1:]
    force_rebuild = "--force" in args
    include_proof = "--no-proof" not in args
    file_args = [a for a in args if not a.startswith("--") and a.endswith(".md")]

    if file_args:
        target_files = [Path(p).resolve() for p in file_args]
    else:
        target_files = sorted([Path(p) for p in glob.glob(str(PREPRINTS_DIR / "*.md"))])

    if not target_files:
        print("ℹ️ 未找到符合要求的 .md 论文，跳过 PDF 生成。")
        return

    if not file_args and not force_rebuild:
        files_to_build = [f for f in target_files if should_build_pdf(f)]
        skipped_count = len(target_files) - len(files_to_build)
        if skipped_count > 0:
            print(f"⚡ [增量模式] 已跳过 {skipped_count} 篇未变更的论文 PDF。")
    else:
        files_to_build = target_files

    if not files_to_build:
        print("🎉 所有 PDF 均已是最新状态，无需重新生成！")
        return

    print(f"📂 准备为 {len(files_to_build)} 篇论文生成 PDF...\n")

    success_count = 0
    for md_path in files_to_build:
        if build_pdf(md_path, include_proof=include_proof):
            success_count += 1
        print("-" * 40)

    print(f"\n📊 总结：成功生成 {success_count}/{len(files_to_build)} 个 PDF 文件。")
    if success_count < len(files_to_build):
        print("⚠️ 部分 PDF 生成失败，请检查日志。")
        sys.exit(1)


if __name__ == "__main__":
    main()
