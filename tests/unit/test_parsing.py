"""Step 15: untrusted files are read in a child process with limits, or refused."""

import asyncio

import pytest

from cybertrace.capture import parsing
from cybertrace.capture.parsing import Kind, Refused, read_pages
from tests.unit.pdfs import compressed_bomb, encrypted_pdf, pdf, pdf_of, stream, writes


def read(data: bytes, kind: Kind = "pdf", timeout_s: float = 20) -> list[str]:
    return asyncio.run(read_pages(kind, data, timeout_s))


def refusal(data: bytes, timeout_s: float = 20) -> str:
    with pytest.raises(Refused) as refused:
        read(data, timeout_s=timeout_s)
    return refused.value.reason


def test_each_page_keeps_its_place() -> None:
    assert read(pdf("First page", "Call 98765 43210")) == ["First page", "Call 98765 43210"]


def test_characters_that_break_pages_or_the_database_are_removed() -> None:
    assert parsing.clean("a\fb\x00c\ud800") == "a\nbc?"


def test_an_encrypted_file_is_refused() -> None:
    assert refusal(encrypted_pdf()) == "ENCRYPTED"


@pytest.mark.parametrize("data", [b"%PDF-1.7\nnot really", b"%PDF-", pdf_of([])])
def test_a_broken_file_is_refused(data: bytes) -> None:
    assert refusal(data) in ("BROKEN", "UNREADABLE")


def test_a_compressed_bomb_is_refused_without_filling_the_memory() -> None:
    bomb = compressed_bomb()
    assert len(bomb) < 2_000_000
    assert refusal(bomb) in ("TOO_LARGE", "BROKEN", "UNREADABLE")


def test_too_many_pages_are_refused() -> None:
    assert refusal(pdf_of([stream(writes("x"))] * 501)) == "TOO_MANY_PAGES"


def test_too_much_text_is_refused() -> None:
    assert refusal(pdf("a" * 600_000, "b" * 600_000)) == "TOO_MUCH_TEXT"


def test_a_slow_file_is_stopped() -> None:
    assert refusal(pdf("x"), timeout_s=0.001) == "TOO_SLOW"


def test_only_the_visible_text_of_a_page_is_kept() -> None:
    page = (
        b"<html><head><title>Shop</title><style>p {color: red}</style></head>"
        b"<body><script>steal('98765')</script><h1>Offers &amp; deals</h1>"
        b"<p>Pay   to <b>ravi@okaxis</b></p><template>hidden</template></body></html>"
    )
    assert read(page, "html") == ["Shop\nOffers & deals\nPay to ravi@okaxis"]
    assert read("வணக்கம்".encode(), "plain") == ["வணக்கம்"]
