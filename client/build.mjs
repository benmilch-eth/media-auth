// esbuild bundler for the capture client SPA.
// Single-file output. No vite, no React, no framework.
//
// Usage:
//   node build.mjs              — one-shot build
//   node build.mjs --watch      — rebuild on save

import * as esbuild from "esbuild";

const watch = process.argv.includes("--watch");

const config = {
  entryPoints: ["src/main.ts"],
  bundle: true,
  outfile: "dist/main.js",
  format: "esm",
  target: "es2022",
  platform: "browser",
  sourcemap: true,
  minify: !watch,
  logLevel: "info",
};

if (watch) {
  const ctx = await esbuild.context(config);
  await ctx.watch();
  console.log("Watching for changes... (Ctrl+C to exit)");
} else {
  await esbuild.build(config);
  console.log("Build complete: dist/main.js");
}
