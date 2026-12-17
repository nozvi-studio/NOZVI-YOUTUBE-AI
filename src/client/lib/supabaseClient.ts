import { createClient, type SupabaseClient } from "@supabase/supabase-js";

function getSupabaseEnv(): { url: string; key: string } {
  let url = "";
  let publishableKey = "";
  let anonKey = "";

  try {
    // Vite statically replaces literal import.meta.env.VITE_* accesses at build/dev time
    url = import.meta.env.VITE_SUPABASE_URL || "";
    publishableKey = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY || "";
    anonKey = import.meta.env.VITE_SUPABASE_ANON_KEY || "";
  } catch {
    // Node test runtime without Vite import.meta.env transform
  }

  try {
    const g = globalThis as unknown as {
      process?: { env?: Record<string, string | undefined> };
    };
    if (g.process?.env) {
      url = url || g.process.env.VITE_SUPABASE_URL || "";
      publishableKey =
        publishableKey || g.process.env.VITE_SUPABASE_PUBLISHABLE_KEY || "";
      anonKey = anonKey || g.process.env.VITE_SUPABASE_ANON_KEY || "";
    }
  } catch {
    // ignore
  }

  return {
    url: url.trim(),
    key: (publishableKey || anonKey).trim(),
  };
}

const { url: supabaseUrl, key: supabaseKey } = getSupabaseEnv();

let client: SupabaseClient | null = null;

if (supabaseUrl && supabaseKey) {
  const customStorage =
    typeof window !== "undefined" && window.localStorage
      ? window.localStorage
      : undefined;

  client = createClient(supabaseUrl, supabaseKey, {
    auth: {
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: true,
      storage: customStorage,
    },
  });
}

export const supabase = client;
