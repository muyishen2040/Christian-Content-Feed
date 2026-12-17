"""Shape naming of punctuation in dropped vertical cells (no OCR engine needed)."""

import pytest

pytest.importorskip("scipy")
from PIL import Image, ImageDraw  # noqa: E402

from pipeline import vertical_cells as vc  # noqa: E402


def _cell(draw_mark):
    image = Image.new("L", (40, 40), 255)
    draw_mark(ImageDraw.Draw(image))
    return image


def test_comma_is_a_solid_dot():
    image = _cell(lambda d: d.ellipse((14, 14, 22, 24), fill=0))
    assert vc.shape_mark(image, 0, 40, 0, 40) == "，"


def test_full_stop_is_a_ring():
    image = _cell(lambda d: d.ellipse((12, 12, 28, 28), outline=0, width=3))
    assert vc.shape_mark(image, 0, 40, 0, 40) == "。"


def test_two_dots_are_a_colon():
    def mark(d):
        d.ellipse((16, 8, 23, 15), fill=0)
        d.ellipse((16, 24, 23, 31), fill=0)

    assert vc.shape_mark(_cell(mark), 0, 40, 0, 40) == "："


def test_dot_over_tail_is_a_semicolon():
    def mark(d):
        d.ellipse((16, 6, 23, 13), fill=0)
        d.rectangle((17, 20, 22, 31), fill=0)

    assert vc.shape_mark(_cell(mark), 0, 40, 0, 40) == "；"


def test_long_vertical_stroke_is_a_dash():
    image = _cell(lambda d: d.rectangle((18, 4, 21, 34), fill=0))
    assert vc.shape_mark(image, 0, 40, 0, 40) == "—"


def test_three_dots_are_an_ellipsis():
    def mark(d):
        for y in (6, 17, 28):
            d.ellipse((17, y, 22, y + 5), fill=0)

    assert vc.shape_mark(_cell(mark), 0, 40, 0, 40) == "…"


def test_empty_cell_names_nothing():
    assert vc.shape_mark(_cell(lambda d: None), 0, 40, 0, 40) == ""
    assert vc.shape_mark(_cell(lambda d: None), 0, 0, 0, 0) == ""


def test_ink_share_and_han():
    assert vc._ink_share(_cell(lambda d: None), 0, 40, 0, 40) == 0.0
    assert vc._is_han("神") and not vc._is_han("，") and not vc._is_han("神愛")
