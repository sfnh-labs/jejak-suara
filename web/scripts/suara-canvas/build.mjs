/**
 * Packs the home page for the "Jejak Suara Screens" design canvas: the page's own code, with a
 * snapshot of its data and pictures, as files for the canvas's `project/` folder.
 *   node scripts/suara-canvas/build.mjs <out>     (needs `next dev -p 3100` running)
 */
import { build } from "esbuild";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url)), WEB = resolve(HERE, "../.."), BASE = "http://127.0.0.1:3100";
const out = resolve(process.argv[2], "project"), dir = join(out, "suara");
mkdirSync(dir, { recursive: true });

// --- the data: 12 topics, their speakers' stories, a pool for comics, every quote's record
// next dev answers 500 while it compiles, so those are asked again.
async function get(p, q, tries = 5) {
  const r = await fetch(`${BASE}/suara${p}?${new URLSearchParams(q)}`);
  if (r.ok) return r.json();
  if (r.status === 404) return null;
  if (!tries) throw new Error(`${r.status} for ${p} ${JSON.stringify(q)}`);
  await new Promise((f) => setTimeout(f, 1500));
  return get(p, q, tries - 1);
}
async function each(list, f) {
  let i = 0;
  await Promise.all(Array.from({ length: 6 }, async () => { while (i < list.length) await f(list[i++]); }));
}
const src = readFileSync(join(WEB, "src/lib/suara.ts"), "utf8");
const topics = [...src.match(/const WALL[\s\S]*?\n\];/)[0].matchAll(/q: "([^"]+)"/g)].map((m) => m[1]);
const stages = [], cerita = {}, pool = {}, items = new Map(), catatan = {};
await each(topics.map((q, i) => [q, i]), async ([q, i]) => { stages[i] = await get("/panggung", { q }); });
await each(stages.flatMap((s) => s.faces.map((f) => [s.q, f.id])), async ([q, tokoh]) => {
  const s = await get("/cerita", { q, tokoh });
  if (s) cerita[`${q}|${tokoh}`] = s;
});
for (const q of topics) pool[q] = new Set();
await each(topics.flatMap((q) => [1, 2, 3, 4, 5, 6, 7, 8].map((acak) => [q, acak])), async ([q, acak]) => {
  for (const page of await get("/komik", { q, tokoh: "", acak, isi: 4 })) for (const { portrait: _p, face: _f, ...i } of page.turns) { items.set(i.id, i); pool[q].add(i.id); }
});
for (const [key, s] of Object.entries(cerita)) for (const { group: _g, ...i } of s.quotes) if (i.event) { items.set(i.id, i); pool[key.split("|")[0]].add(i.id); }
const ids = new Set([...items.keys(), ...stages.flatMap((s) => s.faces.flatMap((f) => f.says.map((x) => x.id)))]);
await each([...ids], async (id) => { const d = await get("/catatan", { id }); if (d) catatan[id] = { ...d, record: null }; });
const byDate = (a, b) => items.get(a).date.localeCompare(items.get(b).date) || a - b;
const data = { stages, cerita, catatan, items: [...items.values()].map((i) => ({ ...i, record: null })), pool: Object.fromEntries(topics.map((q) => [q, [...pool[q]].sort(byDate)])) };

