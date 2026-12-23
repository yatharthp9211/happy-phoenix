"""Lightweight Markdown + LaTeX to PyQt6 Rich-Text HTML renderer (zero extra deps).

Converts assistant replies containing LaTeX equations (`$$...$$`, `$...$`,
`\\[...\\]`, `\\(...\\)`, `\\boxed{}`, `\\frac{}{}`, `\\sqrt{}`, superscripts,
subscripts, Greek/physics symbols) and Markdown (`**bold**`, `*italic*`,
`` `code` ``) into clean Qt RichText HTML for Dynamic Island and Companion Hub.
"""

from __future__ import annotations

import html
import re


_BLACKBOARD_BOLD: dict[str, str] = {
    "R": "ℝ",
    "N": "ℕ",
    "Z": "ℤ",
    "Q": "ℚ",
    "C": "ℂ",
    "W": "𝕎",
    "P": "ℙ",
    "E": "𝔼",
    "F": "𝔽",
    "H": "ℍ",
}


_SYMBOLS: tuple[tuple[str, str], ...] = (
    (r"\Leftrightarrow", "⇔"),
    (r"\leftrightarrow", "↔"),
    (r"\Rightarrow", "⇒"),
    (r"\Leftarrow", "⇐"),
    (r"\rightarrow", "→"),
    (r"\leftarrow", "←"),
    (r"\implies", "⇒"),
    (r"\iff", "⇔"),
    (r"\mapsto", "↦"),
    (r"\to", "→"),
    (r"\notin", "∉"),
    (r"\subseteq", "⊆"),
    (r"\supseteq", "⊇"),
    (r"\subset", "⊂"),
    (r"\supset", "⊃"),
    (r"\emptyset", "∅"),
    (r"\varnothing", "∅"),
    (r"\forall", "∀"),
    (r"\exists", "∃"),
    (r"\therefore", "∴"),
    (r"\because", "∵"),
    (r"\cup", "∪"),
    (r"\cap", "∩"),
    (r"\times", "×"),
    (r"\cdot", "·"),
    (r"\cdots", "⋯"),
    (r"\ldots", "…"),
    (r"\dots", "…"),
    (r"\vdots", "⋮"),
    (r"\ddots", "⋱"),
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
    (r"\iiint", "∭"),
    (r"\iint", "∬"),
    (r"\oint", "∮"),
    (r"\int", "∫"),
    (r"\in", "∈"),
    (r"\sum", "∑"),
    (r"\prod", "∏"),
    (r"\arcsin", "arcsin "),
    (r"\arccos", "arccos "),
    (r"\arctan", "arctan "),
    (r"\sinh", "sinh "),
    (r"\cosh", "cosh "),
    (r"\tanh", "tanh "),
    (r"\sin", "sin "),
    (r"\cos", "cos "),
    (r"\tan", "tan "),
    (r"\cot", "cot "),
    (r"\sec", "sec "),
    (r"\csc", "csc "),
    (r"\ln", "ln "),
    (r"\log", "log "),
    (r"\exp", "exp "),
    (r"\lim", "lim "),
    (r"\max", "max "),
    (r"\min", "min "),
    (r"\det", "det "),
    (r"\perp", "⊥"),
    (r"\parallel", "∥"),
    (r"\angle", "∠"),
    (r"\sim", "∼"),
    (r"\degree", "°"),
    (r"\circ", "°"),
    (r"\mid", "∣"),
    (r"\langle", "⟨"),
    (r"\rangle", "⟩"),
    (r"\lfloor", "⌊"),
    (r"\rfloor", "⌋"),
    (r"\lceil", "⌈"),
    (r"\rceil", "⌉"),
    (r"\hbar", "ℏ"),
    (r"\ell", "ℓ"),
    (r"\Delta", "Δ"),
    (r"\delta", "δ"),
    (r"\Sigma", "Σ"),
    (r"\sigma", "σ"),
    (r"\Omega", "Ω"),
    (r"\omega", "ω"),
    (r"\Theta", "Θ"),
    (r"\vartheta", "ϑ"),
    (r"\theta", "θ"),
    (r"\Lambda", "Λ"),
    (r"\lambda", "λ"),
    (r"\Phi", "Φ"),
    (r"\varphi", "φ"),
    (r"\phi", "φ"),
    (r"\Psi", "Ψ"),
    (r"\psi", "ψ"),
    (r"\Gamma", "Γ"),
    (r"\gamma", "γ"),
    (r"\alpha", "α"),
    (r"\beta", "β"),
    (r"\varepsilon", "ε"),
    (r"\epsilon", "ε"),
    (r"\eta", "η"),
    (r"\mu", "μ"),
    (r"\nu", "ν"),
    (r"\pi", "π"),
    (r"\varrho", "ρ"),
    (r"\rho", "ρ"),
    (r"\tau", "τ"),
    (r"\chi", "χ"),
    (r"\zeta", "ζ"),
    (r"\Xi", "Ξ"),
    (r"\xi", "ξ"),
    (r"\kappa", "κ"),
    (r"\neg", "¬"),
    (r"\land", "∧"),
    (r"\lor", "∨"),
    (r"\oplus", "⊕"),
    (r"\otimes", "⊗"),
    (r"\ast", "∗"),
    (r"\star", "⋆"),
    (r"\quad", "  "),
    (r"\qquad", "   "),
    (r"\left", ""),
    (r"\right", ""),
    (r"\displaystyle", ""),
    (r"\limits", ""),
    (r"\nolimits", ""),
    (r"\Bigg", ""),
    (r"\bigg", ""),
    (r"\Big", ""),
    (r"\big", ""),
    (r"\,", " "),
    (r"\;", " "),
    (r"\:", " "),
    (r"\!", ""),
    (r"\ ", " "),
    (r"\{", "{"),
    (r"\}", "}"),
    (r"\%", "%"),
    (r"\_", "_"),
)


