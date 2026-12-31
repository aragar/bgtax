// The page in Bulgarian: the same lookup as src/bgtax/words.py, which says how the pairs are written.
const inBulgarian = (() => {
  const PAIRS = /*pairs*/{texts: {}, values: {}, names: {}}, HOLE = /\{(\w+)\}/, own = (part, text) => Object.hasOwn(PAIRS[part], text) ? PAIRS[part][text] : null;
  const KINDS = {n: "([+−-]?\\d(?:[\\d.,]*\\d)?%?)", cur: "([A-Z]{3})", d: "(\\d{4}-\\d\\d-\\d\\d|\\d\\d\\.\\d\\d\\.\\d{4})", day: "(\\d{1,2} [A-Z][a-z]{2,3}(?: \\d{4})?)", s: "([^]+)"}, ANY = "((?:(?:Inc|Ltd|Corp|Co|No)\\. |(?![.?!] )[\\s\\S])+?)";
  const TYPED = ["entered by you", "Payouts that you entered"];          // what stands for a file if you typed it in
  const FILE = new RegExp(`^(?![^]*(?:: |\\d{4}-\\d\\d-\\d\\d in ))[^]*\\.[A-Za-z]{3,5}(?:, (?:page|row|sheet) \\S+)*(?:(?:, | and )(?:${TYPED.join("|")}))*(?:, (?![^]*\\b[a-z]{2,} [a-z]{2,}\\b)[^;]+)?$`);
  const NOT_NAME = /(?:^|: )(?:[Ii]t|[Tt]hey|(?:[Tt]he|[Tt]his|[Yy]our) [a-z][^]*)$|; |\.(?:pdf|csv|xlsx|docx)\b/;
  const patterns = Object.fromEntries(Object.entries(PAIRS).map(([part, pairs]) => [part, Object.entries(pairs).filter(([text]) => HOLE.test(text)).map(([text, other]) => {
    const parts = text.split(HOLE);
    const words = parts.filter((_, i) => !(i % 2));
    return {names: parts.filter((_, i) => i % 2), other, words, size: words.join("").length,
      pattern: new RegExp("^" + parts.map((x, i) => i % 2 ? (Object.hasOwn(KINDS, x.replace(/\d+$/, "")) ? KINDS[x.replace(/\d+$/, "")] : ANY) : x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("") + "$")};
  }).sort((a, b) => b.size - a.size)]));
  const swapped = (x) => (x[0] === x[0].toUpperCase() ? x[0].toLowerCase() : x[0].toUpperCase()) + x.slice(1);
  const seen = {texts: new Map(), values: new Map(), names: new Map()};          // a list looks up the same parts many times
  const one = (text, part) => {
    if (!seen[part].has(text)) seen[part].set(text, best(text, part));
    return seen[part].get(text);
  };
  const best = (text, part) => {           // of all pairs that fit, the one with the most words of its own counts
    const either = (x) => { const found = exactly(x, part), other = found ?? exactly(swapped(x), part); return found ?? (other ? [other[0], swapped(other[1])] : [0, null]); };
    const [size, said] = either(text);
    if (text.endsWith(".")) {
      const [more, other] = text.length > 1 && text.at(-2) !== "." ? either(text.slice(0, -1)) : [0, null];
      if (other && more >= size) return other + (other.endsWith(".") ? "" : ".");
    } else {
      const [more, other] = either(text + ".");
      if (more > size + 1) return other.endsWith("г.") ? other : other.replace(/\.$/, "");          // „г.“ keeps the full stop, because it is short for a word
    }
    return said;
  };
  const exactly = (text, part) => {        // [how many letters of its own the pair has, the other text]
    const exact = own(part, text);
    if (exact !== null) return [[...text].length, exact];
    for (const {pattern, words, names, other, size} of patterns[part]) {
      const m = text.startsWith(words[0]) && text.endsWith(words.at(-1)) && words.every((x) => text.includes(x)) && text.match(pattern);          // its own words first, because that is much faster
      if (m && part === "values" && m.slice(1).some((x) => x.includes("; "))) continue;          // a list, which `held` takes apart
      const said = m && Object.fromEntries(names.map((name, i) => [name, held(name.replace(/\d+$/, ""), m[i + 1])]));
      if (m && !Object.values(said).includes(null)) {
        const made = other.replace(/\{(\w+)\}/g, (_, name) => said[name]).replaceAll("г..", "г.").replaceAll(" в въвед", " във въвед");
        return [size, TYPED.some((x) => text.startsWith(x)) ? made[0].toUpperCase() + made.slice(1) : made];
      }
    }
    return null;
  };
  const held = (kind, text) => {
    if (kind === "q") return text;
    if (kind === "file") return FILE.test(text) || TYPED.includes(text) ? text.replace(new RegExp(TYPED.join("|"), "g"), (x) => PAIRS.names[x]) : null;
    if (kind === "s") return look(text);
    const plain = (x) => /\b[a-z]{2,} (?:[a-z]{2,}\b|\d{4}-\d\d-\d\d)|\d{4}-\d\d-\d\d [a-z]{2,}\b/.test(x) ? null : x;
    if (/^(t|day)$/.test(kind)) {
      const said = text.split(/; (?:and )?/).map((x) => one(x, "texts") ?? one(x, "values") ?? plain(x));
      return said.includes(null) ? null : said.join("; ");
    }
    return NOT_NAME.test(text) ? null : (kind === "who" ? one(text, "names") : null) ?? plain(text);
  };
  const known = new Map();
  const look = (text) => {
    const parts = text.split(/(?<=[.?!]) (?=[^a-zа-я\s]|[^\s.?!]+\.(?:pdf|csv|xlsx|docx)\b)/), said = [];
    for (let at = 0, end; at < parts.length; at = end) {
      let found = null;
      for (end = parts.length; end > at && (found = one(parts.slice(at, end).join(" "), "texts")) === null; end -= 1);
      if (found === null) return null;
      said.push(found);
    }
    return said.join(" ");
  };
  return (text) => {                       // null: it has no pair
    if (!known.has(text)) known.set(text, look(text));
    return known.get(text);
  };
})();
