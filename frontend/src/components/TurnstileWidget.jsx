import React, { useEffect, useRef } from "react";

/**
 * Lightweight Cloudflare Turnstile widget (public VITE_TURNSTILE_SITE_KEY ONLY).
 * Never include secret keys in frontend code.
 * Resets automatically whenever `resetKey` increments so single-use tokens are never replayed.
 */
const OFFICIAL_TEST_SITE_KEYS = new Set([
  "1x00000000000000000000AA",
  "2x00000000000000000000AB",
  "3x00000000000000000000FF",
]);

export const TURNSTILE_SITE_KEY = (import.meta.env.VITE_TURNSTILE_SITE_KEY || "").trim();

export const isTurnstileConfigured = Boolean(TURNSTILE_SITE_KEY);

// Prevent accidental official test keys in production builds.
export const isTurnstileTestKeyInProd =
  import.meta.env.PROD && OFFICIAL_TEST_SITE_KEYS.has(TURNSTILE_SITE_KEY);

let scriptPromise = null;

function loadTurnstileScript() {
  if (typeof window === "undefined") return Promise.reject(new Error("No window"));
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (scriptPromise) return scriptPromise;
  scriptPromise = new Promise((resolve, reject) => {
    const existing = document.querySelector('script[data-sr-turnstile="true"]');
    if (existing) {
      existing.addEventListener("load", () => resolve(window.turnstile));
      existing.addEventListener("error", () => reject(new Error("Turnstile script failed")));
      return;
    }
    const script = document.createElement("script");
    script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    script.async = true;
    script.defer = true;
    script.dataset.srTurnstile = "true";
    script.onload = () => resolve(window.turnstile);
    script.onerror = () => reject(new Error("Failed to load Cloudflare Turnstile script"));
    document.head.appendChild(script);
  });
  return scriptPromise;
}

export default function TurnstileWidget({ onVerify, onExpire, resetKey = 0 }) {
  const containerRef = useRef(null);
  const widgetIdRef = useRef(null);

  useEffect(() => {
    if (!isTurnstileConfigured || isTurnstileTestKeyInProd) return;
    let cancelled = false;

    loadTurnstileScript()
      .then((turnstile) => {
        if (cancelled || !containerRef.current || !turnstile) return;
        if (widgetIdRef.current !== null) {
          try {
            turnstile.remove(widgetIdRef.current);
          } catch {
            // ignore stale id
          }
        }
        widgetIdRef.current = turnstile.render(containerRef.current, {
          sitekey: TURNSTILE_SITE_KEY,
          theme: "light",
          callback: (token) => {
            if (onVerify) onVerify(token);
          },
          "expired-callback": () => {
            if (onExpire) onExpire();
          },
          "error-callback": () => {
            if (onExpire) onExpire();
          },
        });
      })
      .catch(() => {
        if (onExpire) onExpire();
      });

    return () => {
      cancelled = true;
      if (widgetIdRef.current !== null && window.turnstile) {
        try {
          window.turnstile.remove(widgetIdRef.current);
        } catch {
          // ignore
        }
        widgetIdRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (resetKey > 0 && widgetIdRef.current !== null && window.turnstile) {
      try {
        window.turnstile.reset(widgetIdRef.current);
      } catch {
        // ignore
      }
      if (onExpire) onExpire();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetKey]);

  if (!isTurnstileConfigured) return null;
  if (isTurnstileTestKeyInProd) {
    return (
      <div className="inline-error">
        Misconfiguration: Cloudflare Turnstile test key cannot be used in production.
      </div>
    );
  }
  return <div ref={containerRef} style={{ margin: "4px 0" }} />;
}