_SYMBOL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (
        re.compile(re.escape(cmd) + (r"(?![A-Za-z])" if cmd[1:].isalpha() else "")),
        repl,
    )
    for cmd, repl in _SYMBOLS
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
                "\x01FRACS\x01"
                "<table cellspacing='0' cellpadding='0' style='border-collapse:collapse;'>"
                f"<tr><td align='center' style='border-bottom:1px solid {bar_color}; padding:0 4px 1px 4px;'>{num_html}</td></tr>"
                f"<tr><td align='center' style='padding:1px 4px 0 4px;'>{den_html}</td></tr>"
                "</table>"
                "\x01FRACE\x01"
            )
        else:
            out.append(f"({num_html})/({den_html})")
        i = end_i
    return "".join(out)


def _render_matrix_env(env: str, body: str, *, display: bool, dark: bool) -> str:
    """Render LaTeX matrix / cases environments into clean Qt RichText HTML."""
    rows_raw = [r.strip() for r in re.split(r"\\\\", body.strip()) if r.strip()]
    if not rows_raw:
        return ""
    if not display:
        row_strs = []
        for r in rows_raw:
            cols = [_format_latex_inner(c.strip(), display=False, dark=dark) for c in re.split(r"&amp;|&", r)]
            row_strs.append(", ".join(cols))
        if env == "vmatrix":
            return "|" + "; ".join(row_strs) + "|"
        if env in ("Bmatrix", "cases"):
            return "{" + "; ".join(row_strs) + "}"
        return "[" + "; ".join(row_strs) + "]"

    border_color = "#fde68a" if dark else "#92400e"
    if env == "pmatrix":
        style = f"border-left:1.5px solid {border_color}; border-right:1.5px solid {border_color}; border-radius:8px; padding:2px 6px;"
    elif env == "bmatrix":
        style = f"border-left:2px solid {border_color}; border-right:2px solid {border_color}; padding:2px 6px;"
    elif env == "vmatrix":
        style = f"border-left:1.5px solid {border_color}; border-right:1.5px solid {border_color}; padding:2px 6px;"
    elif env == "cases":
        style = f"border-left:2px solid {border_color}; border-radius:6px; padding:2px 8px;"
    else:
        style = "padding:2px 6px;"

    tr_html: list[str] = []
    for r in rows_raw:
        cols = [_format_latex_inner(c.strip(), display=False, dark=dark) for c in re.split(r"&amp;|&", r)]
        tds = "".join(f"<td align='center' style='padding:2px 8px;'>{c}</td>" for c in cols)
        tr_html.append(f"<tr>{tds}</tr>")
    return (
        "\x01FRACS\x01"
        f"<table cellspacing='0' cellpadding='0' style='{style}'>"
        + "".join(tr_html)
        + "</table>"
        "\x01FRACE\x01"
    )


