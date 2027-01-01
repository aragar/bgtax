{
const $ = (id) => document.getElementById(id), all = (q, at = document) => [...at.querySelectorAll(q)];
const make = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const YEARS = /*years*/[2026], USES = /*uses*/{}, CSV = /*csv*/{}, EXTRA = /*extra*/{}, GUIDES = /*guides*/{}, COUNTRIES = /*countries*/[], PYODIDE = new URL(/*pyodide*/"pyodide/", document.baseURI).href, PACKAGES = new URL("packages.json", document.baseURI).href, RUNTIME = /*runtime*/"", WORKER = /*worker*/"";
const STEPS = {files: "Files", extra: "Other", result: "Tax", form: "Form"}, MONEY = ["EUR", "BGN", "USD", "GBP", "CHF", "PLN", "SEK", "NOK", "DKK", "CZK", "CAD", "AUD", "HKD", "JPY"];
const S = {year: YEARS[0], used: ["salary"], files: {}, salary: {}, reliefs: {}, health: {}, purchases: [], payouts: [], income: [], isins: [], without: [], review: {}};        // without: the files that the person goes on without
const EMPTY = JSON.stringify(S);
let view = "files", stale = true, busy = "", changed = false, own = null, folder = "", before = [];       // busy: "files" while files are read, "copy" for a safe copy, "tax" for all that uses everything entered. own: what the person had entered, while the example is open. before: what they used in an earlier draft

// ---- the language. Everything is written in English, and each text is looked up when it is put on the page
const told = new WeakMap();                // {what: [the English, what is shown]} of a text, or of an element with a label
const LABELS = ["aria-label", "placeholder"];
let bulgarian = navigator.language.toLowerCase().startsWith("bg");
const fixed = (n) => { const near = n.closest("[lang], [translate=no]"); return n.closest("[translate=no], script, style, textarea") || near !== document.documentElement && near.lang === "bg" && !("turned" in near.dataset); };       // names from files, and the words of the law and the form
const turn = (node, what, now, put) => {
  const kept = told.get(node) ?? {}, english = kept[what]?.[1] === now ? kept[what][0] : now;
  const shown = bulgarian ? english.replace(/\S[\s\S]*\S|\S/, (text) => inBulgarian(text.replace(/\s+/g, " "))?.replace(/ /, /^\d+\u00a0/.test(text) ? "\u00a0" : " ") ?? text) : english;
  told.set(node, {...kept, [what]: [english, shown]});
  if (shown !== now) put(shown);
  return shown !== english;
};
const turnText = (node) => {
  const on = node.parentElement;
  if (!node.data.trim() || !on || fixed(on)) return;
  turn(node, "text", node.data, (x) => { node.data = x; });
  const texts = [...on.childNodes].map(n => told.get(n)?.text).filter(Boolean), speaks = texts.some(x => x[0] !== x[1]) ? "bg" : "turned" in on.dataset || texts.some(x => /[a-z]{2} [a-z]{2}/.test(x[0])) ? "en" : "";
  if (speaks && on.closest("[lang]").lang !== speaks) { on.lang = speaks; on.dataset.turned = ""; }      // for a screen reader
};
const turnLabel = (n, what) => { if (n.hasAttribute(what) && !fixed(n)) turn(n, what, n.getAttribute(what), (x) => n.setAttribute(what, x)); };
const turnAll = (top) => {
  if (top.nodeType === 3) return turnText(top);
  if (top.nodeType !== 1) return;
  const texts = document.createTreeWalker(top, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) turnText(texts.currentNode);
  for (const what of LABELS) for (const n of [top, ...all(`[${what}]`, top)]) turnLabel(n, what);
};
const english = (n) => { const texts = document.createTreeWalker(n, NodeFilter.SHOW_TEXT); let out = ""; while (texts.nextNode()) { const x = texts.currentNode, kept = told.get(x)?.text; out += kept?.[1] === x.data ? kept[0] : x.data; } return out; };
const speak = () => { document.documentElement.lang = bulgarian ? "bg" : "en"; $("language").textContent = bulgarian ? "English" : "Български"; $("language").lang = bulgarian ? "en" : "bg"; turnAll(document.body); document.title = english(document.querySelector("h1")) && document.querySelector("h1").textContent; };
$("language").onclick = () => { bulgarian = !bulgarian; speak(); };
new MutationObserver((seen) => { for (const m of seen) if (m.type === "childList") m.addedNodes.forEach(turnAll); else if (m.type === "characterData") turnText(m.target); else turnLabel(m.target, m.attributeName); })
  .observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: LABELS});

