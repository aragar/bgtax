// The page in Bulgarian: the same lookup as src/bgtax/words.py, which says how the pairs are written.
const inBulgarian = (() => {
  const PAIRS = /*pairs*/{texts: {}, values: {}, names: {}}, HOLE = /\{(\w+)\}/, own = (part, text) => Object.hasOwn(PAIRS[part], text) ? PAIRS[part][text] : null;
  const KINDS = {n: "([+−-]?\\d[\\d.,]*%?)", cur: "([A-Z]{3})", d: "(\\d{4}-\\d\\d-\\d\\d|\\d\\d\\.\\d\\d\\.\\d{4})", day: "(\\d{1,2} [A-Z][a-z]{2,3}(?: \\d{4})?)"}, ANY = "((?:(?:Inc|Ltd|Corp|Co|No)\\. |(?![.?!] )[\\s\\S])+?)";
  const patterns = Object.fromEntries(Object.entries(PAIRS).map(([part, pairs]) => [part, Object.entries(pairs).filter(([text]) => HOLE.test(text)).map(([text, other]) => {
    const parts = text.split(HOLE);
    return {names: parts.filter((_, i) => i % 2), other, size: parts.filter((_, i) => !(i % 2)).join("").length,
      pattern: new RegExp("^" + parts.map((x, i) => i % 2 ? (Object.hasOwn(KINDS, x.replace(/\d+$/, "")) ? KINDS[x.replace(/\d+$/, "")] : ANY) : x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("") + "$")};
  }).sort((a, b) => b.size - a.size)]));
  const swapped = (x) => (x[0] === x[0].toUpperCase() ? x[0].toLowerCase() : x[0].toUpperCase()) + x.slice(1);
  const one = (text, part) => {
    const other = () => { const said = exactly(swapped(text), part); return said && swapped(said); };
    return exactly(text, part) ?? other() ?? (/^[^]+\.$/.test(text) && !/^[^]+\.\.$/.test(text) ? ((said) => said && said + ".")(one(text.slice(0, -1), part)) : null);
  };
  const exactly = (text, part) => {
    const exact = own(part, text);
    if (exact !== null) return exact;
    for (const {pattern, names, other} of patterns[part]) {
      const m = text.match(pattern);
      const said = m && Object.fromEntries(names.map((name, i) => [name, held(name.replace(/\d+$/, ""), m[i + 1])]));
      if (m && !Object.values(said).includes(null)) return other.replace(/\{(\w+)\}/g, (_, name) => said[name]);
    }
    return null;
  };
  const held = (kind, text) => /^(file|q)$/.test(kind) ? text : (/^(t|day)$/.test(kind) ? one(text, "texts") ?? one(text, "values") : kind === "who" ? one(text, "names") : null) ?? (/\b[a-z]{2,} [a-z]{2,}\b/.test(text) ? null : text);
  const known = new Map();
  const look = (text) => {
    const parts = text.split(/(?<=[.?!]) (?=[^a-zа-я\s])/), said = [];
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
