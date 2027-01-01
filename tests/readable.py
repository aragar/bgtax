"""Can everyone read and use a page? Checked in the browser, by measuring.

The limits are those of WCAG 2.2, level AA: contrast (1.4.3), width (1.4.10), keyboard (2.1.1, 2.4.7) and the size of what you tap (2.5.8).
WCAG has no smallest size for text, so 13 pixels is our own.
"""

MEASURE = """() => {
  const out = new Set(), at = document.createElement("canvas").getContext("2d", {willReadFrequently: true});
  const color = s => { at.clearRect(0, 0, 1, 1); at.fillStyle = s; at.fillRect(0, 0, 1, 1); return [...at.getImageData(0, 0, 1, 1).data].map((x, i) => i < 3 ? x : x / 255); };
  const mix = (under, over, part) => under.map((x, i) => x + (over[i] - x) * part);
  const paint = (under, c) => mix(under, c.slice(0, 3), c[3]);
  const light = c => c.map(x => (x /= 255) <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4).reduce((sum, x, i) => sum + x * [0.2126, 0.7152, 0.0722][i], 0);
  const css = (el, part) => getComputedStyle(el, part), box = el => el.getBoundingClientRect();
  const seen = el => el.checkVisibility({opacityProperty: true, visibilityProperty: true}) && box(el).width > 1 && box(el).height > 1;
  const words = el => (el.innerText || el.value || el.getAttribute("aria-label") || el.name || el.id || "").trim().replace(/\\s+/g, " ").slice(0, 40);
  const say = (what, el) => out.add(`${what}: <${el.tagName.toLowerCase()}> ${words(el)}`);
  // the color of a point in the element, with everything behind it
  const shown = (el, text) => {
    const chain = []; for (let x = el; x; x = x.parentElement) chain.unshift(x);
    const layer = (n, under) => {
      const s = css(chain[n]), back = paint(under, color(s.backgroundColor));
      return mix(under, n < chain.length - 1 ? layer(n + 1, back) : text ? paint(back, color(text)) : back, +s.opacity);
    };
    return layer(0, color("Canvas").slice(0, 3));
  };
  const read = (el, text) => {
    const s = css(el), size = parseFloat(s.fontSize), large = size >= 24 || size >= 18.66 && s.fontWeight >= 700;
    if (size < 13) say(`text of ${size} pixels`, el);
    if (el.closest(":disabled")) return;
    const [a, b] = [light(shown(el, text)), light(shown(el))].sort((x, y) => y - x), contrast = (a + 0.05) / (b + 0.05);
    if (contrast < (large ? 3 : 4.5)) say(`contrast of ${contrast.toFixed(1)}`, el);
  };
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), done = new Set();
  while (texts.nextNode()) {
    const el = texts.currentNode.parentElement;
    if (!texts.currentNode.data.trim() || done.has(el) || /^(SCRIPT|STYLE|OPTION)$/.test(el.tagName) || !seen(el)) continue;
    done.add(el); read(el, css(el).webkitTextFillColor);
  }
  const USED = "a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex]";
  for (const el of document.querySelectorAll(USED)) {
    const own = el.closest("label") || el.labels?.[0], whole = own && /^(checkbox|radio|file)$/.test(el.type) ? own : el;
    if (!seen(whole)) continue;
    if (el.matches("input,select,textarea")) {
      if (el.value && !/^(checkbox|radio|file)$/.test(el.type)) read(el, css(el).webkitTextFillColor);
      else if (el.placeholder) read(el, css(el, "::placeholder").color);
    }
    let block = el; while (css(block).display === "inline") block = block.parentElement;
    const inText = block !== el && el.matches("a") && block.innerText.trim() !== el.innerText.trim();         // WCAG leaves out a link in a sentence
    const [wide, high] = ["width", "height"].map(side => Math.max(box(el)[side], box(whole)[side]));
    if (!inText && Math.min(wide, high) < 24) say(`only ${Math.round(wide)} by ${Math.round(high)} pixels to tap`, el);
    const by = (el.getAttribute("aria-labelledby") || "").split(" ").map(id => document.getElementById(id)?.innerText || "").join("");
    const name = el.getAttribute("aria-label") || by || [...el.labels || []].map(x => x.innerText).join("") || el.title || (el.matches("input,select,textarea") ? "" : el.innerText);
    if (!name.trim()) say("no label", el);
    if (el.tabIndex < 0 && !el.disabled) say("not reached with the keyboard", el);
  }
  for (const el of document.body.querySelectorAll("*")) {
    if (!seen(el)) continue;
    if (css(el).cursor === "pointer" && css(el.parentElement).cursor !== "pointer" && !el.closest(USED + ",label,:disabled") && !el.querySelector(USED)) say("only for the mouse", el);
    if (el.matches("label") && el.control && !el.control.checkVisibility({visibilityProperty: true})) say("only for the mouse, because its field is hidden", el);
    let roll = el.parentElement; while (roll && !/auto|scroll/.test(css(roll).overflowX)) roll = roll.parentElement;
    if (!roll && (box(el).right > innerWidth + 1 || box(el).left < -1)) say(`${Math.round(Math.max(box(el).right - innerWidth, -box(el).left))} pixels wider than the screen`, el);
  }
  return [...out];
}"""


