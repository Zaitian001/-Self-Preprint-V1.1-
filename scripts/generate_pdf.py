#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-Preprint Journal-Grade PDF Generator (V2.1‑Lightweight RAW FIX)
修复两项：
1. 所有LaTeX字符串使用 r"" 原始字符串，规避 \u unicodeescape 语法报错
2. 导入 hyperref 包，修复 \hypersetup Undefined control sequence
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

BASE_DIR = Path(__file__).resolve().parent.parent
PREPRINTS_DIR = BASE_DIR / "PREPRINTS"
REGISTRY_DIR = BASE_DIR / "CURRENCY_REGISTRY"
OUTPUT_PDF_DIR = BASE_DIR / "public" / "pdf"
SITE_URL = os.getenv("SITE_URL", "https://Zaitian001.github.io/-Self-Preprint-V1.1-").rstrip("/")


def extract_metadata_and_body(md_content: str):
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
    author = meta.get("author", meta.get("authors", "Baoliin (Zaitian) Wu"))
    if isinstance(author, list):
        return ", ".join(author)
    return str(author)


def wrap_cjk_in_math_segment(math_str: str) -> str:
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
    md_body = md_body.replace("🛡️", "").replace("📄", "").replace("✅", "")

    def replace_double_dollar(match):
        eq_content = wrap_cjk_in_math_segment(match.group(1).strip())
        if r"\tag" in eq_content:
            return r"\n\begin{equation}\n" + eq_content + r"\n\end{equation}\n"
        return r"\n$$\n" + eq_content + r"\n$$\n"

    text = re.sub(r"\$\$\s*\n?(.*?)\n?\s*\$\$", replace_double_dollar, md_body, flags=re.DOTALL)

    def replace_env_math(match):
        env_name = match.group(1)
        inner = wrap_cjk_in_math_segment(match.group(2))
        return rf"\begin{{{env_name}}}{inner}\end{{{env_name}}}"

    text = re.sub(
        r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?)\}(.*?)\\end\{\1\}",
        replace_env_math,
        text,
        flags=re.DOTALL
    )

    def replace_bracket_math(match):
        inner = wrap_cjk_in_math_segment(match.group(1))
        return rf"\[{inner}\]"

    text = re.sub(r"\\\[(.*?)\\\]", replace_bracket_math, text, flags=re.DOTALL)

    def replace_inline_dollar(match):
        inner = wrap_cjk_in_math_segment(match.group(1))
        return f"${inner}$"

    text = re.sub(r"(?<!\\)(?<!\$)\$(?!\$)([^\n$]+?)(?<!\\)(?<!\$)\$(?!\$)", replace_inline_dollar, text)

    def replace_paren_math(match):
        inner = wrap_cjk_in_math_segment(match.group(1))
        return rf"\({inner}\)"

    text = re.sub(r"\\\((.*?)\\\)", replace_paren_math, text, flags=re.DOTALL)
    return text


def strip_duplicate_leading_title(body: str, title: str) -> str:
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
    json_path = REGISTRY_DIR / f"{paper_id}.json"
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"⚠️ 读取存证 JSON 失败: {json_path} ({e})")
    return {"serial": paper_id, "hash": "N/A"}


