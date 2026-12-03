// Runs Beacon's Python in Pyodide, off the page's main thread. Everything is served by this site.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const ready = (async () => {
  const pyodide = await loadPyodide({ indexURL: new URL("./pyodide/", import.meta.url).href, packages: ["pydantic"] });
  const bundle = await fetch(new URL("./beacon.zip", import.meta.url));
  if (!bundle.ok) throw new Error(`beacon.zip answered ${bundle.status}`);
  pyodide.unpackArchive(await bundle.arrayBuffer(), "zip", { extractDir: "/home/pyodide/src" });
  pyodide.runPython("import sys\nsys.path.insert(0, '/home/pyodide/src')\nfrom beacon.playground import inspect");
  return { inspect: pyodide.globals.get("inspect"), version: pyodide.runPython("import beacon; beacon.__version__") };
})();

ready.then(
  ({ version }) => self.postMessage({ ready: true, version }),
  (error) => self.postMessage({ ready: false, failure: String(error?.message ?? error) }),
);

self.onmessage = async ({ data }) => {
  try {
    const { inspect } = await ready;
    self.postMessage({ id: data.id, report: JSON.parse(inspect(data.text)) });
  } catch (error) {
    self.postMessage({ id: data.id, failure: String(error?.message ?? error) });
  }
};
