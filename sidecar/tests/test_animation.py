"""The animate tool's input checks (the Manim worker itself is exercised by rendering, not here)."""

import pytest

from ai.media.animate import validate


@pytest.mark.parametrize(
    "spec",
    [
        {"kind": "title", "text": "You can just make the video."},
        {"kind": "counter", "to": 1080, "suffix": "p"},
        {"kind": "equation", "equations": [r"e^{i\pi} + 1 = 0", r"\int_0^1 x^2\,dx = \frac{1}{3}"]},
        {"kind": "chart", "labels": ["Before", "After"], "values": [768, 415]},
        {"kind": "graph", "expression": "sin(x) * exp(-x/4)"},
        {"kind": "graph", "expression": "x^2 - 3*x + 2"},
    ],
)
def test_good_specs_pass(spec):
    assert validate(spec) == []


@pytest.mark.parametrize(
    "spec,why",
    [
        ({"kind": "video"}, "kind"),
        ({"kind": "title", "text": "  "}, "text"),
        ({"kind": "equation", "equations": []}, "LaTeX"),
        ({"kind": "equation", "equations": [r"\input{C:/secrets.txt}"]}, "math commands"),
        ({"kind": "equation", "equations": [r"\def\x{1} x"]}, "math commands"),
        ({"kind": "chart", "labels": ["a", "b"], "values": [1]}, "same length"),
        ({"kind": "graph", "expression": "__import__('os').system('calc')"}, "expression"),
        ({"kind": "graph", "expression": "x; import os"}, "expression"),
    ],
)
def test_bad_specs_are_refused_with_a_reason(spec, why):
    errs = validate(spec)
    assert errs and any(why in e for e in errs)


@pytest.mark.parametrize(
    "plain,tex",
    [
        ("c = sqrt(a^2 + b^2)", r"c = \sqrt{a^2 + b^2}"),
        ("sqrt(1 - sqrt(x))", r"\sqrt{1 - \sqrt{x}}"),
        ("sin(theta)^2 + cos(theta)^2 = 1", r"\sin(\theta)^2 + \cos(\theta)^2 = 1"),
        ("A = pi*r^2", r"A = \pi\cdot r^2"),
        ("x >= 0", r"x \geq  0"),
        (r"e^{i\pi} + 1 = 0", r"e^{i\pi} + 1 = 0"),  # already LaTeX: unchanged
        (r"\sqrt{2}", r"\sqrt{2}"),
        ("mass * velocity", r"mass \cdot  velocity"),  # words containing 'as'/'it' stay words
    ],
)
def test_plain_math_becomes_latex(plain, tex):
    from ai.media.animate import tex_fix

    assert tex_fix(plain) == tex
