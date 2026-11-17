import { AwsClient } from "aws4fetch";
import type { Env } from "./db";

function client(env: Env): { aws: AwsClient; base: string } | null {
  const { S3_ENDPOINT, S3_BUCKET, S3_REGION, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY } = env;
  if (!S3_ENDPOINT || !S3_BUCKET || !S3_REGION || !S3_ACCESS_KEY_ID || !S3_SECRET_ACCESS_KEY) return null;
  const aws = new AwsClient({
    accessKeyId: S3_ACCESS_KEY_ID,
    secretAccessKey: S3_SECRET_ACCESS_KEY,
    region: S3_REGION,
    service: "s3",
  });
  return { aws, base: `${S3_ENDPOINT.replace(/\/+$/, "")}/${S3_BUCKET}` };
}

const objectUrl = (base: string, key: string): string => `${base}/${key.split("/").map(encodeURIComponent).join("/")}`;

/** Presigned GET link, or "" when the store is not configured. */
export async function signedUrl(env: Env, key: string, seconds = 3600): Promise<string> {
  const c = client(env);
  if (!c || !key) return "";
  const url = new URL(objectUrl(c.base, key));
  url.searchParams.set("X-Amz-Expires", String(seconds));
  const signed = await c.aws.sign(url.toString(), { method: "GET", aws: { signQuery: true } });
  return signed.url;
}

/** Deletes objects; returns the keys whose delete failed (shortcut: failures are reported, not retried). */
export async function deleteKeys(env: Env, keys: string[]): Promise<string[]> {
  const c = client(env);
  if (!c) return [];
  const wanted = keys.filter((k) => k);
  const results = await Promise.allSettled(
    wanted.map(async (k) => {
      const res = await c.aws.fetch(objectUrl(c.base, k), { method: "DELETE" });
      if (!res.ok && res.status !== 404) throw new Error(String(res.status));
    }),
  );
  return wanted.filter((_, i) => results[i].status === "rejected");
}
