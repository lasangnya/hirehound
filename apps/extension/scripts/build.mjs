// Build the extension into dist/: compile src/*.ts with tsc, copy public/ as is.
// Load dist/ in chrome://extensions ("Load unpacked").
import { execFileSync } from "node:child_process";
import { cpSync, rmSync } from "node:fs";

rmSync("dist", { recursive: true, force: true });
execFileSync("pnpm", ["exec", "tsc"], { stdio: "inherit" });
cpSync("public", "dist", { recursive: true });
console.log("built dist/");