// ---- the Python side
let worker, waiting = {}, count = 0, ready;
const ask = (fn, args = [], move = []) => new Promise(done => { waiting[++count] = done; worker.postMessage({id: count, fn, args}, move); });
const start = () => ready ??= (async () => {
  worker = new Worker(URL.createObjectURL(new Blob([WORKER], {type: "text/javascript"})), {type: "module"});
  worker.onmessage = ({data}) => { if (data.progress) { if (starting) progress("Starting the app. The first time takes a little longer.", data.progress); return; } waiting[data.id]?.(data.value); delete waiting[data.id]; };
  worker.onerror = (err) => { for (const done of Object.values(waiting)) done({error: "The app could not start in this browser. " + (err.message || "")}); waiting = {}; };
  const r = await ask("start", [PYODIDE, PACKAGES, RUNTIME && new URL(RUNTIME, document.baseURI).href, S.year]);
  if (r.error) { ready = null; worker.terminate(); }
  return r;
})();
let starting = false;
const lock = () => {                       // greys out only what the work uses. The steps, and everything that opens, stay usable
  $("filefields").disabled = !!busy; $("otherfields").disabled = busy === "tax"; $("leave").disabled = !!busy; $("year").disabled = !!busy || !!own;
  all("#result :is(button:not([data-step]), input, select)").forEach(n => n.disabled = !!busy);
};
const run = async (what, work) => {        // one thing at a time, with its problems shown on the page
  if (busy) return;
  const at = document.activeElement;
  busy = what; lock(); problem("");
  try {
    starting = true;
    const r = await start(); starting = false;
    if (r.error) problem(r.error); else await work();
  } catch (err) { problem(String(err.message || err)); }
  starting = false; busy = ""; lock(); $("wait").hidden = true;
  if (document.activeElement === document.body && at?.isConnected) at.focus({preventScroll: true});      // a greyed out button loses the keyboard's place
  if (what !== "tax") follow();
};
const follow = () => {                     // works out the tax if the person went to it meanwhile
  if (busy || !ready || !stale || $("copy").open || view !== "result" && view !== "form") return;
  const said = english($("error")); work(); if (said) problem(said);
};
const progress = (text, part) => { $("wait").hidden = false; $("doing").textContent = text; $("bar").style.width = Math.round(100 * part) + "%"; };
const problem = (text) => { $("error").textContent = text; $("error").hidden = !text; if (text) $("error").scrollIntoView({block: "center"}); };

