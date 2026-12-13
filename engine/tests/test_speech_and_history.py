from jarvis.brain.history import count_images, prune_images
from jarvis.brain.speech import SentenceSplitter


class TestSentenceSplitter:
    def test_emits_complete_sentences_as_they_arrive(self):
        s = SentenceSplitter()
        assert s.feed("On it. Open") == ["On it."]
        assert s.feed("ing Spotify now") == []
        assert s.feed("! Then") == ["Opening Spotify now!"]
        assert s.flush() == "Then"

    def test_question_marks_and_newlines(self):
        s = SentenceSplitter()
        assert s.feed("Ready?\nYes") == ["Ready?"]
        assert s.feed("\n") == ["Yes"]

    def test_does_not_split_decimals_or_abbreviations(self):
        s = SentenceSplitter()
        assert s.feed("It costs 3.50 dollars, e.g. a coffee. Next") == ["It costs 3.50 dollars, e.g. a coffee."]

    def test_does_not_split_urls(self):
        s = SentenceSplitter()
        assert s.feed("Going to example.com now. ") == ["Going to example.com now."]

    def test_flush_empty(self):
        s = SentenceSplitter()
        assert s.flush() == ""
        s.feed("Done. ")
        assert s.flush() == ""

    def test_strips_markdown_for_the_ear(self):
        s = SentenceSplitter()
        assert s.feed("**Done**, opened `notepad`. ") == ["Done, opened notepad."]


def img_result(tid):
    return {
        "type": "tool_result",
        "tool_use_id": tid,
        "toolset_name": "computer",
        "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}],
    }


def history_with(n_images):
    msgs = [{"role": "user", "content": "do it"}]
    for i in range(n_images):
        msgs.append({"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "screenshot"}]})
        msgs.append({"role": "user", "content": [img_result(f"t{i}")]})
    return msgs


def test_count_images():
    assert count_images(history_with(7)) == 7


def test_no_prune_under_limit():
    msgs = history_with(20)
    assert prune_images(msgs, max_images=20, keep_last=5) is False
    assert count_images(msgs) == 20


def test_prunes_in_one_batch_down_to_keep_last():
    msgs = history_with(21)
    assert prune_images(msgs, max_images=20, keep_last=5) is True
    assert count_images(msgs) == 5
    # the newest five survive
    survivors = [m["content"][0]["tool_use_id"] for m in msgs[1:] if m["role"] == "user" and
                 any(c.get("type") == "image" for c in m["content"][0]["content"])]  # fmt: skip
    assert survivors == ["t16", "t17", "t18", "t19", "t20"]


def test_pruned_results_keep_ids_and_toolset_name():
    msgs = history_with(21)
    prune_images(msgs, max_images=20, keep_last=5)
    first = msgs[2]["content"][0]
    assert first["tool_use_id"] == "t0"
    assert first["toolset_name"] == "computer"
    assert first["content"] == [{"type": "text", "text": "[older screenshot removed]"}]


def test_extra_image_blocks_after_results_are_pruned_too():
    msgs = history_with(20)
    msgs[-1]["content"].append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "B"}})
    assert prune_images(msgs, max_images=20, keep_last=2) is True
    assert count_images(msgs) == 2
