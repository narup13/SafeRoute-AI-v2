import { createClient } from "@supabase/supabase-js";

/**
 * Browser Supabase client.
 * SECURITY: Uses ONLY the public anon key (VITE_SUPABASE_ANON_KEY).
 * NEVER expose SUPABASE_SERVICE_ROLE_KEY in frontend code.
 */
const SUPABASE_URL = (import.meta.env.VITE_SUPABASE_URL || "").trim();
const SUPABASE_ANON_KEY = (import.meta.env.VITE_SUPABASE_ANON_KEY || "").trim();

export const isSupabaseConfigured = Boolean(SUPABASE_URL && SUPABASE_ANON_KEY);

export const supabase = isSupabaseConfigured
  ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true,
      },
    })
  : null;