// ---- steps
$("steps").append(...Object.entries(STEPS).map(([k, text]) => { const b = make("button", {type: "button", textContent: text}); b.dataset.step = k; return b; }));
const go = (to) => {
  view = to; problem("");
  all("[data-view]").forEach(s => s.hidden = s.dataset.view !== to);
  draw(); scrollTo(0, 0);
  if (to === "result" || to === "form") { if (stale) work(); else if (to === "form") sheets(); }
};
const draw = () => {
  const names = Object.keys(STEPS), at = names.indexOf(view);
  [...$("steps").children].forEach((b, i) => { b.className = i < at ? "done" : ""; b.ariaCurrent = names[i] === view ? "step" : null; });
  $("example").hidden = !own; lock(); all("[data-own]").forEach(n => n.hidden = !!own);
  $("early").hidden = !!own || view === "result" || view === "form" || new Date(Date.now() + 2 * 3600e3).getUTCFullYear() > S.year;      // the year ends at midnight in Bulgaria
  all(".y").forEach(n => n.textContent = S.year);
  $("year").value = S.year; $("nosalary").checked = $("salary").hidden = !S.used.includes("salary");
  $("readsalary").hidden = !($("typesalary").hidden = $("nosalary").parentElement.hidden = has("certificate"));
  if (S.used.includes("amundi") || S.payouts.length || S.purchases.some(r => /^AMUNDI( |$)/.test(r.symbol?.trim()))) $("plan").open = true;
  if (Object.values(S.health).some(x => x)) $("healthbox").open = true;
  $("more").hidden = !!own || !Object.keys(S.files).length;
  $("norelief").checked = $("reliefs").hidden = !!S.reliefs.none; $("withoutcash").checked = !!S.reliefs.without_cash;
  drawFiles();
  if ($("otherfields").contains(document.activeElement)) return;      // the person may be typing there while a file is read
  $("taxable").value = S.salary.taxable ?? ""; $("withheld").value = S.salary.tax_withheld ?? ""; $("relief").value = S.reliefs.amount ?? "";
  for (const n of all("[data-health]")) n.value = S.health[n.dataset.health] ?? "";
  for (const k of Object.keys(ROWS)) drawRows(k);
};
const example = async () => {
  await run("tax", async () => {
    progress("Opening the example", .5);
    const r = await ask("example");
    if (r.error) { await ask("leave"); return problem(r.error); }
    own = {entered: JSON.stringify(S), changed, before}; before = [];
    Object.assign(S, JSON.parse(EMPTY), r.ok); shown = {}; stale = true; changed = false;
    await check();
  });
  if (own) go("result"); else follow();
};
const leave = async () => {
  if (busy || !own) return;
  const mine = own;
  own = null; shown = {}; ask("leave");             // the worker takes one call after the other
  Object.assign(S, JSON.parse(mine.entered)); changed = mine.changed; before = mine.before; stale = true;
  $("result").replaceChildren(); $("form").replaceChildren(); go("files");
};
const touched = () => { stale = changed = true; };

// ---- step 1: the files
$("year").append(...YEARS.map(y => make("option", {textContent: y, value: y})));
$("year").onchange = async (ev) => { S.year = Number(ev.target.value); S.review = {}; S.without = []; for (const f of Object.values(S.files)) f.partial = false; touched(); draw(); await recheck(); if (view === "result" || view === "form") work(); };
$("answers").onchange = async (ev) => {
  try {
    const got = JSON.parse(await ev.target.files[0].text()), rows = (k) => (Array.isArray(got[k]) ? got[k] : []).map(r => Object.fromEntries(ROWS[k].map(f => [f.key, String(r[f.key] ?? "")])));
    if (got.example) { ev.target.value = ""; return problem("That file belongs to the example, not to your own draft."); }
    if (!YEARS.includes(got.year)) throw 0;
    Object.assign(S, {year: got.year, used: got.used.filter(k => k in USES || k === "salary" || k === "other"), salary: {taxable: got.salary?.taxable, tax_withheld: got.salary?.tax_withheld},
      reliefs: {amount: got.reliefs?.amount, without_cash: got.reliefs?.without_cash === true, none: got.reliefs?.none === true},
      health: Object.fromEntries(all("[data-health]").map(n => [n.dataset.health, got.health?.[n.dataset.health]])),
      purchases: rows("purchases"), payouts: rows("payouts"), income: rows("income"), isins: rows("isins"), without: (Array.isArray(got.without) ? got.without : []).filter(t => typeof t === "string"), review: got.review ?? {}});
    before = [...S.used];
    for (const f of ofYear()) uses(f.kind ?? f.type);
    touched(); draw(); recheck();
  } catch { problem('That is not an "Отговори" file from this app.'); }
  ev.target.value = "";
};