REACHED = """() => {
  const el = document.activeElement, known = window.reached ??= new Set(), stays = el === window.last;
  window.last = el;
  if (!el || el === document.body) return "end";
  if (stays && (window.times = (window.times || 0) + 1) < 9) return "";            // a date has a place for the day, the month and the year
  if (known.has(el)) return stays ? `the keyboard can't leave: <${el.tagName.toLowerCase()}> ${(el.innerText || el.name || el.id).trim().slice(0, 40)}` : null;
  window.times = 0;
  known.add(el);
  let ring = false;                 // around the field itself, or around the box that stands for it
  for (let x = el, n = 0; x && n < 3; x = x.parentElement, n++) { const s = getComputedStyle(x); ring ||= s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0 && x.checkVisibility({opacityProperty: true}); }
  return ring ? "" : `no ring when the keyboard is on it: <${el.tagName.toLowerCase()}> ${(el.innerText || el.name || el.id).trim().slice(0, 40)}`;
}"""
MISSED = """() => [...(document.querySelector("dialog:modal") || document).querySelectorAll("a[href],button,input:not([type=hidden]),select,textarea,summary")]
  .filter(el => !window.reached.has(el) && !el.matches(":disabled") && el.type !== "radio" && el.checkVisibility({visibilityProperty: true}))
  .map(el => `not reached with the keyboard: <${el.tagName.toLowerCase()}> ${(el.innerText || el.name || el.id).trim().slice(0, 40)}`)"""


def keyboard(page):
    """What the Tab key doesn't reach, and what doesn't show that the keyboard is on it."""
    page.evaluate("() => { window.reached = window.last = undefined; document.activeElement.blur(); getSelection().removeAllRanges(); scrollTo(0, 0); }")
    found, ends = [], 0
    while ends < 3:                     # the first round can start in the middle of the page, where somebody clicked last
        page.keyboard.press("Tab")
        said = page.evaluate(REACHED)
        if said is None:
            break
        ends += said == "end"
        found += [said] if said not in ("", "end") else []
        if "can't leave" in said:
            return found
    return found + page.evaluate(MISSED)


def faults(page):
    """What is hard to read or use on the page as it is now, in light and in dark."""
    found = {}
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme, reduced_motion="reduce")
        page.evaluate("() => Promise.all(document.getAnimations().map(a => a.finished.catch(() => 0)))")            # a field that fades in is still pale
        for fault in page.evaluate(MEASURE):
            found.setdefault(fault, []).append(scheme)
    page.emulate_media(color_scheme="light")
    return [f"{fault} ({' and '.join(where)})" for fault, where in found.items()]
