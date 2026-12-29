#!/usr/bin/env node
// The function each line of a TypeScript/JavaScript file sits in, from the TypeScript parser (used by symbols.py).
//
// stdin:  {"root": "<repo>", "files": {"<path>": [<line>, ...]}}
// stdout: {"<path>": {"<line>": {"path": ["Home", "submit"], "start": 1124, "end": 1190}}}   path [] = module level
//         {"<path>": {"error": "..."}} when a file can't be read.
//
// A scope is named when it has a name the code gives it: a function, class, method, accessor or constructor, or a
// function stored in a variable or property, including through a wrapper call (const submit = useCallback(async () => ...)).
// Anonymous callbacks (onClick={() => ...}, useEffect(() => ...), .map(x => ...)) are not scopes: their lines belong to
// the named function around them.
//
// The parser is `typescript` from checks/node_modules (cd checks && npm install), or the path in ATLAS_TYPESCRIPT.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(here, "../checks/package.json"));
const ts = require(process.env.ATLAS_TYPESCRIPT || "typescript");

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const out = {};

function nameOf(node) {
  const named = (n) => (n && n.name && (ts.isIdentifier(n.name) || ts.isStringLiteral(n.name) || ts.isPrivateIdentifier(n.name)) ? n.name.text : null);
  if (ts.isFunctionDeclaration(node) || ts.isClassDeclaration(node) || ts.isMethodDeclaration(node)
      || ts.isGetAccessorDeclaration(node) || ts.isSetAccessorDeclaration(node)) return named(node);
  if (ts.isConstructorDeclaration(node)) return "constructor";
  if (ts.isClassExpression(node) && node.name) return node.name.text;
  if (ts.isArrowFunction(node) || ts.isFunctionExpression(node) || ts.isClassExpression(node)) {
    let cur = node, up = node.parent;
    // Through brackets, casts and wrapper calls (const submit = useCallback(async () => ..., deps), memo(fn), forwardRef(fn)).
    // Not through other calls: in `const rows = items.map((x) => ...)` the callback isn't "rows".
    for (;;) {
      if (ts.isParenthesizedExpression(up) || ts.isAsExpression(up) || ts.isNonNullExpression(up)
          || (ts.isSatisfiesExpression && ts.isSatisfiesExpression(up))) { cur = up; up = up.parent; continue; }
      if (ts.isCallExpression(up) && up.arguments[0] === cur && WRAPPER.test(calleeName(up.expression))) { cur = up; up = up.parent; continue; }
      break;
    }
    if ((ts.isVariableDeclaration(up) || ts.isPropertyAssignment(up) || ts.isPropertyDeclaration(up)) && up.initializer === cur
        && up.name && (ts.isIdentifier(up.name) || ts.isStringLiteral(up.name))) return up.name.text;
    if (ts.isExportAssignment(up)) return "default";
    if (ts.isFunctionExpression(node) && node.name) return node.name.text;
  }
  return null;
}

// Calls that wrap a function and hand back a function (or a component) with the same job.
const WRAPPER = /^(use(Callback|Memo|Event|EffectEvent)|memo|forwardRef|cache|debounce|throttle|once)$/;

function calleeName(expr) {
  if (ts.isIdentifier(expr)) return expr.text;
  if (ts.isPropertyAccessExpression(expr)) return expr.name.text;
  return "";
}

for (const [file, lines] of Object.entries(input.files)) {
  let text;
  try { text = fs.readFileSync(path.join(input.root, file), "utf8"); } catch (e) { out[file] = { error: String(e.message || e) }; continue; }
  const kind = /\.tsx$/.test(file) ? ts.ScriptKind.TSX : /\.jsx$/.test(file) ? ts.ScriptKind.JSX
    : /\.(js|mjs|cjs)$/.test(file) ? ts.ScriptKind.JS : ts.ScriptKind.TS;
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
  const scopes = []; // [startLine, endLine, chain]
  const visit = (node, chain) => {
    const name = nameOf(node);
    let inner = chain;
    if (name) {
      const start = sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;
      const end = sf.getLineAndCharacterOfPosition(node.end).line + 1;
      inner = [...chain, name];
      scopes.push([start, end, inner]);
    }
    ts.forEachChild(node, (child) => visit(child, inner));
  };
  visit(sf, []);
  const answer = {};
  for (const line of lines) {
    let best = null;
    for (const s of scopes) if (s[0] <= line && line <= s[1] && (!best || s[2].length > best[2].length)) best = s;
    answer[line] = best ? { path: best[2], start: best[0], end: best[1] } : { path: [], start: 0, end: 0 };
  }
  out[file] = answer;
}
process.stdout.write(JSON.stringify(out));
