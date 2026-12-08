import React, { createContext, useContext, useEffect, useState } from 'react';
import { AuthTokensResponse, RoleType, UserProfile } from '../types/api';
import { apiFetch, getStoredTokens, setStoredTokens } from '../utils/apiClient';

interface AuthContextValue {
  user: UserProfile | null;
  accessToken: string | null;
  loading: boolean;
  signin: (email: string, password: string) => Promise<void>;
  signup: (email: string, fullName: string, password: string, role?: RoleType) => Promise<void>;
  tryDemoAccount: () => Promise<void>;
  tryDemoFinanceAccount: () => Promise<void>;
  tryDemoComputeSreAccount: () => Promise<void>;
  tryDemoFacilitiesOpsAccount: () => Promise<void>;
  signout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserProfile | null>(() => getStoredTokens()?.user ?? null);
  const [accessToken, setAccessToken] = useState<string | null>(
    () => getStoredTokens()?.access_token ?? null
  );
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    const tokens = getStoredTokens();
    if (!tokens?.access_token) {
      setLoading(false);
      return;
    }
    apiFetch<UserProfile>('/api/auth/me')
      .then((me) => {
        setUser(me);
        setAccessToken(getStoredTokens()?.access_token ?? null);
      })
      .catch(() => {
        setStoredTokens(null);
        setUser(null);
        setAccessToken(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const applyTokens = (data: AuthTokensResponse) => {
    setStoredTokens(data);
    setUser(data.user);
    setAccessToken(data.access_token);
  };

  const signin = async (email: string, password: string) => {
    const data = await apiFetch<AuthTokensResponse>(
      '/api/auth/signin',
      {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      },
      false
    );
    applyTokens(data);
  };

  const signup = async (
    email: string,
    fullName: string,
    password: string,
    role: RoleType = 'operator'
  ) => {
    const data = await apiFetch<AuthTokensResponse>(
      '/api/auth/signup',
      {
        method: 'POST',
        body: JSON.stringify({ email, full_name: fullName, password, role }),
      },
      false
    );
    applyTokens(data);
  };

  const tryDemoAccount = async () => {
    const data = await apiFetch<AuthTokensResponse>(
      '/api/auth/demo',
      { method: 'POST' },
      false
    );
    applyTokens(data);
  };

  const tryDemoFinanceAccount = async () => {
    const data = await apiFetch<AuthTokensResponse>(
      '/api/auth/demo-finance',
      { method: 'POST' },
      false
    );
    applyTokens(data);
  };

  const tryDemoComputeSreAccount = async () => {
    const data = await apiFetch<AuthTokensResponse>(
      '/api/auth/demo-compute-sre',
      { method: 'POST' },
      false
    );
    applyTokens(data);
  };

  const tryDemoFacilitiesOpsAccount = async () => {
    const data = await apiFetch<AuthTokensResponse>(
      '/api/auth/demo-facilities-ops',
      { method: 'POST' },
      false
    );
    applyTokens(data);
  };

  const signout = () => {
    setStoredTokens(null);
    setUser(null);
    setAccessToken(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        accessToken,
        loading,
        signin,
        signup,
        tryDemoAccount,
        tryDemoFinanceAccount,
        tryDemoComputeSreAccount,
        tryDemoFacilitiesOpsAccount,
        signout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