const check = async () => {                // what was read from each file. A file that is refused for one year can be right for another
  const kinds = Object.fromEntries(Object.entries(S.files).map(([n, f]) => [n, f.kind ??= f.type]).filter(([, k]) => k));
  const r = await ask("check", [JSON.stringify(kinds), S.year, JSON.stringify(Object.keys(kinds).filter(n => S.files[n].partial))]);
  if (r.error) return problem(r.error);
  for (const [n, c] of Object.entries(r.ok)) Object.assign(S.files[n], {type: c.card && !c.older ? kinds[n] : null, older: c.older ?? 0, why: c.why ?? "", early: !!c.early, card: c.card, notes: c.notes, wants: c.wants ?? []});
  for (const f of Object.values(S.files)) {        // a file of an earlier year doesn't say that a platform was used in this one
    const k = owner(f.kind ?? f.type);
    if (f.older) unused(k); else if (k && !S.used.includes(k)) S.used.push(k);
  }
};
const recheck = async () => { if (Object.values(S.files).some(f => f.kind)) { await run("files", async () => { progress("Reading your files", .5); await check(); }); draw(); } };
const day = (text) => new Date(text).toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric", timeZone: "UTC"});
const days = (first, last) => `${first.slice(0, 4) === last.slice(0, 4) ? day(first).slice(0, -5) : day(first)} to ${day(last)}`;
const plural = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
let shown = {}, ways = {};                 // the cards that the person opened or closed, and what was wrong then. The guides that are open
const way = (type) => {                   // only where the platform itself describes it
  if (!GUIDES[type]) return [];
  const [steps, help] = GUIDES[type];
  return [make("ol", {}, ...steps.map(s => make("li", {textContent: s.replace("{year}", S.year)}))), make("a", {href: help, target: "_blank", rel: "noopener", textContent: "The platform's own help"})];
};
const guide = (type) => GUIDES[type] ? [make("details", {className: "way", open: !!ways[type], ontoggle: (ev) => { ways[type] = ev.target.open; }}, make("summary", {textContent: "Where to find it"}), ...way(type))] : [];
const drawCard = (name) => {
  const {card: c, notes = [], partial} = S.files[name], agreed = partial && notes.length === 1, bad = c?.unread.length || c?.differs.length || notes.length && !agreed, wrong = JSON.stringify([c?.unread, c?.differs, notes]);
  if (!c) return make("div", {className: "read bad"}, make("header", {}, make("div", {}, make("b", {textContent: name, translate: false})), make("span", {className: "tag no", textContent: S.files[name].early ? "Not counted" : "Not used"})), make("p", {textContent: S.files[name].why}), ...countButton(name), ...copyButton(name), removeButton(name));
  const left = c.left.reduce((n, [, rows]) => n + rows.length, 0), line = (text) => make("p", {textContent: text});
  const counts = c.read.filter(([what]) => /^\d/.test(what)), brief = counts.length ? counts.flatMap(([what], i) => [i ? ", " : "", what.replace(" ", "\u00a0")]) : c.read.slice(0, 1).flatMap(([what, sums]) => [what, " ", sums[0] ?? ""]);          // each text by itself, so that it can be looked up
  const card = make("details", {className: "read" + (bad ? " bad" : ""), open: shown[name]?.wrong === wrong ? shown[name].open : !!bad},
    make("summary", {}, make("div", {}, make("b", {textContent: name, translate: false}), make("small", {}, c.first ? days(c.first, c.last) : "", c.account ? `${c.first ? ", " : ""}account …${c.account}` : ""), make("small", {}, ...brief)),
      make("span", {className: "tag" + (bad ? " no" : ""), textContent: c.unread.length ? plural(c.unread.length, "row") + " not read" : c.differs.length ? "Total differs" : agreed ? "Ends early" : notes.length ? "Check" : c.rows ? "All read" : "Read"})),
    c.read.length ? make("dl", {}, ...c.read.flatMap(([what, sums]) => [make("dt", {textContent: what}), make("dd", {textContent: sums.join("\n")})])) : line("Nothing to declare was found in it."),
    ...(c.unread.length ? [line(c.unread.length === 1 ? "This is not in your draft:" : "These are not in your draft:"), make("pre", {}, ...c.unread.map(row => make("div", {textContent: row, translate: /^(Page \d+ is a picture$|\d+ more trades? in the )/.test(row)})))] : []),
    ...c.differs.map(([what, read, printed]) => line(`${what}: the app read ${read}, the statement says ${printed}.`)),
    ...(c.matches && !c.differs.length ? [make("p", {className: "ok", textContent: "✓ Matches the total" + (c.matches > 1 ? "s" : "") + " in the statement"})] : []),
    ...notes.map(line),
    ...(left ? [make("details", {}, make("summary", {textContent: plural(left, "row") + " left out"}), ...c.left.flatMap(([why, rows]) => [make("h4", {textContent: why[0].toUpperCase() + why.slice(1)}), make("pre", {textContent: rows.join("\n"), translate: false})]))] : []),
    removeButton(name));
  card.firstChild.onclick = () => { shown[name] = {open: !card.open, wrong}; };      // stays as the person left it when the list is drawn again
  return card;
};
const ofYear = () => Object.values(S.files).filter(f => !f.older);           // older: its year, if it is from before this one, so that it can only say something about shares
const has = (type) => Object.values(S.files).some(f => f.type === type);
const needs = () => Object.entries(USES).filter(([k]) => S.used.includes(k)).flatMap(([k, u]) => Object.entries(u.files).map(([type, what], i) => ({type, what, name: u.name, unused: !i && !filesOf(k) && k}))).map(n => {
  const [csv, c] = Object.entries(CSV).find(([k, c]) => has(k) && [...c.replaces, ...c.optional].includes(n.type)) ?? [];
  if (!c) return {...n, optional: n.type in EXTRA};
  return c.replaces.includes(n.type) && !has(n.type) ? {...n, type: csv, what: c.what} : {...n, optional: c.optional.includes(n.type)};
}).filter(n => !n.optional || ofYear().some(f => (f.type ?? f.kind) === n.type || f.wants?.includes(n.type)));      // an optional file is named only if it would add something
const owner = (type) => Object.keys(USES).find(k => type in USES[k].files || CSV[type]?.replaces.some(t => t in USES[k].files));
const removeButton = (name) => { const b = make("button", {type: "button", textContent: "Remove", ariaLabel: "Remove " + name}); b.dataset.remove = name; return b; };
const countButton = (name) => {             // a statement that ends early counts if the person says so
  if (!S.files[name].early) return [];
  const b = make("button", {type: "button", className: "go", textContent: "Count it anyway", ariaLabel: "Count it anyway: " + name}); b.dataset.count = name; return [b, " "];
};
const copyButton = (name) => {              // only where there is text to copy, and more is wrong than the last day
  if (!S.files[name].text || own || S.files[name].early) return [];
  const b = make("button", {type: "button", textContent: "Report this file"}); b.dataset.copy = name; return [b];
};
const SEND = "This opens a form on GitHub, where you need an account. Paste the copy there and send it. Until you do, nothing is sent.";
let copied = "";                          // the file in the window with the copy
const safeCopy = (name, keep = false) => run("copy", async () => {
  progress("Making the copy", .5); $("copytext").readOnly = $("keep").disabled = true;
  const r = await ask("report", [name, S.files[name].kind ?? null, S.year, keep]); $("copytext").readOnly = false;
  if (r.error) { $("copy").close(); return problem(r.error); }
  copied = name; $("keep").checked = keep; $("keep").disabled = false; $("heads").hidden = !r.ok.headings; $("headings").textContent = r.ok.headings; $("copied").textContent = SEND;
  $("copytext").value = r.ok.text;
  $("same").textContent = !r.ok.known ? r.ok.headings ? "" : "If a hidden word is a heading, type it back." : r.ok.same ? "✓ The copy fails in the same way, so it shows the problem." : "The copy fails in another way, because its amounts are invented. It still shows the layout. Say in the report what the app told you.";
  if (!$("copy").open) $("copy").showModal(); $("copytext").scrollTop = 0;
});
$("copytext").oninput = () => { $("keep").disabled = true; };       // a new copy would lose what the person changed
$("keep").onchange = (ev) => safeCopy(copied, ev.target.checked);
$("copyopen").onclick = (ev) => {         // at once, because a browser lets a page copy only while the click lasts
  if (busy) return ev.preventDefault();   // the copy is being made again
  let text = $("copytext").value, done = false;
  if (text.length > 60000) text = text.slice(0, 60000).replace(/\n.*$/, "\nThe rest is too long for a report.");      // a report takes 65536 signs
  const fence = "~".repeat(Math.max(5, ...(text.match(/~+/g) ?? []).map(x => x.length)) + 1);
  const put = (e) => { e.clipboardData.setData("text/plain", `${fence}\n${text.trimEnd()}\n${fence}\n`); e.preventDefault(); done = true; };       // as it is, not as headings, links or names of people
  document.addEventListener("copy", put);
  $("copytext").select(); document.execCommand("copy"); document.removeEventListener("copy", put);
  $("copied").textContent = done ? "✓ Copied. Paste it under \"Invented example\" and send the form. Until you do, nothing is sent." : "This browser didn't let the page copy it. Copy the text yourself, or save it.";
  if (!done) ev.preventDefault();
};
$("copyclose").onclick = () => $("copy").close();
$("copysave").onclick = () => run("copy", () => give(new Blob([$("copytext").value], {type: "text/plain"}), "bgtax report.txt"));
$("copy").addEventListener("close", () => { $("copytext").value = ""; follow(); });
const uses = (type) => { for (const k of [owner(type), type === "certificate" && "salary"]) if (k && !S.used.includes(k)) S.used.push(k); };
const filesOf = (k) => ofYear().filter(f => owner(f.kind ?? f.type) === k).length;
const unused = (k) => { if (k && !filesOf(k) && !before.includes(k)) { S.used = S.used.filter(x => x !== k); S.without = S.without.filter(t => owner(t) !== k); } };
const drop = (name) => {                   // a platform goes with its last file, unless an earlier draft had it: then its file is missing
  const {older, kind, type} = S.files[name], k = owner(kind ?? type);
  delete S.files[name]; delete shown[name]; ask("remove", [name]);
  if (k && !older && !filesOf(k)) S.without = S.without.filter(t => owner(t) !== k);
  unused(k);
};
const drawPlatforms = () => $("platforms").replaceChildren(...Object.values(USES).map(u => make("div", {className: "need"}, make("div", {}, make("b", {textContent: u.name}),
  ...Object.entries(u.files).flatMap(([type, what]) => [make("p", {textContent: what}), ...guide(type)])))));
