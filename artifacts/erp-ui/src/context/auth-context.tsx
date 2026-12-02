/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import { createContext, useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { type AppRole, detectRole } from '@/lib/roles';
import { organizationCodeForUser, rememberAppOrganization } from '@/lib/app-branding';

const LAST_ACTIVITY_KEY = 'sl-erp-last-activity';
const SESSION_EXPIRED_KEY = 'sl-erp-session-expired';
const DEFAULT_IDLE_TIMEOUT_MINUTES = 30;

function tenantLoginPath(user?: Record<string, unknown> | null) {
  const rememberedCode = localStorage.getItem('sl-erp-tenant-code')?.trim();
  const activeMembershipId = String(user?.active_membership_id ?? '');
  const memberships = Array.isArray(user?.memberships) ? user.memberships as Array<Record<string, unknown>> : [];
  const activeMembership = memberships.find((membership) => String(membership.id ?? '') === activeMembershipId);
  const membershipCode = String(activeMembership?.tenant_code ?? activeMembership?.organization_code ?? '').trim();
  // The server-selected membership is authoritative. A remembered code may
  // belong to a prior organization and must never redirect a user there.
  const code = membershipCode || rememberedCode;
  return code ? `/login/${encodeURIComponent(code)}` : '/login';
}

function redirectToLogin(reason: 'idle' | 'expired', user?: Record<string, unknown> | null) {
  // A full navigation unmounts protected pages before their cached queries are
  // cleared, avoiding a transient render with an invalid authentication state.
  window.location.replace(`${tenantLoginPath(user)}?reason=${reason}`);
}

export interface AuthContextValue {
  token: string | null;
  user: Record<string, unknown> | null;
  role: AppRole;
  isAuthenticated: boolean;
  isLoading: boolean;
  authErrorStatus: number | null;
  setToken: (token: string, user?: Record<string, unknown> | null) => void;
  clearToken: () => void;
  refreshUser: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextValue>({
  token: null,
  user: null,
  role: 'guest',
  isAuthenticated: false,
  isLoading: false,
  authErrorStatus: null,
  setToken: () => {},
  clearToken: () => {},
  refreshUser: async () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setTokenState] = useState<string | null>(
    () => localStorage.getItem('sl-erp-token')
  );
  const [cachedUser, setCachedUser] = useState<Record<string, unknown> | null>(
    () => {
      try {
        const raw = localStorage.getItem('sl-erp-user');
        return raw ? JSON.parse(raw) as Record<string, unknown> : null;
      } catch {
        return null;
      }
    }
  );

  const { data: user, error, isLoading } = useQuery({
    queryKey: ['platform-auth-me', token ?? 'anonymous'],
    enabled: !!token,
    retry: false,
    staleTime: 5 * 60 * 1000,
    queryFn: async () => {
      const res = await fetch('/api/platform/auth/me/', {
        headers: { Authorization: `Token ${token}` },
      });
      if (!res.ok) {
        const authError = new Error(`${res.status}`) as Error & { status?: number };
        authError.status = res.status;
        throw authError;
      }
      return res.json();
    },
  });

  const rawUser = user as Record<string, unknown> | null | undefined;
  const queriedUser = (rawUser?.data as Record<string, unknown> | undefined) ?? rawUser ?? null;
  const unwrappedUser = token ? (queriedUser ?? (error ? null : cachedUser)) : null;

  const role = useMemo(
    () => detectRole(unwrappedUser as Parameters<typeof detectRole>[0]),
    [unwrappedUser]
  );

  const authErrorStatus = (() => {
    if (!error || typeof error !== 'object' || !('status' in error)) return null;
    return typeof error.status === 'number' ? error.status : null;
  })();

  const refreshUser = async () => {
    await queryClient.invalidateQueries({ queryKey: ['platform-auth-me'] });
    await queryClient.refetchQueries({ queryKey: ['platform-auth-me'], type: 'active' });
    await queryClient.invalidateQueries({ queryKey: ['workspace-nav'] });
    await queryClient.refetchQueries({ queryKey: ['workspace-nav'], type: 'active' });
  };

  const resetSessionCache = () => {
    queryClient.clear();
  };

  const setToken = (t: string, userPayload?: Record<string, unknown> | null) => {
    localStorage.setItem('sl-erp-token', t);
    localStorage.setItem(LAST_ACTIVITY_KEY, String(Date.now()));
    localStorage.removeItem(SESSION_EXPIRED_KEY);
    if (userPayload) {
      rememberAppOrganization(organizationCodeForUser(userPayload));
      localStorage.setItem('sl-erp-user', JSON.stringify(userPayload));
      setCachedUser(userPayload);
    }
    resetSessionCache();
    setTokenState(t);
  };

  const clearToken = () => {
    localStorage.removeItem('sl-erp-token');
    localStorage.removeItem('sl-erp-user');
    localStorage.removeItem(LAST_ACTIVITY_KEY);
    setCachedUser(null);
    resetSessionCache();
    setTokenState(null);
  };

  useEffect(() => {
    const synchronizeSession = (event: StorageEvent) => {
      if (event.key !== 'sl-erp-token' && event.key !== null) return;
      setCachedUser(null);
      queryClient.clear();
      setTokenState(localStorage.getItem('sl-erp-token'));
    };
    window.addEventListener('storage', synchronizeSession);
    return () => window.removeEventListener('storage', synchronizeSession);
  }, [queryClient]);

  useEffect(() => {
    if (!token || isLoading) return;
    if (authErrorStatus === 401 || authErrorStatus === 403) {
      const loginUser = unwrappedUser;
      clearToken();
      redirectToLogin('expired', loginUser);
    }
  }, [authErrorStatus, isLoading, token]);

  useEffect(() => {
    if (!token) return;

    const configuredMinutes = Number((unwrappedUser as any)?.session_timeout_minutes);
    const timeoutMinutes = Number.isFinite(configuredMinutes) && configuredMinutes >= 5
      ? configuredMinutes
      : DEFAULT_IDLE_TIMEOUT_MINUTES;
    const timeoutMs = timeoutMinutes * 60_000;

    const recordActivity = () => localStorage.setItem(LAST_ACTIVITY_KEY, String(Date.now()));
    const endInactiveSession = () => {
      const lastActivity = Number(localStorage.getItem(LAST_ACTIVITY_KEY) || 0);
      if (lastActivity && Date.now() - lastActivity < timeoutMs) return;
      // Revoke the server token when possible, then immediately clear the
      // browser workspace so stale API errors are never shown to the user.
      void fetch('/api/platform/auth/logout/', {
        method: 'POST',
        headers: { Authorization: `Token ${token}` },
        keepalive: true,
      });
      localStorage.setItem(SESSION_EXPIRED_KEY, 'true');
      const loginUser = unwrappedUser;
      clearToken();
      redirectToLogin('idle', loginUser);
    };

    recordActivity();
    const events: Array<keyof WindowEventMap> = ['pointerdown', 'keydown', 'touchstart', 'scroll'];
    events.forEach((eventName) => window.addEventListener(eventName, recordActivity, { passive: true }));
    const interval = window.setInterval(endInactiveSession, 15_000);
    return () => {
      events.forEach((eventName) => window.removeEventListener(eventName, recordActivity));
      window.clearInterval(interval);
    };
  }, [token, unwrappedUser]);

  useEffect(() => {
    if (!queriedUser) return;
    rememberAppOrganization(organizationCodeForUser(queriedUser));
    localStorage.setItem('sl-erp-user', JSON.stringify(queriedUser));
    setCachedUser(queriedUser);
  }, [queriedUser]);

  return (
    <AuthContext.Provider
      value={{
        token,
        user: unwrappedUser,
        role,
        isAuthenticated: !!token && !!queriedUser && !error,
        isLoading,
        authErrorStatus,
        setToken,
        clearToken,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
