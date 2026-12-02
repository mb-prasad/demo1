import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from colors import random_color_code  # noqa: E402

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def test_random_color_code_is_hex_format():
    for _ in range(200):
        code = random_color_code()
        assert isinstance(code, str)
        assert len(code) == 7
        assert HEX_RE.match(code), code


def test_random_color_code_varies():
    codes = {random_color_code() for _ in range(50)}
    assert len(codes) > 1


def test_random_color_code_reproducible_with_seed():
    random.seed(1)
    a = random_color_code()
    random.seed(1)
    b = random_color_code()
    assert a == b