const drawFiles = () => {
  if ($("platforms").dataset.year !== String(S.year)) { $("platforms").dataset.year = S.year; drawPlatforms(); }
  const files = Object.entries(S.files), out = needs().map(n => {
    const mine = files.filter(([, f]) => f.type === n.type), refused = files.filter(([, f]) => !f.type && !f.older && f.kind === n.type), cards = [...mine, ...refused].map(([name]) => drawCard(name));
    const title = make("div", {}, make("b", {textContent: n.name}), " ", n.what), button = (text, onclick) => make("button", {type: "button", textContent: text, ariaLabel: `${text}: ${n.name}, ${n.what}`, onclick});
    if (cards.length) return make("div", {className: "need"}, title, ...(mine.length || refused.some(([, f]) => f.early) ? [] : guide(n.type)), ...cards);
    if (n.optional) return make("details", {className: "way", open: !!ways[n.type], ontoggle: (ev) => { ways[n.type] = ev.target.open; }}, make("summary", {textContent: `You can also add: ${n.what}`}),
      make("p", {textContent: `${EXTRA[n.type] ?? "It shows where each sale was made, which can lower the tax"}. You don't need it.`}), ...way(n.type));
    if (S.without.includes(n.type)) { title.append(make("br"), make("small", {textContent: "Left out of the tax."})); return make("div", {className: "need"}, title, button("Undo", () => { S.without = S.without.filter(t => t !== n.type); touched(); draw(); $("statements").focus({preventScroll: true}); })); }
    return make("div", {className: "need"}, title, make("span", {className: "tag no", textContent: "Missing"}),
      n.unused ? button("I didn't use it", () => { S.used = S.used.filter(k => k !== n.unused); before = before.filter(k => k !== n.unused); touched(); draw(); $("statements").focus({preventScroll: true}); })
        : button("Go on without it", () => { S.without.push(n.type); touched(); draw(); $("statements").focus({preventScroll: true}); }), ...guide(n.type));
  });
  const shown = needs().map(n => n.type), more = files.filter(([, f]) => f.type && !shown.includes(f.type));
  if (more.length) out.push(make("h3", {textContent: "Also counted", style: "margin-top:24px"}), ...more.map(([name, f]) => make("div", {className: "need"},
    make("div", {}, make("b", {textContent: f.type === "return" ? "The return you filed last year" : USES[owner(f.type)]?.name ?? ""})), drawCard(name))));
  const older = files.filter(([, f]) => f.older).sort(([, a], [, b]) => b.older - a.older);
  if (older.length) out.push(make("h3", {textContent: "From earlier years", style: "margin-top:24px"}), make("p", {className: "soft", textContent: "Only for what you bought then."}), ...older.map(([name, f]) => make("div", {className: "need"},
    make("div", {}, make("b", {textContent: USES[owner(f.kind)]?.name ?? "The list that the app saved"})), drawCard(name))));
  const rest = files.filter(([, f]) => !f.type && !f.older && !shown.includes(f.kind));
  if (rest.length) out.push(make("h3", {textContent: "Not used", style: "margin-top:24px"}), ...rest.map(([name, f]) => {
    const pick = make("select", {ariaLabel: "What is " + name}, make("option", {value: "", textContent: "Leave it out"}), ...(f.why.includes("picture") ? [make("option", {value: "amundi", textContent: "It is from Amundi"})] : []));
    pick.dataset.kind = name;
    return make("div", {className: "need"}, make("div", {}, make("span", {textContent: name, translate: false}), make("br"), make("small", {textContent: f.why + (f.text && !f.kind ? ". Enter its income in the next step, so that it counts." : "")})), ...(f.why.includes("picture") ? [pick] : []), ...copyButton(name), removeButton(name));
  }));
  $("needed").replaceChildren(...out);
};
const add = (list) => run("files", async () => {
  stale = true;                             // so that no older tax is shown as the new one
  const files = [...list];                  // any file is accepted: a phone may hide or rename types, so the app looks inside
  for (const [i, f] of files.entries()) {
    progress(`Reading ${f.name}`, i / files.length);
    let name = f.name;
    for (let n = 2; name in S.files; n++) name = f.name.replace(/(\.[^.]*)?$/, (end) => ` (${n})${end}`);
    const bytes = new Uint8Array(await f.arrayBuffer()), r = await ask("add", [name, bytes], [bytes.buffer]);
    if (r.error) { problem(r.error); continue; }
    if (Object.values(S.files).some(x => x.id === r.ok.id)) { await ask("remove", [name]); continue; }      // the same file twice
    S.files[name] = r.ok; touched();
    uses(r.ok.type);
    if (r.ok.type) await check();
    draw();
  }
});
$("statements").onchange = (ev) => { const list = [...ev.target.files]; ev.target.value = ""; add(list); };
for (const [name, over] of [["dragover", true], ["dragleave", false], ["drop", false]]) $("drop").addEventListener(name, (ev) => { ev.preventDefault(); if (busy) ev.dataTransfer.dropEffect = "none"; $("drop").classList.toggle("over", over && !busy); if (name === "drop") add(ev.dataTransfer.files); });
$("needed").addEventListener("click", (ev) => {
  const {remove, count} = ev.target.dataset;
  if (busy || !remove && !count) return;
  if (remove) drop(remove); else S.files[count].partial = true;
  touched(); draw(); recheck().then(() => { if (count) all("[data-remove]").find(b => b.dataset.remove === count)?.closest(".read").querySelector("summary")?.focus({preventScroll: true}); });       // where it says what was read
});
$("needed").addEventListener("change", (ev) => { const name = ev.target.dataset.kind; if (name && ev.target.value) { S.files[name].kind = S.files[name].type = ev.target.value; uses(ev.target.value); touched(); draw(); recheck(); } });

