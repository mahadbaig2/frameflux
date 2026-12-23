"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { api, type ApiPrincipal } from "@/lib/api";

interface AuthContextValue {
  principal: ApiPrincipal | null;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  principal: null,
  logout: async () => {},
});

export function useAuth() {
  return useContext(AuthContext);
}

export function AuthGate({ children }: { children: React.ReactNode }) {
  const [principal, setPrincipal] = useState<ApiPrincipal | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [loginUser, setLoginUser] = useState("");
  const [loginPass, setLoginPass] = useState("");
  const [loginError, setLoginError] = useState("");
  const [loggingIn, setLoggingIn] = useState(false);

  useEffect(() => {
    let active = true;
    async function checkAuth() {
      try {
        const me = await api.getMe();
        if (active) setPrincipal(me);
      } catch {
        if (active) setPrincipal(null);
      } finally {
        if (active) setAuthChecked(true);
      }
    }
    void checkAuth();
    const onUnauthorized = () => {
      if (active) {
        setPrincipal(null);
        setAuthChecked(true);
      }
    };
    window.addEventListener("frameflux:unauthorized", onUnauthorized);
    return () => {
      active = false;
      window.removeEventListener("frameflux:unauthorized", onUnauthorized);
    };
  }, []);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoginError("");
    setLoggingIn(true);
    try {
      await api.login(loginUser, loginPass);
      const me = await api.getMe();
      setPrincipal(me);
      setLoginPass("");
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoggingIn(false);
    }
  }

  async function logout() {
    try {
      await api.logout();
    } finally {
      setPrincipal(null);
    }
  }

  if (!authChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#090C10] text-xs text-[#94A3B8]">
        Checking session…
      </div>
    );
  }

  if (!principal) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#090C10] p-4">
        <form
          onSubmit={(e) => void handleLogin(e)}
          className="w-full max-w-sm space-y-3 rounded-lg border border-[#252D38] bg-[#10151B] p-5"
        >
          <h2 className="text-sm font-semibold text-[#F0F4F8]">Sign in to FrameFlux</h2>
          <p className="text-xs text-[#94A3B8]">
            Authentication is required to access camera feeds, events, and evidence.
          </p>
          {loginError && (
            <div className="rounded border border-[#F87171]/40 bg-[#F87171]/10 px-3 py-2 text-xs text-[#FCA5A5]">
              {loginError}
            </div>
          )}
          <div className="space-y-1">
            <label htmlFor="ff-login-user" className="block text-xs text-[#94A3B8]">
              Username
            </label>
            <input
              id="ff-login-user"
              type="text"
              required
              value={loginUser}
              onChange={(e) => setLoginUser(e.target.value)}
              className="w-full rounded border border-[#252D38] bg-[#090C10] px-3 py-1.5 text-xs text-[#F0F4F8]"
            />
          </div>
          <div className="space-y-1">
            <label htmlFor="ff-login-pass" className="block text-xs text-[#94A3B8]">
              Password
            </label>
            <input
              id="ff-login-pass"
              type="password"
              required
              value={loginPass}
              onChange={(e) => setLoginPass(e.target.value)}
              className="w-full rounded border border-[#252D38] bg-[#090C10] px-3 py-1.5 text-xs text-[#F0F4F8]"
            />
          </div>
          <button
            type="submit"
            disabled={loggingIn}
            className="w-full rounded bg-[#2DD4BF] px-3 py-2 text-xs font-semibold text-[#090C10] hover:opacity-90 disabled:opacity-50"
          >
            {loggingIn ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </div>
    );
  }

  return (
    <AuthContext.Provider value={{ principal, logout }}>
      {children}
    </AuthContext.Provider>
  );
}