// --- the pictures those can show, made smaller
const map = (file, name) => Function(`return ${readFileSync(join(WEB, "src/lib", file), "utf8").match(new RegExp(`${name}[^=]*= (\\{[\\s\\S]*?\\n\\})`))[1]}`)();
const events = map("peristiwa-images.ts", "PERISTIWA_IMAGES");
const wanted = new Set(JSON.stringify(data).match(/\/images\/[^"\\]+/g));
for (const i of data.items) if (events[i.event]) wanted.add(`/images/peristiwa/${events[i.event]}`);
for (const p of [...wanted]) if (p.endsWith("-avatar.webp")) wanted.add(p.replace("-avatar", ""));
writeFileSync(join(process.argv[2], "pictures.txt"), [...wanted].join("\n"));
const pictures = JSON.parse(execFileSync(process.env.PYTHON ?? "python3", [join(HERE, "shrink.py"), join(WEB, "public"), join(process.argv[2], "pictures.txt")], { maxBuffer: 1 << 28 }));
const js = (x) => JSON.stringify(x).replace(/[<\u0080-\uffff]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
// The canvas leaves out files over 2 MB, so everything goes in parts under that.
const parts = ["data", "records"];
const { catatan: records, ...rest } = data;
writeFileSync(join(dir, "data.js"), `window.__suara=${js({ ...rest, pictures: {} })};\n`);
writeFileSync(join(dir, "records.js"), `window.__suara.catatan=${js(records)};\n`);
const lots = [[]];
let full = 0;
for (const [path, b64] of Object.entries(pictures)) {
  if (full + b64.length > 1_800_000) { lots.push([]); full = 0; }
  lots[lots.length - 1].push([path, b64]);
  full += b64.length;
}
for (const [n, lot] of lots.entries()) {
  parts.push(`pictures-${n + 1}`);
  writeFileSync(join(dir, `pictures-${n + 1}.js`), `Object.assign(window.__suara.pictures,${js(Object.fromEntries(lot))});\n`);
}
for (const f of parts) if (statSync(join(dir, `${f}.js`)).size > 2_000_000) throw new Error(`${f}.js is over the canvas's limit`);

// --- the page's code, with the few things a canvas doesn't have stood in for
const swap = (text, from, to) => { if (!text.includes(from)) throw new Error(`not in the source any more: ${from}`); return text.replace(from, to); };
await build({
  entryPoints: [join(HERE, "entry.tsx")], outfile: join(dir, "app.js"), bundle: true, format: "iife", globalName: "JejakSuara",
  jsx: "automatic", target: "es2022", tsconfig: join(WEB, "tsconfig.json"), logLevel: "warning",
  define: { "window.history": "__history", fetch: "__fetch", "process.env.NODE_ENV": '"production"' }, inject: [join(HERE, "stand-ins.ts")],
  plugins: [{
    name: "canvas", setup(b) {
      b.onResolve({ filter: /^react(\/jsx-runtime)?$/ }, () => ({ path: join(HERE, "react.ts") }));
      b.onResolve({ filter: /^next\/(link|navigation)$/ }, () => ({ path: join(HERE, "next.tsx") }));
      b.onResolve({ filter: /(^|\/)(localDb|db)$|^node:/ }, () => ({ path: "none", namespace: "none" }));
      b.onLoad({ filter: /.*/, namespace: "none" }, () => ({ contents: "export const lquery = null, lqueryOne = null, DatabaseSync = null, query = null, queryOne = null;", loader: "js" }));
      b.onLoad({ filter: /suara\/Panggung\.tsx$/ }, ({ path }) => ({ loader: "tsx", contents:
        swap(readFileSync(path, "utf8"), '"Pencarian gagal. Coba lagi."', '"Di kanvas ini hanya 12 topik di bawah"') }));
      b.onLoad({ filter: /suara\/shareImage\.ts$/ }, () => ({ loader: "ts", contents: 'export const shareImage = async () => "Belum bisa dari kanvas";' }));
    },
  }],
});

// --- base styles, as Next compiled them, without its font files
const page = await (await fetch(`${BASE}/`)).text();
const base = (await (await fetch(BASE + page.match(/\/_next\/static\/css\/app\/layout\.css[^"\\]*/)[0])).text()).replace(/@font-face\s*\{[^}]*\}/g, "");
writeFileSync(join(dir, "base.css"), `${base}\n:root{--font-newsreader:'Newsreader';--font-public-sans:'Public Sans'}\nhtml,body{height:100%}\n`);

// --- the boards
const board = (title, w, h) => `<!doctype html>
<html lang="id">
<head>
<meta charset="utf-8">
<title>${title}</title>
<script src="./support.js"></script>
<link rel="stylesheet" href="suara/base.css">
<link rel="stylesheet" href="suara/app.css">
${[...parts, "app"].map((f) => `<script src="suara/${f}.js"></script>`).join("\n")}
</head>
<body>
<x-dc>
<helmet>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Newsreader:ital,wght@0,400;0,500;0,600;0,700;1,400;1,600&amp;family=Public+Sans:wght@400;500;600;700&amp;display=swap">
<style>
body{margin:0}
</style>
</helmet>
<div style="${w < 600 ? `width: ${w}px; height: ${h}px` : `height: 100vh; min-height: 600px`}; background: #0f1830; color: #fff; font-family: 'Public Sans', system-ui, sans-serif">
<x-import component-from-global-scope="JejakSuara.Panggung"></x-import>
</div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{"$preview":{"width":${w},"height":${h}}}'>
class Component extends DCLogic {
renderVals() { return {}; }
}
</script>
</body>
</html>
`;
writeFileSync(join(out, "Suara.dc.html"), board("Apa kata mereka?", 1440, 900));
writeFileSync(join(out, "Suara-m.dc.html"), board("Apa kata mereka? — ponsel", 390, 844));
console.log({ topics: stages.length, cerita: Object.keys(cerita).length, comicQuotes: items.size, records: Object.keys(catatan).length, pictures: Object.keys(pictures).length });
