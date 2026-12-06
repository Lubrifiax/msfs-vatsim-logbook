// Extrait les segments de texte des fichiers JS (littéraux, gabarits, concaténations)
const fs = require("fs");
const acorn = require("acorn");
const walk = require("acorn-walk");

const files = process.argv.slice(2);
const out = [];

function splitTags(s) {
  // découpe sur les balises HTML ; renvoie les morceaux de texte
  return s.split(/<[^>]*>/g);
}

for (const file of files) {
  const src = fs.readFileSync(file, "utf8");
  const ast = acorn.parse(src, { ecmaVersion: "latest", sourceType: "script", locations: true });
  const skip = new Set();
  const emit = (parts, node) => {
    // parts: array of strings and {ph: exprSrc}
    let s = "", phs = [];
    for (const p of parts) {
      if (typeof p === "string") s += p;
      else { s += `\u0001${phs.length}\u0002`; phs.push(p.ph); }
    }
    for (let seg of splitTags(s)) {
      if (!/[A-Za-zÀ-ÿ]{2,}/.test(seg.replace(/\u0001\d+\u0002/g, ""))) continue;
      // renumber placeholders inside the segment
      const used = [];
      const txt = seg.replace(/\u0001(\d+)\u0002/g, (_, i) => { used.push(+i); return `{${used.length - 1}}`; });
      const exprs = used.map((i) => phs[i]);
      out.push({ file: file.split("/").pop(), line: node.loc.start.line, text: txt, exprs });
      // variants : split at placeholders that may produce HTML
      if (exprs.some((e) => /</.test(e) || /^\w+\(/.test(e) && !/^(esc|fmtNum|Math\.\w+|String|Number|fmtDur|fmtDate|minTxt|inHg|hhmm)\(/.test(e))) {
        const pieces = seg.split(/\u0001(\d+)\u0002/);
        // pieces alternates text, idx, text...
        let cur = "", curPh = [];
        const flush = () => {
          if (/[A-Za-zÀ-ÿ]{2,}/.test(cur.replace(/\{\d+\}/g, ""))) out.push({ file: file.split("/").pop(), line: node.loc.start.line, text: cur, exprs: curPh, variant: true });
          cur = ""; curPh = [];
        };
        for (let k = 0; k < pieces.length; k++) {
          if (k % 2 === 0) cur += pieces[k];
          else {
            const e = phs[+pieces[k]];
            if (/</.test(e) || /^\w+\(/.test(e) && !/^(esc|fmtNum|Math\.\w+|String|Number|fmtDur|fmtDate|minTxt|inHg|hhmm)\(/.test(e)) flush();
            else { cur += `{${curPh.length}}`; curPh.push(e); }
          }
        }
        flush();
      }
    }
  };
  const flat = (n, acc) => {
    if (n.type === "BinaryExpression" && n.operator === "+") { flat(n.left, acc); flat(n.right, acc); }
    else if (n.type === "Literal" && typeof n.value === "string") { acc.push(n.value); skip.add(n); }
    else if (n.type === "TemplateLiteral") { tpl(n, acc); skip.add(n); }
    else acc.push({ ph: src.slice(n.start, n.end) });
    return acc;
  };
  const tpl = (n, acc = []) => {
    n.quasis.forEach((q, i) => {
      acc.push(q.value.cooked ?? q.value.raw);
      if (i < n.expressions.length) acc.push({ ph: src.slice(n.expressions[i].start, n.expressions[i].end) });
    });
    return acc;
  };
  walk.fullAncestor(ast, (node, st, ancestors) => {
    if (node.type === "BinaryExpression" && node.operator === "+") {
      const parent = ancestors[ancestors.length - 2];
      if (parent && parent.type === "BinaryExpression" && parent.operator === "+") return;
      const acc = flat(node, []);
      if (acc.some((p) => typeof p === "string")) emit(acc, node);
    }
  });
  walk.full(ast, (node) => {
    if (skip.has(node)) return;
    if (node.type === "Literal" && typeof node.value === "string") emit([node.value], node);
    if (node.type === "TemplateLiteral") emit(tpl(node, []), node);
  });
}
fs.writeFileSync("/home/claude/i18n/raw.json", JSON.stringify(out, null, 1));
console.log(out.length);