def _format_latex_inner(expr: str, *, display: bool = False, dark: bool = True) -> str:
    """Convert a LaTeX math expression (already HTML-escaped) into Qt RichText HTML."""
    s = expr.strip()

    # Preserve escaped literal braces \{ and \} before macro/brace cleanup
    s = s.replace(r"\{", "\x01LBRACE\x01").replace(r"\}", "\x01RBRACE\x01")

    # Matrix and cases environments: \begin{pmatrix}...\end{pmatrix}, etc.
    s = re.sub(
        r"\\begin\{(pmatrix|bmatrix|vmatrix|Bmatrix|matrix|cases)\}(.*?)\\end\{\1\}",
        lambda m: _render_matrix_env(m.group(1), m.group(2), display=display, dark=dark),
        s,
        flags=re.S,
    )

    # \boxed{...} -> Qt-compatible amber highlight table
    box_bg = "#1c1917" if dark else "#fef3c7"
    s = _replace_macro_1(
        s,
        r"\boxed",
        lambda inner: (
            f"<table align='center' cellspacing='0' cellpadding='4' style='border:1.5px solid #f59e0b; background:{box_bg};'>"
            "<tr><td align='center' valign='middle' style='padding:4px 10px;'>"
            + _format_latex_inner(inner, display=display, dark=dark)
            + "</td></tr></table>"
        ),
    )

    # \mathbb{R} -> ℝ (plus bare \mathbb R)
    s = _replace_macro_1(
        s,
        r"\mathbb",
        lambda inner: "".join(_BLACKBOARD_BOLD.get(ch, f"<b>{ch}</b>") for ch in inner.strip()),
    )
    s = re.sub(
        r"\\mathbb\s*([A-Z])",
        lambda m: _BLACKBOARD_BOLD.get(m.group(1), f"<b>{m.group(1)}</b>"),
        s,
    )

    # \text{...}, \mathrm{...}, \mathbf{...}, \operatorname{...}, \mathcal{...}, accents
    for text_cmd in (r"\text", r"\mathrm", r"\operatorname", r"\mathcal", r"\mathfrak"):
        s = _replace_macro_1(
            s,
            text_cmd,
            lambda inner: f"<span style='font-style:normal;'>{inner}</span>",
        )
    s = _replace_macro_1(s, r"\mathbf", lambda inner: f"<b>{inner}</b>")
    s = _replace_macro_1(s, r"\vec", lambda inner: f"<b>{inner}</b>")
    s = _replace_macro_1(s, r"\hat", lambda inner: f"{inner}\u0302")
    s = _replace_macro_1(s, r"\bar", lambda inner: f"<span style='text-decoration:overline;'>{inner}</span>")
    s = _replace_macro_1(s, r"\overline", lambda inner: f"<span style='text-decoration:overline;'>{inner}</span>")
    s = _replace_macro_1(s, r"\underline", lambda inner: f"<u>{inner}</u>")
    s = _replace_macro_1(s, r"\tilde", lambda inner: f"{inner}\u0303")

    # Normalize \dfrac and \tfrac to \frac, then expand nested fractions
    s = s.replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac")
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

    # Boundary-safe symbols & Greek letters (prevents \in from matching \infty or \int)
    for pat, repl in _SYMBOL_PATTERNS:
        s = pat.sub(repl, s)

    # Superscripts: ^{...} and ^x (including Greek/Unicode like ^π, ^∞)
    s = _replace_macro_1(s, "^", lambda inner: f"<sup>{_format_latex_inner(inner, display=False, dark=dark)}</sup>")
    s = re.sub(r"\^([^\s<>&{}()\[\],.;=])", r"<sup>\1</sup>", s)

    # Subscripts: _{...} and _x (including Greek/Unicode like _θ, _0)
    s = _replace_macro_1(s, "_", lambda inner: f"<sub>{_format_latex_inner(inner, display=False, dark=dark)}</sub>")
    s = re.sub(r"_([^\s<>&{}()\[\],.;=])", r"<sub>\1</sub>", s)

    # Clean leftover lone braces, then restore escaped literal braces
    s = s.replace("{", "").replace("}", "")
    s = s.replace("\x01LBRACE\x01", "{").replace("\x01RBRACE\x01", "}")

    # Keep stacked fractions / matrices on ONE horizontal row in Qt QTextDocument
    if display and "\x01FRACS\x01" in s:
        parts = re.split(r"(\x01FRACS\x01.*?\x01FRACE\x01)", s, flags=re.S)
        cells: list[str] = []
        for p in parts:
            if not p:
                continue
            if p.startswith("\x01FRACS\x01") and p.endswith("\x01FRACE\x01"):
                inner_tbl = p[len("\x01FRACS\x01") : -len("\x01FRACE\x01")]
                cells.append(f"<td valign='middle' style='padding:0 3px;'>{inner_tbl}</td>")
            elif p.strip():
                cells.append(f"<td valign='middle' style='white-space:nowrap;'>{p}</td>")
        s = "<table align='center' cellspacing='0' cellpadding='0'><tr>" + "".join(cells) + "</tr></table>"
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
