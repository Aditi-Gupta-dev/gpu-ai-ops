import React, { createContext, useContext, useEffect, useState } from 'react';
import { ViewMode } from '../types/api';

interface AppSettingsValue {
  viewMode: ViewMode;
  setViewMode: (mode: ViewMode) => void;
  toggleViewMode: () => void;
  theme: 'light' | 'dark';
  toggleTheme: () => void;
  tourOpen: boolean;
  openTour: () => void;
  closeTour: (markSeen?: boolean) => void;
  maybeOpenFirstVisitTour: () => void;
}

const AppSettingsContext = createContext<AppSettingsValue | null>(null);
const TOUR_SEEN_KEY = 'cw_ai_ops_tour_seen_v1';
const THEME_KEY = 'cw_ai_ops_theme';
const VIEW_MODE_KEY = 'cw_ai_ops_view_mode';

export const AppSettingsProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [viewMode, setViewModeState] = useState<ViewMode>(() => {
    const saved = localStorage.getItem(VIEW_MODE_KEY);
    return saved === 'architect' ? 'architect' : 'simple';
  });

  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    const saved = localStorage.getItem(THEME_KEY);
    return saved === 'dark' ? 'dark' : 'light';
  });

  const [tourOpen, setTourOpen] = useState<boolean>(false);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
    localStorage.setItem(THEME_KEY, theme);
  }, [theme]);

  const setViewMode = (mode: ViewMode) => {
    setViewModeState(mode);
    localStorage.setItem(VIEW_MODE_KEY, mode);
  };

  const toggleViewMode = () => {
    setViewMode(viewMode === 'simple' ? 'architect' : 'simple');
  };

  const toggleTheme = () => {
    setTheme((prev) => (prev === 'light' ? 'dark' : 'light'));
  };

  const openTour = () => setTourOpen(true);

  const closeTour = (markSeen = true) => {
    if (markSeen) {
      localStorage.setItem(TOUR_SEEN_KEY, 'true');
    }
    setTourOpen(false);
  };

  const maybeOpenFirstVisitTour = () => {
    if (!localStorage.getItem(TOUR_SEEN_KEY)) {
      setTourOpen(true);
    }
  };

  return (
    <AppSettingsContext.Provider
      value={{
        viewMode,
        setViewMode,
        toggleViewMode,
        theme,
        toggleTheme,
        tourOpen,
        openTour,
        closeTour,
        maybeOpenFirstVisitTour,
      }}
    >
      {children}
    </AppSettingsContext.Provider>
  );
};

export function useAppSettings(): AppSettingsValue {
  const ctx = useContext(AppSettingsContext);
  if (!ctx) throw new Error('useAppSettings must be used inside AppSettingsProvider');
  return ctx;
}