// ---- step 2: what no file says
const num = {type: "number", inputMode: "decimal", min: 0, step: "any"};
const ROWS = {
  purchases: [{key: "symbol", label: "Symbol"}, {key: "acquired", label: "Bought on", type: "date"}, {key: "quantity", label: "Quantity", ...num}, {key: "cost", label: "Total price paid", ...num}, {key: "currency", label: "Currency", options: MONEY},
    {key: "broker", label: "Broker", list: "brokers"}],
  payouts: [{key: "date", label: "Paid out on", type: "date"}, {key: "units", label: "Units", ...num}, {key: "amount", label: "Amount", ...num}, {key: "currency", label: "Currency", options: MONEY},
    {key: "payslip", label: "Taxed with your salary?", options: [["", "I don't know yet"], ["yes", "Yes"], ["no", "No"]]}, {key: "plan", label: "Plan, if you have several"}],
  income: [{key: "platform", label: "Platform"}, {key: "code", label: "Kind", options: [["603", "Interest (603)"], ["601", "Penalty (601)"], ["606", "Other (606)"]]}, {key: "amount", label: "Amount before tax", ...num}, {key: "currency", label: "Currency", options: MONEY}, {key: "date", label: "Date, if not in euro", type: "date"},
    {key: "tax", label: "Tax withheld abroad", ...num}, {key: "country", label: "In which country?", options: [["", "None"], ...COUNTRIES]}],
  isins: [{key: "symbol", label: "Symbol"}, {key: "isin", label: "ISIN"}],
};
const drawRows = (k) => $(k).replaceChildren(...S[k].map((row, i) => make("div", {className: "entry"}, ...ROWS[k].map(({key, label, options, list, ...props}) => {
  const field = options ? make("select", {}, ...options.map(o => make("option", {value: [o].flat()[0], textContent: [o].flat().at(-1)}))) : make("input", props);
  if (list) field.setAttribute("list", list);
  field.value = row[key] ?? ""; field.oninput = () => { row[key] = field.value; touched(); };
  return make("label", {}, label, field);
}), make("button", {type: "button", textContent: "Remove", onclick: () => { S[k].splice(i, 1); touched(); drawRows(k); }}))));
$("nosalary").onchange = (ev) => { S.used = S.used.filter(k => k !== "salary"); if (!ev.target.checked) S.used.push("salary"); touched(); draw(); };
for (const [id, key] of [["taxable", "taxable"], ["withheld", "tax_withheld"]]) $(id).oninput = (ev) => { S.salary[key] = ev.target.value; touched(); };
$("relief").oninput = (ev) => { S.reliefs.amount = ev.target.value; touched(); };
for (const n of all("[data-health]")) n.oninput = () => { S.health[n.dataset.health] = n.value; touched(); };
for (const [id, key] of [["norelief", "none"], ["withoutcash", "without_cash"]]) $(id).onchange = (ev) => { S.reliefs[key] = ev.target.checked; touched(); draw(); };

