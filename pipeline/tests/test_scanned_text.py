"""Tests for scanned-text layout, scoring and safety. No OCR engine is needed: lines are synthetic."""

import random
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


def test_vertical_tiers_read_top_tier_first_then_right_to_left():
    top = [vline("　上層右欄", 2000, 300, conf=0.95), vline("上層左欄。", 1900, 300)]
    bottom = [vline("　下層右欄", 2000, 1800), vline("下層左欄。", 1900, 1800)]
    for ln in top:
        ln.tier = 0
    for ln in bottom:
        ln.tier = 1
    body, vertical, columns, _ = st.assemble(bottom + top, W, H, vertical=True)
    assert vertical and columns == 2
    assert body == "上層右欄上層左欄。\n\n下層右欄下層左欄。"


def test_vertical_tiers_without_tags_split_at_a_wide_gap():
    lines = [vline("上層右欄", 2000, 300), vline("上層左欄", 1900, 300),
             vline("下層右欄", 2000, 1800), vline("下層左欄", 1900, 1800)]
    assert [len(t) for t in st._tiers(lines)] == [2, 2]


def test_body_line_or_title_in_the_margin_band_is_not_a_running_header():
    lines = [
        hline("經歷疫情中", 300, 80, size=120),                    # large title in the top band
        hline("　　當新冠肺炎疫情隨時序進入六月初，在台灣已然進入疫情收尾。", 220, 700),
        hline("焦慮如水銀洩地般蔓延開來，害怕與恐懼的情緒迅速傳播，造成", 220, 3250),  # last body line
        hline("靈友", 220, 3330, size=34),                        # running footer
        hline("～～", 220, 3400, size=150),                       # large decoration at the bottom
    ]
    st.classify_margins(lines, W, H, vertical=False)
    assert [ln.role for ln in lines] == ["body", "body", "body", "footer", "footer"]


def test_speckle_share_tells_scanner_noise_from_strokes():
    from PIL import Image, ImageDraw

    strokes = Image.new("L", (400, 400), 255)
    draw = ImageDraw.Draw(strokes)
    for x in range(40, 360, 40):
        draw.line((x, 40, x, 360), fill=0, width=3)
    noisy = strokes.copy()
    rng = random.Random(7)
    for _ in range(1500):
        noisy.putpixel((rng.randrange(1, 399), rng.randrange(1, 399)), 0)
    assert st._speckle_share(strokes) < 0.01
    assert st._speckle_share(noisy) > st.SPECKLE_MAX


def test_vertical_page_with_a_strip_along_the_bottom_is_still_vertical(tmp_path):
    from PIL import Image, ImageDraw

    page = Image.new("L", (800, 1100), 255)
    draw = ImageDraw.Draw(page)
    for x in range(120, 680, 30):              # vertical text columns, two tiers
        for y0, y1 in ((120, 480), (520, 820)):
            for y in range(y0, y1, 22):
                draw.rectangle((x, y, x + 16, y + 16), fill=0)
    for y in range(880, 960, 14):              # a band of horizontal lines (a music staff)
        draw.line((60, y, 740, y), fill=0, width=2)
    path = tmp_path / "page.png"
    page.save(path)
    assert st.image_is_vertical(path)
    tiers = st.vertical_tiers(path)
    assert len(tiers) == 3 and tiers[0][1] < 520 <= tiers[1][1]


def test_merge_takes_characters_from_primary_and_punctuation_from_secondary():
    # PP-OCRv6 reads this type's comma as a middle dot and drops vertical punctuation.
    assert st.merge_text("無法開放學生前來·也在期間", "無法開故學生前來.也在其間") == "無法開放學生前來，也在期間"
    assert st.merge_text("我的禱告回顧往昔", "我的薦告。回顧往昔") == "我的禱告。回顧往昔"
    assert st.merge_text("回家...但後來", "同家；但後來") == "回家；但後來"
    assert st.merge_text("若非......在最近", "若非:;:在最近") == "若非……在最近"
    assert st.merge_text("(Pandemic)·從零星", "(Pandemic).從零星") == "(Pandemic)，從零星"
    assert st.merge_text("馬丁·路德", "馬丁·路德") == "馬丁·路德"
    assert st.merge_text("更愛我們的神o", "更愛我們的禪") == "更愛我們的神。"


def test_merge_replaces_a_simplified_only_character_but_keeps_variant_forms():
    assert st.merge_text("疫情随時序", "疫情隨時序") == "疫情隨時序"
    # 敎 and 却 are old Traditional forms printed in 1976: both are Big5, so the primary reading stays.
    assert st.merge_text("上敎堂却不知", "上教堂卻不知") == "上敎堂却不知"


def test_merge_pairs_vertical_columns_by_position():
    primary = [vline("我的禱告回顧往昔", 1000, 100), vline("從小我就很悲觀", 900, 100)]
    secondary = [vline("我的薦告。回顧往昔", 1002, 100), vline("從小我就很悲觀，", 898, 100)]
    st.merge_lines(primary, secondary, vertical=True)
    assert [ln.text for ln in primary] == ["我的禱告。回顧往昔", "從小我就很悲觀，"]


def test_byline_is_set_aside():
    lines = [hline("‧劉琴‧", 2000, 900), hline("　　第一次上教堂是在初二，是一位同學帶我去的。", 220, 1000)]
    st.classify_margins(lines, W, H, vertical=False)
    assert [ln.role for ln in lines] == ["byline", "body"]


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


def test_merge_katakana_dot_and_line_end_dot_are_commas():
    assert st.merge_text("科技發達・牧長", "科技發達牧長") == "科技發達，牧長"
    assert st.merge_text("我們夫妻更是·", "我們夫妻更是·") == "我們夫妻更是，"


def test_merge_takes_character_over_roman_numeral_lookalike():
    assert st.merge_text("神合用的器Ⅲ。", "神合用的器皿。") == "神合用的器皿。"


def test_last_text_line_in_bottom_band_stays_body():
    lines = [Line(f"第{i}行的內容很長很長", (100, 100 + 70 * i, 900, 160 + 70 * i), 0.99) for i in range(13)]
    lines.append(Line("心世界的機會，感謝主！", (100, 1010, 500, 1070), 0.99))
    lines.append(Line("10", (40, 1110, 70, 1150), 0.99))
    st.classify_margins(lines, 1000, 1160, vertical=False)
    assert lines[-2].role == "body" and lines[-1].role == "page_number"


def test_vertical_page_title_is_read_right_to_left_and_lone_name_is_byline():
    cols = [Line("人從何處來人往何處去書本", (1800 - 70 * i, 100, 1860 - 70 * i, 1000), 0.99) for i in range(6)]
    title = Line("我，救得定必人的洗受而信", (500, 200, 1300, 300), 0.99)
    name = Line("廖碧玉，：", (1000, 700, 1060, 900), 0.99)
    lines = cols + [title, name]
    st.mark_vertical_extras(lines)
    assert title.role == "title" and title.text == "信而受洗的人必定得救，我"
    assert name.role == "byline" and name.text == "廖碧玉"
    assert all(c.role == "body" for c in cols)
