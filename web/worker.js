// Runs the Python app away from the page, so that the page stays responsive.
let session, call, own;           // own: the person's visit, while the example is open
self.onmessage = async ({data: {id, fn, args}}) => {
  try {
    if (fn === "start") return postMessage({id, value: await start(...args)});
    if (!session) throw new Error("The app has not started");
    if (fn === "example") { leave(); own = session; session = py.runPython('import shutil; shutil.rmtree("/example", ignore_errors=True); web.Session("/example", "example")'); }
    if (fn === "leave") { leave(); return postMessage({id, value: {ok: true}}); }
    if (fn === "zip") {
      const bytes = session.zip(...args), out = bytes.toJs(); bytes.destroy();
      return postMessage({id, value: {ok: out}});
    }
    postMessage({id, value: JSON.parse(call(session, fn, ...args))});
  } catch (err) {
    postMessage({id, value: {error: String(err.message || err).trim().split("\n").pop()}});
  }
};
let py;
const leave = () => { if (own) { session.destroy(); session = own; own = null; py.runPython('shutil.rmtree("/example", ignore_errors=True)'); } };
// Some hosts let a page load scripts from elsewhere but not data. There the runtime's data comes with the page, as text.
async function carried(pyodide, address) {
  const r = await fetch(address);
  if (!r.ok) throw new Error("The app could not be loaded");
  const files = await r.json(), plain = self.fetch;
  self.fetch = (what, ...rest) => {
    const url = String(what.url ?? what), text = url.startsWith(pyodide) ? files[url.slice(pyodide.length)] : undefined;
    if (text === undefined) return plain(what, ...rest);
    const raw = atob(text), bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return Promise.resolve(new Response(bytes, {headers: {"Content-Type": url.endsWith(".wasm") ? "application/wasm" : "application/octet-stream"}}));
  };
}
async function start(pyodide, packages, runtime, year) {
  const say = (part) => postMessage({progress: part});
  say(.05);
  if (runtime) await carried(pyodide, runtime);
  const [{loadPyodide}, files] = await Promise.all([import(pyodide + "pyodide.mjs"), fetch(packages).then(r => { if (!r.ok) throw new Error("The app could not be loaded"); return r.json(); })]);
  say(.2);
  py = await loadPyodide({indexURL: pyodide});
  say(.7);
  for (const [path, text] of Object.entries(files)) {
    py.FS.mkdirTree("/lib/" + path.split("/").slice(0, -1).join("/"));
    py.FS.writeFile("/lib/" + path, text);
  }
  const about = py.runPython(`import sys; sys.path.insert(0, "/lib")
from bgtax import web
session = web.Session("/work")
import json; json.dumps(web.about(${Number(year)}))`);
  session = py.globals.get("session"); call = py.runPython("web.call");
  say(1);
  return {ok: JSON.parse(about)};
}
