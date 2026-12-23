"""The stand-in extraction agent on the labelled fixtures."""

from cybertrace.agents import evaluate, rules


def test_every_span_is_the_exact_text_in_code_points() -> None:
    for message in evaluate.load("extraction", evaluate.Message):
        for mention in rules.find(message.text, "participant"):
            assert message.text[mention.start : mention.end] == mention.raw_value


def test_accuracy_does_not_fall() -> None:
    numbers = evaluate.extraction()
    assert numbers["precision"] == 1
    assert numbers["recall"] >= 0.85
    assert numbers["labels_right"] >= 0.95
