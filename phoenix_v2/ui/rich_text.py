"""Lightweight Markdown + LaTeX to PyQt6 Rich-Text HTML renderer (zero extra deps).

Converts assistant replies containing LaTeX equations (`$$...$$`, `$...$`,
`\\[...\\]`, `\\(...\\)`, `\\boxed{}`, `\\frac{}{}`, `\\sqrt{}`, superscripts,
subscripts, Greek/physics symbols) and Markdown (`**bold**`, `*italic*`,
`` `code` ``) into clean Qt RichText HTML for Dynamic Island and Companion Hub.
"""

from __future__ import annotations

import html
import re


_SYMBOLS: tuple[tuple[str, str], ...] = (
    (r"\Rightarrow", "⇒"),
    (r"\rightarrow", "→"),
    (r"\leftarrow", "←"),
    (r"\leftrightarrow", "↔"),
    (r"\to", "→"),
    (r"\times", "×"),
    (r"\cdot", "·"),
    (r"\div", "÷"),
    (r"\pm", "±"),
    (r"\mp", "∓"),
    (r"\leq", "≤"),
    (r"\le", "≤"),
    (r"\geq", "≥"),
    (r"\ge", "≥"),
    (r"\neq", "≠"),
    (r"\ne", "≠"),
    (r"\approx", "≈"),
    (r"\equiv", "≡"),
    (r"\propto", "∝"),
    (r"\infty", "∞"),
    (r"\partial", "∂"),
    (r"\nabla", "∇"),
    (r"\int", "∫"),
    (r"\sum", "∑"),
    (r"\prod", "∏"),
    (r"\degree", "°"),
    (r"\circ", "°"),
    (r"\Delta", "Δ"),
    (r"\delta", "δ"),
    (r"\Sigma", "Σ"),
    (r"\sigma", "σ"),
    (r"\Omega", "Ω"),
    (r"\omega", "ω"),
    (r"\Theta", "Θ"),
    (r"\theta", "θ"),
    (r"\Lambda", "Λ"),
    (r"\lambda", "λ"),
    (r"\Phi", "Φ"),
    (r"\phi", "φ"),
    (r"\varphi", "φ"),
    (r"\Psi", "Ψ"),
    (r"\psi", "ψ"),
    (r"\Gamma", "Γ"),
    (r"\gamma", "γ"),
    (r"\alpha", "α"),
    (r"\beta", "β"),
    (r"\epsilon", "ε"),
    (r"\varepsilon", "ε"),
    (r"\eta", "η"),
    (r"\mu", "μ"),
    (r"\nu", "ν"),
    (r"\pi", "π"),
    (r"\rho", "ρ"),
    (r"\tau", "τ"),
    (r"\chi", "χ"),
    (r"\zeta", "ζ"),
    (r"\,", " "),
    (r"\;", " "),
    (r"\:", " "),
    (r"\!", ""),
    (r"\quad", "  "),
    (r"\qquad", "   "),
    (r"\left", ""),
    (r"\right", ""),
    (r"\displaystyle", ""),
)


