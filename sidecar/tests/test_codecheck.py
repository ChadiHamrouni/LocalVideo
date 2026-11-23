"""The static gate in front of model-written Manim code (sidecar/animator/codecheck.py)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "animator"))
from codecheck import check  # noqa: E402

OK = '''
class Anim(Scene):
    def construct(self):
        x = ValueTracker(-4)
        box = Square(side_length=1, color=PRIMARY).add_updater(lambda m: m.move_to([x.get_value(), -1, 0]))
        eq = MathTex(r"F = m a", font_size=72)
        self.add(box)
        self.play(x.animate.set_value(3), Write(eq), run_time=2, rate_func=rate_functions.ease_in_quad)
        self.wait(np.sqrt(4) / 2 + math.pi * 0)
'''


def test_normal_animation_code_passes():
    assert check(OK) == []
    assert check("import numpy as np\nfrom manim import *\n" + OK) == []


@pytest.mark.parametrize(
    "bad,why",
    [
        ("import os\n" + OK, "importing os"),
        ("from subprocess import run\n" + OK, "importing from subprocess"),
        ("import importlib\n" + OK, "importing importlib"),
        (OK + "\nopen('C:/Users/me/secrets.txt').read()", "open is not allowed"),
        (OK + "\neval('1+1')", "eval is not allowed"),
        (OK + "\n__import__('os').system('calc')", "__import__ is not allowed"),
        (OK + "\n().__class__.__bases__[0].__subclasses__()", "underscore"),
        (OK + "\ngetattr(Scene, 'render')", "getattr is not allowed"),
        (OK + "\nconfig.output_file = 'x'", "changing config"),
        (OK + "\nImageMobject('C:/Users/me/photo.png')", "ImageMobject is not allowed"),
        (OK + "\nx = MathTex(r'\\input{C:/secret}')", "LaTeX command"),
        ("print('no scene')", "class Anim(Scene)"),
        ("class Anim(Scene)\n    pass", "SyntaxError"),
    ],
)
def test_dangerous_or_broken_code_is_refused(bad, why):
    errs = check(bad)
    assert errs and any(why in e for e in errs), errs