def build_latex_header(has_cjk: bool) -> str:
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
    return rf"""
\usepackage{{amsmath, amssymb, amsthm, bm, mathtools}}
\usepackage{{booktabs, array, longtable, tabularx}}
\usepackage{{graphicx, float, caption}}
\usepackage{{xcolor}}
\usepackage{{fancyhdr}}
\usepackage{{microtype}}
\usepackage{{url}}
\usepackage{{hyperref}}
{cjk_block}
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
    currency_data: dict,
    watermark_img_path: Path | None
) -> str:
    serial = currency_data.get("serial", paper_id)
    paper_hash = currency_data.get("hash", "N/A")
    gen_at = currency_data.get("generated_at", date_str)
    verify_url = f"{SITE_URL}/preprints/{paper_id}.html"
    watermark_public_url = f"{SITE_URL}/currency_registry/{paper_id}.jpg"

    gyro = currency_data.get("gyroscopic_frame", {})
    coords = gyro.get("coordinates", {})
    prec_deg = gyro.get("precession_angle_deg", "N/A")
    guiju = currency_data.get("gui_ju_engine", {})
    geom_salt = guiju.get("geometric_salt", "N/A")

    def tex_escape(s: str) -> str:
        s = str(s)
        mapping = [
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
        ]
        for ch, rep in mapping:
            s = s.replace(ch, rep)
        return s

    safe_title = tex_escape(title)
    safe_author = tex_escape(author)
    safe_serial = tex_escape(serial)
    safe_hash = tex_escape(paper_hash)
    safe_salt = tex_escape(geom_salt)
    safe_date = tex_escape(gen_at)
    safe_watermark_url = tex_escape(watermark_public_url)

    coord_line = ""
    if coords:
        coord_line = (
            rf"\textbf{{Gyroscopic Coordinates:}} & "
            rf"\texttt{{({coords.get('x', 0)}, {coords.get('y', 0)}, {coords.get('z', 0)})}} "
            rf"(Precession: {tex_escape(str(prec_deg))}$^\circ$) \\\\"
        )

    return rf"""
\clearpage
\thispagestyle{{empty}}
\vspace*{{\fill}}
\begin{{center}}
  {{\Large\bfseries Physical Proof of Existence \& Cryptographic Watermark}} \\[0.4em]
  {{\small\color{{gray}} Self-Preprint Decentralized Academic Archive Verification Sheet}}
\end{{center}}
\vspace{{0.6em}}
\noindent\rule{{\textwidth}}{{0.8pt}}
\vspace{{0.5em}}
\begin{{tabularx}}{{\textwidth}}{{@{{}}l X@{{}}}}
\textbf{{Manuscript Title:}} & {safe_title} \\[0.35em]
\textbf{{Author:}} & {safe_author} \\[0.35em]
\textbf{{Timestamp (UTC):}} & {safe_date} \\[0.35em]
\textbf{{Banknote Serial:}} & \texttt{{{safe_serial}}} \\[0.35em]
\textbf{{Paper SHA-256:}} & {{\small\texttt{{{safe_hash}}}}} \\[0.35em]
\textbf{{Geometric Salt:}} & {{\small\texttt{{{safe_salt}}}}} \\[0.35em]
{coord_line}
\textbf{{Verification URL:}} & \url{{{verify_url}}} \\[0.35em]
\textbf{{Cryptographic Banknote Watermark Image:}} & \url{{{safe_watermark_url}}} \\
\end{{tabularx}}

\vspace{{0.6em}}
\noindent\rule{{\textwidth}}{{0.5pt}}
\begin{{center}}
  {{\footnotesize\itshape
    This single‑page archival certificate is appended automatically at the end of the manuscript.\\
    Note: Banknote watermark image is NOT embedded inside PDF, access via above public URL.\\
    \copyright\ {datetime.now().year} {safe_author} $\cdot$ Self‑Preprint Archive
  }}
\end{{center}}
\vspace*{{\fill}}
"""


def should_build_pdf(md_path: Path) -> bool:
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
            f"--resource-path=.:{PREPRINTS_DIR}:{PREPRINTS_DIR / 'images'}:{REGISTRY_DIR}",
            "-o", str(output_path)
        ]
        if include_proof:
            currency_data = load_currency_data(paper_id)
            watermark_jpg = REGISTRY_DIR / f"{paper_id}.jpg"
            proof_tex = build_final_page_proof_latex(
                paper_id=paper_id,
                title=title,
                author=author,
                date_str=date_str,
                currency_data=currency_data,
                watermark_img_path=watermark_jpg if watermark_jpg.exists() else None
            )
            with open(after_body_tex_path, "w", encoding="utf-8") as f:
                f.write(proof_tex)
            cmd.extend(["-A", str(after_body_tex_path)])

        mode_label = "期刊投稿版 + 末页单页轻量化存证(图片仅URL)" if include_proof else "纯正稿期刊投稿版 (无存证页)"
        print(f"📄 正在编译 PDF [{mode_label}]: {paper_id}")
        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=180
            )
            print(f"✅ PDF 生成成功: {output_path}")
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
