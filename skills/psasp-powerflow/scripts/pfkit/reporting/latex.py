"""Publication-ready LaTeX booktabs three-line table generator (IEEE / SCI / Chinese journals).

Pure text formatting from verified numerical results; zero plotting or external dependencies.
"""
from __future__ import annotations

import math
from pathlib import Path
import re

_LABEL_BAD_RE = re.compile(r"[^A-Za-z0-9:_-]+")
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_TEX_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "[": r"{[}",
    "]": r"{]}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
    "|": r"\textbar{}",
    "°": r"$^{\circ}$",
    "Δ": r"$\Delta$",
    "±": r"$\pm$",
    "∠": r"$\angle$",
    "Ω": r"$\Omega$",
    "μ": r"$\mu$",
    "≤": r"$\le$",
    "≥": r"$\ge$",
    "×": r"$\times$",
    "²": r"$^{2}$",
    "³": r"$^{3}$",
    "∞": r"$\infty$",
    "—": r"---",
    "–": r"--",
    "−": r"$-$",
}


def escape_tex(value) -> str:
    """Escape LaTeX special characters and common scientific Unicode glyphs cleanly."""
    if value is None:
        return "---"
    if isinstance(value, float):
        if math.isnan(value):
            return "---"
        if math.isinf(value):
            return r"$\infty$" if value > 0 else r"$-\infty$"
        if value == 0.0:
            return "0.0"
    text = " ".join(part.strip() for part in _XML_ILLEGAL_RE.sub("", str(value)).splitlines() if part.strip())
    return "".join(_TEX_MAP.get(ch, ch) for ch in text)


def booktabs_table(
    headers: list[str],
    rows: list[list],
    *,
    caption: str,
    label: str,
    colspec: str | None = None,
    note: str | None = None,
) -> str:
    """Format a single LaTeX table using booktabs (\\toprule / \\midrule / \\bottomrule)."""
    if not headers:
        raise ValueError("表格表头不能为空")
    ncols = len(headers)
    if colspec is None:
        colspec = "l" + "r" * max(0, ncols - 1) if ncols > 1 else "c"
    safe_label = _LABEL_BAD_RE.sub("_", str(label or "tab:data")).strip("_") or "tab:data"
    lines = [
        r"\begin{table}[htbp]",
        r"  \centering",
        f"  \\caption{{{escape_tex(caption)}}}",
        f"  \\label{{{safe_label}}}",
    ]
    if ncols >= 7:
        lines.append(r"  \small")
    lines.extend([
        f"  \\begin{{tabular}}{{{colspec}}}",
        r"    \toprule",
        "    " + " & ".join(escape_tex(h) for h in headers) + r" \\",
        r"    \midrule",
    ])
    for row in rows:
        cells = [escape_tex(row[i] if i < len(row) else "") for i in range(ncols)]
        lines.append("    " + " & ".join(cells) + r" \\")
    lines.extend([
        r"    \bottomrule",
        r"  \end{tabular}",
    ])
    if note:
        lines.append(f"  \\par\\smallskip\\footnotesize 注：{escape_tex(note)}")
    lines.append(r"\end{table}")
    return "\n".join(lines)


def write_tex_bundle(blocks: list[str], path: Path, *, title: str) -> Path:
    """Write standalone booktabs table snippets ready for \\input{} or direct copy."""
    title_lines = [f"% {line.strip()}" for line in str(title or "").splitlines() if line.strip()] or ["% 电力系统计算三线表"]
    header = [
        *title_lines,
        "% 依赖宏包：\\usepackage{booktabs}（中文稿件建议使用 ctexart / xeCJK）",
        "% 全部数值均来自已核对的仿真软件计算结果，可直接 \\input{} 或复制到论文正文。",
        "",
    ]
    body = "\n\n".join(blocks) + "\n"
    target = Path(path)
    target.write_text("\n".join(header) + body, encoding="utf-8")
    return target