// ---- steps 3 and 4: the tax, and the form with the figures in it
const sheets = formGuide($("form"), "", english);
const show = (r) => {
  if (r.error) return problem(r.error);
  const open = new Set(all("#result details[open] > summary h3").map(english));
  S.review = r.ok.review; S.without = r.ok.without; folder = r.ok.folder; $("result").innerHTML = r.ok.html; $("form").innerHTML = r.ok.form; sheets();        // made by the app, with every value from a file escaped
  all("#result summary h3").forEach(h => { if (open.has(english(h))) h.closest("details").open = true; });
};
const work = () => { $("result").replaceChildren(); $("form").replaceChildren(); if (busy) return; return run("tax", async () => { progress("Working out the tax", .6); const r = await ask("draft", [JSON.stringify(S)]); if (!r.error) stale = false; show(r); }); };
$("result").addEventListener("submit", (ev) => { ev.preventDefault(); const form = Object.fromEntries(new FormData(ev.target)); run("tax", async () => { changed = true; show(await ask("act", [JSON.stringify(form)])); }); });
const give = async (file, name) => {      // false: the person chose not to save it
  if (window.claude?.use) {
    const downloads = await window.claude.use("downloads");
    if (!downloads) throw new Error("This view can't save files. Open the page in a browser.");
    try { await downloads.save({filename: name, data: file}); } catch (err) { if (err.code === "declined") return false; throw err; }
  } else {
    const a = make("a", {href: URL.createObjectURL(file), download: name}); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  }
  return true;
};
const save = () => run("tax", async () => {
  progress("Making the folder", .5);
  const r = await ask("zip", [JSON.stringify(S)]), name = `${folder}.zip`;
  if (r.error) return problem(r.error);
  if (await give(new Blob([r.ok], {type: "application/zip"}), name)) changed = false;
});
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("button"); if (!b) return;
  if (b.dataset.step) go(b.dataset.step);
  if (b.dataset.add) { S[b.dataset.add].push(Object.fromEntries(ROWS[b.dataset.add].map(f => [f.key, {code: "603", currency: "EUR"}[f.key] ?? ""]))); touched(); drawRows(b.dataset.add); $(b.dataset.add).lastChild.querySelector("input").focus(); }
  if ("save" in b.dataset) save();
  if (b.dataset.copy) safeCopy(b.dataset.copy);
  if (b.dataset.example) b.dataset.example === "open" ? example() : leave();
});
addEventListener("beforeunload", (ev) => { if (own ? own.changed : changed) ev.preventDefault(); });
draw(); speak();
}
