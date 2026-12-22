import { createClient } from "@supabase/supabase-js";

/**
 * Browser Supabase client.
 * SECURITY:
 *   - Prefer the modern public publishable key (VITE_SUPABASE_PUBLISHABLE_KEY: sb_publishable_...).
 *   - Falls back to legacy VITE_SUPABASE_ANON_KEY only during transition.
 *   - NEVER expose sb_secret_... or SUPABASE_SERVICE_ROLE_KEY in frontend code.
 */
const SUPABASE_URL = (import.meta.env.VITE_SUPABASE_URL || "").trim();
const PUBLISHABLE_KEY = (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY || "").trim();
const LEGACY_ANON_KEY = (import.meta.env.VITE_SUPABASE_ANON_KEY || "").trim();
const RAW_PUBLIC_KEY = PUBLISHABLE_KEY || LEGACY_ANON_KEY;

const IS_FORBIDDEN_SECRET_KEY = RAW_PUBLIC_KEY.startsWith("sb_secret_");
if (IS_FORBIDDEN_SECRET_KEY) {
  console.error(
    "SECURITY ERROR: Refusing to initialize browser Supabase client with a secret key (sb_secret_...). " +
      "Use VITE_SUPABASE_PUBLISHABLE_KEY (sb_publishable_...) instead."
  );
}

export const supabaseKeyType = IS_FORBIDDEN_SECRET_KEY
  ? "forbidden_secret"
  : PUBLISHABLE_KEY
  ? "publishable"
  : LEGACY_ANON_KEY
  ? "legacy_anon"
  : "none";

export const isSupabaseConfigured = Boolean(
  SUPABASE_URL && RAW_PUBLIC_KEY && !IS_FORBIDDEN_SECRET_KEY
);

export const supabase = isSupabaseConfigured
  ? createClient(SUPABASE_URL, RAW_PUBLIC_KEY, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true,
      },
    })
  : null;
