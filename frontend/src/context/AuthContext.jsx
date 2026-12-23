import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { fetchMyProfile } from "../api/client.js";
import { isSupabaseConfigured, supabase } from "../lib/supabase.js";

const AuthContext = createContext(null);

function isSessionExpiringSoon(sess, thresholdSec = 60) {
  if (!sess?.access_token) return true;
  if (!sess?.expires_at) return false;
  return sess.expires_at * 1000 - Date.now() <= thresholdSec * 1000;
}

/**
 * Supabase Auth session & server-authoritative profile provider.
 *
 * Guarantees:
 *   - Waits for session initialization before marking auth ready (`loading === false`).
 *   - Deduplicates INITIAL_SESSION vs getSession() so GET /api/v1/me is never double-fired.
 *   - Refreshes expiring/rejected tokens AT MOST ONCE, then signs out locally with a clear
 *     session-expired notice instead of repeatedly spamming 401 requests.
 *   - Role is ALWAYS loaded from the backend API (/api/v1/me) — never trusted from client state.
 */
export function AuthProvider({ children }) {
  const [session, setSession] = useState(null);
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(isSupabaseConfigured);
  const [authNotice, setAuthNotice] = useState(null);
  const [passwordRecovery, setPasswordRecovery] = useState(false);

  const lastLoadedTokenRef = useRef(null);
  const failedTokenRef = useRef(null);
  const inFlightRef = useRef(false);

  const clearExpiredSession = useCallback(async (message) => {
    setSession(null);
    setProfile(null);
    lastLoadedTokenRef.current = null;
    if (message) setAuthNotice(message);
    if (supabase) {
      try {
        await supabase.auth.signOut({ scope: "local" });
      } catch {
        // Ignore storage errors during local cleanup
      }
    }
  }, []);

  const getValidAccessToken = useCallback(async () => {
    if (!supabase) return null;
    try {
      const { data } = await supabase.auth.getSession();
      let sess = data?.session || null;
      if (!sess) return null;
      if (isSessionExpiringSoon(sess, 60)) {
        const { data: refData, error: refErr } = await supabase.auth.refreshSession();
        if (refErr || !refData?.session?.access_token) {
          await clearExpiredSession("Your session expired. Please sign in again.");
          return null;
        }
        sess = refData.session;
        setSession(sess);
      }
      return sess.access_token || null;
    } catch {
      return null;
    }
  }, [clearExpiredSession]);

  const loadProfile = useCallback(
    async (accessToken, { force = false } = {}) => {
      if (!accessToken) {
        setProfile(null);
        lastLoadedTokenRef.current = null;
        return null;
      }
      // Deduplicate identical token fetches & never spam a token that already returned 401
      if (!force && (accessToken === lastLoadedTokenRef.current || accessToken === failedTokenRef.current)) {
        return null;
      }
      if (inFlightRef.current) return null;
      inFlightRef.current = true;
      try {
        const me = await fetchMyProfile(accessToken);
        setProfile(me);
        setAuthNotice(null);
        lastLoadedTokenRef.current = accessToken;
        failedTokenRef.current = null;
        return me;
      } catch (err) {
        if (err?.status === 401) {
          failedTokenRef.current = accessToken;
          // Attempt ONE silent refresh before clearing the session cleanly
          if (supabase) {
            try {
              const { data: refData, error: refErr } = await supabase.auth.refreshSession();
              const freshToken = refData?.session?.access_token || null;
              if (!refErr && freshToken && freshToken !== accessToken) {
                setSession(refData.session);
                const retryMe = await fetchMyProfile(freshToken);
                setProfile(retryMe);
                setAuthNotice(null);
                lastLoadedTokenRef.current = freshToken;
                failedTokenRef.current = null;
                return retryMe;
              }
            } catch {
              // Fall through to clean local sign-out
            }
          }
          await clearExpiredSession(
            err.code === "INVALID_TOKEN_ALG"
              ? "Your previous session used a retired signing key. Please sign in again."
              : "Your session expired. Please sign in again."
          );
          return null;
        }
        // Network/5xx outage: keep session state so user isn't forcibly logged out
        setProfile(null);
        return null;
      } finally {
        inFlightRef.current = false;
      }
    },
    [clearExpiredSession]
  );

  useEffect(() => {
    if (!supabase) {
      setLoading(false);
      return;
    }

    let active = true;
    let initDone = false;

    const finalizeInit = () => {
      if (active && !initDone) {
        initDone = true;
        setLoading(false);
      }
    };

    const { data: sub } = supabase.auth.onAuthStateChange((event, newSession) => {
      if (!active) return;
      if (event === "PASSWORD_RECOVERY") {
        setPasswordRecovery(true);
      }
      if (event === "SIGNED_OUT") {
        setSession(null);
        setProfile(null);
        lastLoadedTokenRef.current = null;
        failedTokenRef.current = null;
        finalizeInit();
        return;
      }
      if (newSession?.access_token) {
        setSession(newSession);
        if (event === "INITIAL_SESSION" || event === "SIGNED_IN" || event === "TOKEN_REFRESHED") {
          loadProfile(newSession.access_token).finally(finalizeInit);
        } else {
          finalizeInit();
        }
      } else {
        setSession(null);
        setProfile(null);
        finalizeInit();
      }
    });

    // Safety fallback in case INITIAL_SESSION fires slowly
    supabase.auth.getSession().then(({ data }) => {
      if (!active || initDone) return;
      const sess = data?.session || null;
      if (sess?.access_token) {
        setSession(sess);
        loadProfile(sess.access_token).finally(finalizeInit);
      } else {
        finalizeInit();
      }
    });

    return () => {
      active = false;
      sub?.subscription?.unsubscribe();
    };
  }, [loadProfile]);

  const signUp = async ({ email, password, displayName, captchaToken }) => {
    if (!supabase) throw new Error("Supabase Auth is not configured yet.");
    setAuthNotice(null);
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
    setAuthNotice(null);
    failedTokenRef.current = null;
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
    setAuthNotice(null);
    lastLoadedTokenRef.current = null;
    failedTokenRef.current = null;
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
        authNotice,
        clearAuthNotice: () => setAuthNotice(null),
        passwordRecovery,
        isModeratorOrAdmin: Boolean(!loading && profile && (profile.role === "moderator" || profile.role === "admin")),
        getValidAccessToken,
        signUp,
        signIn,
        signOut,
        sendPasswordReset,
        updatePassword,
        refreshProfile: () => loadProfile(accessToken, { force: true }),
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
