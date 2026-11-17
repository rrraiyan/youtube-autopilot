import { applyD1Migrations } from "cloudflare:test";
import { env } from "cloudflare:workers";
import { beforeEach } from "vitest";

await applyD1Migrations(env.DB, env.TEST_MIGRATIONS);

// The plugin does not roll back D1 between tests, so start each test with empty tables.
beforeEach(async () => {
  await env.DB.batch(
    ["topics", "videos", "comments", "decisions", "settings", "runs"].map((t) => env.DB.prepare(`DELETE FROM ${t}`)),
  );
});