def _extract_brace_arg(s: str, start: int) -> tuple[str, int] | None:
    """Given index of '{', return (inner_text, next_index_after_closing_brace)."""
    if start >= len(s) or s[start] != "{":
        return None
    depth = 0
    i = start
    while i < len(s):
        ch = s[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return (s[start + 1 : i], i + 1)
        i += 1
    return None


def _replace_macro_1(s: str, macro: str, fn) -> str:
    """Replace all occurrences of \\macro{arg} using balanced brace parsing."""
    out: list[str] = []
    i = 0
    mlen = len(macro)
    while i < len(s):
        idx = s.find(macro, i)
        if idx == -1:
            out.append(s[i:])
            break
        out.append(s[i:idx])
        j = idx + mlen
        while j < len(s) and s[j] == " ":
            j += 1
        parsed = _extract_brace_arg(s, j)
        if parsed is None:
            out.append(macro)
            i = idx + mlen
            continue
        arg, end_i = parsed
        out.append(fn(arg))
        i = end_i
    return "".join(out)


def _replace_frac(s: str, display: bool, dark: bool) -> str:
    """Replace \\frac{num}{den} with a stacked HTML fraction (display) or clean inline fraction."""
    bar_color = "#e2e8f0" if dark else "#1e293b"
    out: list[str] = []
    i = 0
    macro = r"\frac"
    while i < len(s):
        idx = s.find(macro, i)
        if idx == -1:
            out.append(s[i:])
            break
        out.append(s[i:idx])
        j = idx + len(macro)
        while j < len(s) and s[j] == " ":
            j += 1
        p1 = _extract_brace_arg(s, j)
        if p1 is None:
            out.append(macro)
            i = idx + len(macro)
            continue
        num_raw, j2 = p1
        while j2 < len(s) and s[j2] == " ":
            j2 += 1
        p2 = _extract_brace_arg(s, j2)
        if p2 is None:
            out.append(macro)
            i = idx + len(macro)
            continue
        den_raw, end_i = p2
        num_html = _format_latex_inner(num_raw, display=False, dark=dark)
        den_html = _format_latex_inner(den_raw, display=False, dark=dark)
        if display:
            out.append(
                "<table style='display:inline-table; vertical-align:middle; border-collapse:collapse; margin:0 3px;'>"
                f"<tr><td align='center' style='border-bottom:1px solid {bar_color}; padding:0 4px 1px 4px;'>{num_html}</td></tr>"
                f"<tr><td align='center' style='padding:1px 4px 0 4px;'>{den_html}</td></tr>"
                "</table>"
            )
        else:
            out.append(f"({num_html})/({den_html})")
        i = end_i
    return "".join(out)


def _format_latex_inner(expr: str, *, display: bool = False, dark: bool = True) -> str:
    """Convert a LaTeX math expression (already HTML-escaped) into Qt RichText HTML."""
    s = expr.strip()

    # \boxed{...} -> amber highlight frame
    s = _replace_macro_1(
        s,
        r"\boxed",
        lambda inner: (
            "<span style='border:1.5px solid #f59e0b; background:rgba(245,158,11,0.12); "
            "border-radius:6px; padding:4px 8px; display:inline-block;'>"
            + _format_latex_inner(inner, display=display, dark=dark)
            + "</span>"
        ),
    )

    # \text{...}, \mathrm{...}, \mathbf{...}, \operatorname{...}
    for text_cmd in (r"\text", r"\mathrm", r"\operatorname"):
        s = _replace_macro_1(
            s,
            text_cmd,
            lambda inner: f"<span style='font-style:normal;'>{inner}</span>",
        )
    s = _replace_macro_1(s, r"\mathbf", lambda inner: f"<b>{inner}</b>")
    s = _replace_macro_1(s, r"\vec", lambda inner: f"<b>{inner}</b>")

    # \frac{a}{b} (support nested fractions)
    for _ in range(3):
        if r"\frac" not in s:
            break
        s = _replace_frac(s, display=display, dark=dark)

    # \sqrt{x}
    s = _replace_macro_1(
        s,
        r"\sqrt",
        lambda inner: "√(" + _format_latex_inner(inner, display=False, dark=dark) + ")",
    )

    # Symbols & Greek letters
    for cmd, repl in _SYMBOLS:
        s = s.replace(cmd, repl)

    # Superscripts: ^{...} and ^x
    s = _replace_macro_1(s, "^", lambda inner: f"<sup>{_format_latex_inner(inner, display=False, dark=dark)}</sup>")
    s = re.sub(r"\^([A-Za-z0-9°+\-])", r"<sup>\1</sup>", s)

    # Subscripts: _{...} and _x
    s = _replace_macro_1(s, "_", lambda inner: f"<sub>{_format_latex_inner(inner, display=False, dark=dark)}</sub>")
    s = re.sub(r"_([A-Za-z0-9])", r"<sub>\1</sub>", s)

    # Clean leftover lone braces
    s = s.replace("{", "").replace("}", "")
    return s


def render_markdown_latex_html(text: str, *, dark: bool = True) -> str:
    """Render Markdown + LaTeX text into clean PyQt6 RichText HTML."""
    if not text:
        return ""

    raw = html.escape(text, quote=False)
    placeholders: list[str] = []

    def _stash(fragment: str) -> str:
        key = f"\x00PH{len(placeholders)}\x00"
        placeholders.append(fragment)
        return key

    math_color = "#fde68a" if dark else "#92400e"
    block_bg = "#0b1322" if dark else "#f1f5f9"
    block_border = "#334155" if dark else "#cbd5e1"
    code_bg = "#0f172a" if dark else "#e2e8f0"

    # 1. Fenced code blocks ```...```
    def _repl_fenced(m: re.Match) -> str:
        code = m.group(1).strip("\n")
        return _stash(
            f"<pre style='background:{code_bg}; border:1px solid {block_border}; "
            f"border-radius:6px; padding:6px 8px; font-family:Consolas, monospace; font-size:11px;'>{code}</pre>"
        )

    raw = re.sub(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", _repl_fenced, raw, flags=re.S)

    # 2. Display math: $$...$$ and \[...\]
    def _repl_display_math(m: re.Match) -> str:
        inner = _format_latex_inner(m.group(1), display=True, dark=dark)
        return _stash(
            f"<div style='background:{block_bg}; border:1px solid {block_border}; "
            f"border-radius:8px; padding:8px 10px; margin:6px 0; text-align:center; "
            f"color:{math_color}; font-family:Cambria Math, Georgia, serif; font-size:14px;'>"
            f"{inner}</div>"
        )

    raw = re.sub(r"\$\$(.*?)\$\$", _repl_display_math, raw, flags=re.S)
    raw = re.sub(r"\\\[(.*?)\\\]", _repl_display_math, raw, flags=re.S)

    # 3. Inline code `...`
    raw = re.sub(
        r"`([^`\n]+)`",
        lambda m: _stash(
            f"<code style='background:{code_bg}; padding:1px 4px; border-radius:4px; font-family:Consolas, monospace;'>{m.group(1)}</code>"
        ),
        raw,
    )

    # 4. Inline math: $...$ and \(...\) (skip currency like $50 or $9.99 followed by space)
    def _repl_inline_math(m: re.Match) -> str:
        inner = _format_latex_inner(m.group(1), display=False, dark=dark)
        return _stash(
            f"<span style='color:{math_color}; font-family:Cambria Math, Georgia, serif;'>{inner}</span>"
        )

    raw = re.sub(r"(?<!\\)\$([^\$\n]+?)(?<!\\)\$", _repl_inline_math, raw)
    raw = re.sub(r"\\\((.+?)\\\)", _repl_inline_math, raw, flags=re.S)

    # 5. Markdown bold & italic
    raw = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", raw)
    raw = re.sub(r"(?<!\*)\*([^\*\n]+?)\*(?!\*)", r"<i>\1</i>", raw)

    # 6. Line breaks
    raw = raw.replace("\r\n", "\n").replace("\n", "<br>")

    # 7. Restore stashed HTML blocks
    for idx, frag in enumerate(placeholders):
        raw = raw.replace(f"\x00PH{idx}\x00", frag)
    return raw
