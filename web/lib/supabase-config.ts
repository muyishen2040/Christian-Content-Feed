type Environment = Record<string, string | undefined>;
const loopbackHosts = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function databaseOrigin(env: Environment): string | null {
  const configured = env.NEXT_PUBLIC_SUPABASE_URL;
  if (!configured) return null;

  try {
    const url = new URL(configured);
    if (
      url.username ||
      url.password ||
      url.pathname !== "/" ||
      url.search ||
      url.hash
    )
      return null;

    if (env.VERCEL_ENV === "production") {
      const ref = env.SUPABASE_PRODUCTION_PROJECT_REF ?? "";
      return /^[a-z]{20}$/.test(ref) &&
        url.origin === `https://${ref}.supabase.co`
        ? url.origin
        : null;
    }

    if (env.VERCEL_ENV && env.VERCEL_ENV !== "development") return null;
    return loopbackHosts.has(url.hostname) &&
      ["http:", "https:"].includes(url.protocol)
      ? url.origin
      : null;
  } catch {
    return null;
  }
}

export function databaseServerKey(env: Environment): string | null {
  const key = env.SUPABASE_SECRET_KEY || env.SUPABASE_SERVICE_ROLE_KEY;
  return key && !key.startsWith("sb_publishable_") ? key : null;
}
