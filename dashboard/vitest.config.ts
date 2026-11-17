import { defineConfig } from "vitest/config";
import { cloudflareTest, readD1Migrations } from "@cloudflare/vitest-plugin";

export default defineConfig(async () => {
  const migrations = await readD1Migrations("./migrations");
  return {
    plugins: [
      cloudflareTest({
        wrangler: { configPath: "./wrangler.toml" },
        miniflare: {
          bindings: {
            TEST_MIGRATIONS: migrations,
            ENGINE_TOKEN: "engine-secret-token",
            ACCESS_TEAM_DOMAIN: "team.example.cloudflareaccess.com",
            ACCESS_AUD: "test-aud",
            OWNER_EMAIL: "owner@example.com",
            GITHUB_TOKEN: "gh-test-token",
            GITHUB_REPO: "owner/repo",
            S3_ENDPOINT: "https://s3.example.com",
            S3_BUCKET: "bucket",
            S3_REGION: "auto",
            S3_ACCESS_KEY_ID: "AKIATEST",
            S3_SECRET_ACCESS_KEY: "secretsecret",
          },
        },
      }),
    ],
    test: { setupFiles: ["./test/apply-migrations.ts"] },
  };
});
