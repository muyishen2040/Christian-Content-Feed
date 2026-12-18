"""Claude tiebreaker on disputed lines, with a fake client (no network)."""

import json
from types import SimpleNamespace

import pytest

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from pipeline import scanned_text as st  # noqa: E402
from pipeline.scanned_text import Line  # noqa: E402
from pipeline.tiebreak import ClaudeTiebreaker  # noqa: E402


class FakeClient:
    def __init__(self, reply=None, stop_reason="end_turn", fail=False):
        self.reply, self.stop_reason, self.fail, self.sent = reply, stop_reason, fail, []
        self.messages = self

    def create(self, **kwargs):
        if self.fail:
            raise RuntimeError("no network")
        self.sent.append(kwargs)
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(self.reply, ensure_ascii=False))])


@pytest.fixture
def page(tmp_path):
    path = tmp_path / "page.png"
    Image.new("L", (400, 200), 255).save(path)
    return path


def _line(text, alt):
    return Line(text, (20, 20, 380, 60), 0.99, alt=alt)


def test_disputed_only_for_characters():
    assert st._disputed("大專聯考追在眉睫", "大專聯考迫在眉睫")
    assert not st._disputed("只是虛空一當時", "只是虛空!當時")
    assert not st._disputed("神的愛", "神的愛")


def test_sure_close_answer_replaces_line(page):
    ln = _line("大專聯考追在眉睫，", "大專聯考迫在眉睫,")
    client = FakeClient([{"i": 1, "text": "大專聯考迫在眉睫，", "sure": True}])
    tb = ClaudeTiebreaker(client)
    assert tb(page, [ln], vertical=False) is False
    assert ln.text == "大專聯考迫在眉睫，"
    sent = client.sent[0]["messages"][0]["content"]
    assert sum(1 for c in sent if c["type"] == "image") == 1  # one crop, never the whole page


def test_unsure_far_or_failed_answers_keep_local_text_and_flag(page):
    for client in (FakeClient([{"i": 1, "text": "大專聯考迫在眉睫，", "sure": False}]),
                   FakeClient([{"i": 1, "text": "完全不同的一句話寫在這裡", "sure": True}]),
                   FakeClient([], stop_reason="refusal"),
                   FakeClient(fail=True)):
        ln = _line("大專聯考追在眉睫，", "大專聯考迫在眉睫,")
        assert ClaudeTiebreaker(client)(page, [ln], vertical=False) is True
        assert ln.text == "大專聯考追在眉睫，"


def test_review_state_uses_tiebreak_flags():
    base = dict(file="f", page=1, method="ocr:ppocr6", vertical=False, columns=1,
                body="我" * 80, confidence=0.99, low_confidence_lines=[], set_aside=[], agreement=0.9)
    done = st.PageResult(**base, flags=["tiebreak_done"])
    st.review_state(done, 10)
    unsure = st.PageResult(**base, flags=["tiebreak_unsure"])
    st.review_state(unsure, 10)
    plain = st.PageResult(**base)
    st.review_state(plain, 10)
    assert done.state == "ready" and unsure.state == "needs_review" and plain.state == "needs_review"
