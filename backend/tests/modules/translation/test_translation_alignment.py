from backend.app.modules.translation.translation_alignment import accept_entries, source_key


def _items(*texts):
    return [{"index": i, "source": source_key(t), "text": t} for i, t in enumerate(texts, 1)]


def _reply(*rows):
    return [{"index": i, "source": s, "text": t} for i, s, t in rows]


def test_shifted_lines_are_refused_and_the_rest_kept():
    items = _items("给你安排的事情少了", "多了这么多", "回去工作吧")
    reply = _reply((1, "给你安排的事", "A+B"), (2, "回去工作吧", "C"))
    assert accept_entries(items, reply) == {1: "A+B"}


def test_punctuation_spacing_and_case_do_not_matter():
    items = _items("Hello, you", "？！")
    assert accept_entries(items, _reply((1, "hello ,", "A"), (2, "", "B"))) == {1: "A", 2: "B"}


def test_repeated_lines_are_accepted_in_place():
    assert accept_entries(_items("妈", "妈"), _reply((1, "妈", "A"), (2, "妈", "B"))) == {1: "A", 2: "B"}


def test_unknown_numbers_repeats_and_blanks_are_ignored():
    reply = _reply((1, "妈", "A"), (1, "妈", "X"), (9, "妈", "Y"), (2, "爸", " "))
    assert accept_entries(_items("妈", "爸"), [*reply, "junk", {"text": "no number"}]) == {1: "A"}


def test_reply_without_any_source_counts_only_when_complete():
    items = _items("一", "二")
    assert accept_entries(items, [{"index": 1, "text": "A"}, {"index": 2, "text": "B"}]) == {1: "A", 2: "B"}
    assert accept_entries(items, [{"index": 1, "text": "A"}]) == {}
