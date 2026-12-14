import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { transform } from "esbuild";
// "?min": a file as a MINIFIED text (the Qubit filler, src/qubit-qf.js, is pasted into Claude in Chrome by "Copy for Claude" — fewer tokens)
const minText = { name: "min-text", enforce: "pre",
  async load(id) {
    if (!id.endsWith("?min")) return null;
    const file = id.slice(0, -4); this.addWatchFile(file);
    const { code } = await transform(readFileSync(file, "utf8"), { minify: true, target: "es2020", legalComments: "none" });
    return `export default ${JSON.stringify(code.trim())};`;
  } };
export default defineConfig({ plugins: [minText, react()], build: { outDir: "dist", sourcemap: false } });
