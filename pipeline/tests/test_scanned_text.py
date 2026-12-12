"""Tests for scanned-text layout, scoring and safety. No OCR engine is needed: lines are synthetic."""

from pathlib import Path

import pytest

from pipeline import scanned_text as st
from pipeline.scanned_text import Line, PageResult

W, H = 2480, 3508


def hline(text, x0, y0, size=46, conf=0.99):
    return Line(text, (x0, y0, x0 + size * len(text), y0 + size), conf)


def vline(text, x0, y0, size=50, conf=0.99):
    return Line(text, (x0, y0, x0 + size, y0 + size * len(text)), conf)


def test_cer_ignores_whitespace_and_width_but_counts_every_character():
    assert st.cer("我信主了。", "我 信 主 了 。") == 0
    assert st.cer("ＡＢ", "AB") == 0
    assert st.cer("祂必不撇下你", "他必不撇下你") == pytest.approx(1 / 6)


def test_vertical_punctuation_maps_to_ordinary_forms_and_nothing_else_changes():
    assert st.normalize_glyphs("﹁主的話﹂︒") == "「主的話」。"
    # Variant characters are kept exactly: no 裏->裡, 着->著, or Simplified/Traditional conversion.
    assert st.normalize_glyphs("病房裏拿着吉他") == "病房裏拿着吉他"


def test_disagreements_list_each_differing_span():
    spans = st.disagreements("如果祢真的存在", "如果祁真的存在")
    assert [(s["primary"], s["secondary"]) for s in spans] == [("祢", "祁")]


def test_text_layer_needs_real_chinese_text():
    assert st.text_layer_usable("那一年的春天特別長，雨從三月一直下到六月。我剛換了工作。")
    assert not st.text_layer_usable("   \n 12 ")
    assert not st.text_layer_usable("" * 30 + "那一年的春天特別長雨從三月一直下到六月我剛換了工作")


def test_one_column_page_sets_aside_header_and_page_number_and_keeps_paragraphs():
    lines = [
        hline("靈程筆記第九十九期", 220, 120, size=34),
        hline("在雨季裡學會等候", 220, 260, size=72),
        hline("　　那一年的春天特別長，雨從三月一直下到六月。", 220, 420),
        hline("我剛換了工作。", 220, 500),
        hline("　　有一個星期日，我照例坐在最後一排。", 220, 600),
        hline("12", 2200, 3300, size=34),
    ]
    body, vertical, columns, aside = st.assemble(lines, W, H)
    assert not vertical and columns == 1
    assert body == "在雨季裡學會等候\n\n那一年的春天特別長，雨從三月一直下到六月。我剛換了工作。\n\n有一個星期日，我照例坐在最後一排。"
    assert {(ln.role, ln.text) for ln in aside} == {("header", "靈程筆記第九十九期"), ("page_number", "12")}


def test_two_columns_read_left_column_first():
    left = [hline("　　左欄第一行文字內容", 220, 420 + 80 * i, size=46) for i in range(1)]
    left += [hline("左欄第二行文字內容很長", 220, 500)]
    right = [hline("　　右欄第一行文字內容", 1330, 420), hline("右欄第二行文字內容很長", 1330, 500)]
    body, _, columns, _ = st.assemble(right + left, W, H)
    assert columns == 2
    assert body.index("左欄第一行") < body.index("右欄第一行")


def test_vertical_columns_read_right_to_left_and_fragments_join():
    lines = [
        vline("母親的針線盒", 2200, 300, size=70),
        vline("　母親留下一個", 2050, 300),
        vline("鐵製的針線盒", 2052, 300 + 50 * 7),  # second fragment of the same column
        vline("的衣裳。", 1954, 300),
    ]
    body, vertical, _, _ = st.assemble(lines, W, H, vertical=True)
    assert vertical
    assert body.startswith("母親的針線盒\n\n母親留下一個鐵製的針線盒的衣裳。")


def test_caption_is_set_aside_not_dropped():
    lines = [hline("第二次的機會", 220, 260, size=72),
             hline("圖：作者攝於退修會", 220, 1140, size=34)]
    lines += [hline("　　三十五歲那年，我的小吃店倒閉了。", 220, 1300 + 80 * i) for i in range(3)]
    body, _, _, aside = st.assemble(lines, W, H)
    assert "攝於" not in body
    assert [ln.role for ln in aside] == ["caption"]


def _result(body, confidence=0.98, low=None, agreement=None):
    return PageResult("x.pdf", 1, "ocr:paddle", False, 1, body, confidence, low or [], [], agreement)


BODY = "我從小在一個不談信仰的家庭長大。" * 5


def test_clean_page_has_no_warnings_but_is_still_flagged_as_ocr():
    result = _result(BODY)
    st.review_state(result, 10)
    assert result.state == "ready" and "ocr" in result.flags


@pytest.mark.parametrize("kwargs, flag", [
    ({"confidence": 0.7}, "low_page_confidence"),
    ({"agreement": 0.9}, "engines_disagree"),
    ({"low": [{"text": "x", "conf": 0.5}] * 3}, "many_low_confidence_lines"),
])
def test_uncertain_pages_need_review(kwargs, flag):
    result = _result(BODY, **kwargs)
    st.review_state(result, 10)
    assert result.state == "needs_review" and flag in result.flags


def test_crisis_text_is_held_for_a_person():
    result = _result(BODY + "那段時間我想過自殺。")
    st.review_state(result, 10)
    assert result.state == "held" and "crisis_adjacent" in result.flags


def test_packet_records_hash_and_source_url():
    result = _result(BODY)
    st.review_state(result, 10)
    data = st.packet([result], {"x.pdf": "https://example.org/x.pdf"})
    row = data["rows"][0]
    assert data["method"] == st.VERSION
    assert row["source_url"] == "https://example.org/x.pdf" and len(row["body_sha256"]) == 64


def test_output_must_stay_out_of_the_repository():
    with pytest.raises(st.Refused):
        st._work_file(Path(st._ROOT) / "pipeline" / "packet.json")
    assert st._work_file(Path(st._ROOT) / "pipeline" / "work" / "packet.json")


def test_preview_escapes_page_text():
    result = _result("<script>alert(1)</script>" + BODY)
    st.review_state(result, 10)
    page = st.preview(st.packet([result], {}), {})
    assert "<script>" not in page and "&lt;script&gt;" in page
