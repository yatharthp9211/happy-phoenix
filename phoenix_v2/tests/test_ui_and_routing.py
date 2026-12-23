"""Regression tests for LaTeX/Markdown UI rendering, physics CHAT_ONLY routing, and web search."""

from __future__ import annotations

import unittest

from phoenix_v2.brain.router_julia import JuliaRouter
from phoenix_v2.ui.rich_text import render_markdown_latex_html


class TestUIAndRoutingRegressions(unittest.TestCase):
    def test_physics_problem_routes_to_chat_only(self) -> None:
        router = JuliaRouter(model_dir=None)
        prompt = (
            "a bullet of mass m moving with velocity u hits the M kg bob of a pendulem "
            "of length L and it raised to height H after combining to the bullet then find H"
        )
        route, conf = router.route_turn(prompt)
        self.assertEqual(route, "CHAT_ONLY")
        self.assertGreaterEqual(conf, 0.90)

    def test_latex_and_markdown_rendering(self) -> None:
        sample = (
            "**Final answer:**\n"
            "$$\n"
            r"\boxed{H = \frac{m^2 u^2}{2 g (m + M)^2}}"
            "\n$$\n"
            r"*(Note: $g$ is standard gravity, $9.8 \, \text{m/s}^2$; if you want it symbolic, keep $g$.)*"
        )
        out = render_markdown_latex_html(sample, dark=True)
        self.assertIn("<b>Final answer:</b>", out)
        self.assertIn("<sup>2</sup>", out)
        self.assertIn("<table", out)  # Stacked display fraction
        self.assertIn("border:1.5px solid #f59e0b", out)  # \boxed{} highlight
        self.assertIn("9.8", out)
        self.assertIn("m/s", out)
        self.assertNotIn(r"\frac", out)
        self.assertNotIn(r"\boxed", out)
        self.assertNotIn(r"\text", out)
        self.assertNotIn("$$", out)

    def test_html_escaping_prevents_injection(self) -> None:
        out = render_markdown_latex_html("Check <script>alert(1)</script> and $a < b$", dark=True)
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)

    def test_latex_blackboard_matrices_and_sets(self) -> None:
        sample = (
            r"We have $f: \mathbb{R} \to \mathbb{R}$ with $x \in \mathbb{Z}$, $x \notin \emptyset$, "
            r"and $A = \begin{pmatrix} 2 & 3 \\ 3 & 5 \end{pmatrix}$ so $\dfrac{1}{2} \implies \infty$."
        )
        out = render_markdown_latex_html(sample, dark=True)
        self.assertIn("ℝ", out)
        self.assertIn("ℤ", out)
        self.assertIn("∈", out)
        self.assertIn("∉", out)
        self.assertIn("∅", out)
        self.assertIn("⇒", out)
        self.assertIn("∞", out)
        self.assertNotIn(r"\mathbb", out)
        self.assertNotIn("mathbbR", out)
        self.assertNotIn("beginpmatrix", out)
        self.assertNotIn(r"\dfrac", out)
        self.assertIn("2", out)
        self.assertIn("5", out)


if __name__ == "__main__":
    unittest.main()
