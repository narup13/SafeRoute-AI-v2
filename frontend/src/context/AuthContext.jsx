import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { fetchMyProfile } from "../api/client.js";
import { isSupabaseConfigured, supabase } from "../lib/supabase.js";

const AuthContext = createContext(null);

/**
 * Supabase Auth session & server-authoritative profile provider.
 * Role is ALWAYS loaded from the backend API (/api/v1/me) — never trusted from client state.
 */
export function AuthProvider({ children }) {
  const [session, setSession] = useState(null);
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(isSupabaseConfigured);
  const [passwordRecovery, setPasswordRecovery] = useState(false);

  const loadProfile = useCallback(async (accessToken) => {
    if (!accessToken) {
      setProfile(null);
      return;
    }
    try {
      const me = await fetchMyProfile(accessToken);
      setProfile(me);
    } catch {
      setProfile(null);
    }
  }, []);

  useEffect(() => {
    if (!supabase) {
      setLoading(false);
      return;
    }

    let active = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!active) return;
      const sess = data?.session || null;
      setSession(sess);
      if (sess?.access_token) {
        loadProfile(sess.access_token).finally(() => active && setLoading(false));
      } else {
        setLoading(false);
      }
    });

    const { data: sub } = supabase.auth.onAuthStateChange((event, newSession) => {
      setSession(newSession || null);
      if (event === "PASSWORD_RECOVERY") {
        setPasswordRecovery(true);
      }
      if (newSession?.access_token) {
        loadProfile(newSession.access_token);
      } else {
        setProfile(null);
      }
    });

    return () => {
      active = false;
      sub?.subscription?.unsubscribe();
    };
  }, [loadProfile]);

  const signUp = async ({ email, password, displayName, captchaToken }) => {
    if (!supabase) throw new Error("Supabase Auth is not configured yet.");
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: {
        data: { display_name: displayName || email.split("@")[0] },
        emailRedirectTo: window.location.origin,
        ...(captchaToken ? { captchaToken } : {}),
      },
    });
    if (error) throw error;
    return data;
  };

  const signIn = async ({ email, password, captchaToken }) => {
    if (!supabase) throw new Error("Supabase Auth is not configured yet.");
    const { data, error } = await supabase.auth.signInWithPassword({
      email,
      password,
      options: captchaToken ? { captchaToken } : undefined,
    });
    if (error) throw error;
    return data;
  };

  const signOut = async () => {
    if (!supabase) return;
    await supabase.auth.signOut();
    setSession(null);
    setProfile(null);
  };

  const sendPasswordReset = async (email, captchaToken) => {
    if (!supabase) throw new Error("Supabase Auth is not configured yet.");
    const { error } = await supabase.auth.resetPasswordForEmail(email, {
      redirectTo: window.location.origin,
      ...(captchaToken ? { captchaToken } : {}),
    });
    if (error) throw error;
  };

  const updatePassword = async (newPassword) => {
    if (!supabase) throw new Error("Supabase Auth is not configured yet.");
    const { error } = await supabase.auth.updateUser({ password: newPassword });
    if (error) throw error;
    setPasswordRecovery(false);
  };

  const accessToken = session?.access_token || null;
  const user = session?.user || null;
  const role = profile?.role || (user ? "user" : "guest");

  return (
    <AuthContext.Provider
      value={{
        configured: isSupabaseConfigured,
        loading,
        session,
        user,
        profile,
        role,
        accessToken,
        passwordRecovery,
        isModeratorOrAdmin: role === "moderator" || role === "admin",
        signUp,
        signIn,
        signOut,
        sendPasswordReset,
        updatePassword,
        refreshProfile: () => loadProfile(accessToken),
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
