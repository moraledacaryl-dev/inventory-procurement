"use client";

import { ReactNode, createContext, useContext, useEffect, useMemo, useState } from "react";
import { api, SESSION_REDIRECT_EVENT } from "../lib/api";
import { rememberOfflineActor } from "../lib/offlineCounts";

export type SessionUser = {
  id: string;
  email: string;
  full_name: string;
  role: string;
  password_change_required?: boolean;
  offline_valid_until: number;
  permissions: string[];
  accessible_modules: string[];
};

type SessionContextValue = {
  user: SessionUser | null;
  loading: boolean;
  can: (permission: string) => boolean;
  canAccessModule: (module: string) => boolean;
};

const SessionContext = createContext<SessionContextValue | null>(null);
let cachedUser: SessionUser | null = null;
let sessionResolved = false;
let sessionRequest: Promise<SessionUser> | null = null;

function loadSession() {
  if (!sessionRequest) {
    sessionRequest = api<SessionUser>("/auth/me")
      .then(value => {
        if (value.password_change_required) {
          void rememberOfflineActor(null).catch(() => undefined);
          if (window.location.pathname !== "/change-password") {
            window.dispatchEvent(new Event(SESSION_REDIRECT_EVENT));
            window.location.replace("/change-password");
          }
          throw new Error("Password change required");
        }
        void rememberOfflineActor({ id: value.id, label: value.full_name, validUntil: value.offline_valid_until }).catch(() => undefined);
        cachedUser = value;
        sessionResolved = true;
        return value;
      })
      .catch(error => {
        cachedUser = null;
        sessionResolved = true;
        throw error;
      })
      .finally(() => { sessionRequest = null; });
  }
  return sessionRequest;
}

function permissionMatches(granted: string, requested: string) {
  if (granted === "*" || granted === requested) return true;
  const [domain, action] = requested.split(".", 2);
  return granted === `${domain}.*` || granted === "*.read" && action === "read";
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<SessionUser | null>(() => cachedUser);
  const [loading, setLoading] = useState(() => !sessionResolved);

  useEffect(() => {
    if (sessionResolved) return;
    let active = true;
    void loadSession()
      .then(value => { if (active) setUser(value); })
      .catch(() => undefined)
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const value = useMemo<SessionContextValue>(() => ({
    user,
    loading,
    can: permission => Boolean(user?.permissions.some(granted => permissionMatches(granted, permission))),
    canAccessModule: module => Boolean(user?.accessible_modules.includes(module)),
  }), [loading, user]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used within SessionProvider");
  return value;
}

export function Can({ permission, children, fallback = null }: { permission: string; children: ReactNode; fallback?: ReactNode }) {
  const { can, loading } = useSession();
  if (loading) return null;
  return can(permission) ? <>{children}</> : <>{fallback}</>;
}
