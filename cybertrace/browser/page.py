"""What is on the open page: the controls a navigator may pick, and reasons to stop."""

import re
from dataclasses import dataclass

from cybertrace_contracts.agents import PageElement
from playwright.async_api import ElementHandle, Page

MAX_ELEMENTS = 200
MAX_TEXT = 100_000
CONTROLS = "input, textarea, select, button, a[href], [role=button], [contenteditable=true]"
CAPTCHA_PARTS = "[class*=captcha i], [id*=captcha i], [src*=captcha i], [title*=captcha i]"
CAPTCHA_WORDS = re.compile(r"captcha|not a robot|verify (that )?you are (a )?human", re.IGNORECASE)
LOGIN_PARTS = "input[type=password], input[autocomplete=one-time-code]"
# The kind and visible name of one control, or null for one that must not be offered.
DESCRIBE = """element => {
  const box = element.getBoundingClientRect();
  const style = getComputedStyle(element);
  if (!box.width || !box.height || style.visibility === 'hidden') return null;
  if (element.disabled || element.readOnly) return null;
  const tag = element.tagName.toLowerCase();
  const type = (element.getAttribute('type') || '').toLowerCase();
  let role = 'button';
  if (tag === 'a' && element.getAttribute('role') !== 'button') role = 'link';
  else if (tag === 'select') role = 'select';
  else if (tag === 'textarea' || element.isContentEditable) role = 'text_input';
  else if (tag === 'input') {
    if (['checkbox', 'radio'].includes(type)) role = 'checkbox';
    else if (['', 'text', 'search', 'tel', 'email', 'url'].includes(type)) role = 'text_input';
    else if (!['submit', 'button', 'image'].includes(type)) return null;
  }
  const named = element.labels && element.labels[0] ? element.labels[0].innerText : '';
  const shown = role === 'text_input' ? '' : (element.value || element.innerText || '');
  const label = element.getAttribute('aria-label') || named || element.getAttribute('placeholder')
    || shown || element.getAttribute('title') || element.getAttribute('name') || '';
  return { role, label: label.replace(/\\s+/g, ' ').trim().slice(0, 200) };
}"""


@dataclass(frozen=True)
class Control:
    element: PageElement
    handle: ElementHandle


async def controls(page: Page, filled: set[str], tried: set[str]) -> list[Control]:
    """The visible controls of the page and its frames. A label says what was done to it."""
    found: list[Control] = []
    for frame in page.frames:
        for handle in await frame.query_selector_all(CONTROLS):
            described = await handle.evaluate(DESCRIBE)
            if described is None:
                continue
            label = str(described["label"])
            if label in filled and described["role"] == "text_input":
                label += " [filled]"
            elif label in tried:
                label += " [tried]"
            ref = f"e{len(found) + 1}"
            element = PageElement(ref=ref, role=described["role"], label=label)
            found.append(Control(element, handle))
            if len(found) == MAX_ELEMENTS:
                return found
    return found


async def visible_text(page: Page) -> str:
    texts = []
    for frame in page.frames:
        body = await frame.query_selector("body")
        if body:
            texts.append(await body.inner_text())
    return "\n".join(texts)[:MAX_TEXT]


async def stop_reason(page: Page) -> str | None:
    """A check for people, or a login. The system never tries to get past either."""
    for frame in page.frames:
        if await frame.query_selector(CAPTCHA_PARTS):
            return "CAPTCHA"
        for handle in await frame.query_selector_all(LOGIN_PARTS):
            if await handle.is_visible():
                return "LOGIN_REQUIRED"
    return "CAPTCHA" if CAPTCHA_WORDS.search(await visible_text(page)) else None
