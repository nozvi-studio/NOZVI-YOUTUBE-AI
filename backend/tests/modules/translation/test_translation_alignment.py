from backend.app.modules.translation.translation_alignment import accept_entries, source_key


def _items(*texts):
    return [{"index": i, "source": source_key(t), "text": t} for i, t in enumerate(texts, 1)]


def _reply(*rows):
    return [{"index": i, "source": s, "text": t} for i, s, t in rows]


def test_shifted_lines_and_the_merged_one_before_them_are_refused():
    items = _items("师兄", "给你安排的事情少了", "多了这么多", "回去工作吧")
    reply = _reply((1, "师兄", "X"), (2, "给你安排的事", "A+B"), (3, "回去工作吧", "C"))
    # Line 2 carries the meaning of line 3 as well; keeping it would say line 3 twice.
    assert accept_entries(items, reply) == {1: "X"}


def test_source_copied_in_full_is_accepted_but_another_line_is_not():
    items = _items("我", "我们明天一起去公司吧", "好")
    good = _reply((1, "我", "A"), (2, "我们明天一起去公司吧", "B"), (3, "好", "C"))
    assert accept_entries(items, good) == {1: "A", 2: "B", 3: "C"}
    # "我们..." starts with "我", yet it is the next line.
    assert accept_entries(items, _reply((1, "我们明天一起去公司吧", "B"), (2, "好", "C"))) == {}


def test_empty_source_everywhere_counts_as_no_source():
    assert accept_entries(_items("一", "二"), _reply((1, "", "A"), (2, "", "B"))) == {1: "A", 2: "B"}


def test_key_tells_similar_lines_apart():
    keys = {source_key(t) for t in ("Do you know him?", "Do you like him?", "Do you want tea?")}
    assert len(keys) == 3
    assert source_key("......你好") == "你好" and source_key("？！") == "？！"


def test_punctuation_spacing_and_case_do_not_matter():
    items = _items("Hello, you", "？！")
    assert accept_entries(items, _reply((1, "hello ,YOU", "A"), (2, "", "B"))) == {1: "A", 2: "B"}


def test_repeated_lines_are_accepted_in_place():
    assert accept_entries(_items("妈", "妈"), _reply((1, "妈", "A"), (2, "妈", "B"))) == {1: "A", 2: "B"}


def test_unknown_numbers_repeats_and_blanks_are_ignored():
    reply = _reply((1, "妈", "A"), (1, "妈", "X"), (9, "妈", "Y"), (2, "爸", " "))
    assert accept_entries(_items("妈", "爸"), [*reply, "junk", {"text": "no number"}]) == {}
    assert accept_entries(_items("妈"), [*reply, "junk"]) == {1: "A"}


def test_reply_without_any_source_counts_only_when_complete():
    items = _items("一", "二")
    assert accept_entries(items, [{"index": 1, "text": "A"}, {"index": 2, "text": "B"}]) == {1: "A", 2: "B"}
    assert accept_entries(items, [{"index": 1, "text": "A"}]) == {}
