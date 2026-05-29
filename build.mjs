// Bundles the React SPA (web/src/main.jsx) into static/app.js via esbuild.
//   node build.mjs           one-shot production build (minified)
//   node build.mjs --watch   rebuild on change (unminified, fast)
//
// React + react-dom are bundled. KaTeX, Chart.js and the web fonts are loaded
// from CDN in static/index.html and referenced as globals (window.katex /
// window.Chart), exactly as the design prototype does.
import * as esbuild from "esbuild";

const watch = process.argv.includes("--watch");

/** @type {import('esbuild').BuildOptions} */
const options = {
  entryPoints: ["web/src/main.jsx"],
  bundle: true,
  outfile: "static/app.js",
  platform: "browser",
  format: "iife",
  target: ["es2020"],
  jsx: "automatic",
  loader: { ".js": "jsx", ".jsx": "jsx" },
  minify: !watch,
  sourcemap: true,
  logLevel: "info",
  define: {
    "process.env.NODE_ENV": JSON.stringify(watch ? "development" : "production"),
  },
};

if (watch) {
  const ctx = await esbuild.context(options);
  await ctx.watch();
  console.log("esbuild: watching web/src for changes…");
} else {
  await esbuild.build(options);
  console.log("esbuild: built static/app.js");
}
