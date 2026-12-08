import { defineConfig } from "vitest/config";

// happy-dom: a fake browser DOM, so page extraction can be tested without Chrome
export default defineConfig({ test: { environment: "happy-dom" } });
