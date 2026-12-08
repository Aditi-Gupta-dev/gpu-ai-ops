import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { ProtectedRoute } from './components/ProtectedRoute';
import { AppSettingsProvider } from './context/AppSettingsContext';
import { AuthProvider } from './context/AuthContext';
import { LiveOpsProvider } from './context/LiveOpsContext';
import { AlertTriagePage } from './pages/AlertTriagePage';
import { DashboardPage } from './pages/DashboardPage';
import { GlossaryPage } from './pages/GlossaryPage';
import { NodeFailurePage } from './pages/NodeFailurePage';
import { PowerThermalPage } from './pages/PowerThermalPage';
import { ReportsPage } from './pages/ReportsPage';
import { SignInPage } from './pages/SignInPage';
import { SignUpPage } from './pages/SignUpPage';
import { TestOrchestrationPage } from './pages/TestOrchestrationPage';

export const App: React.FC = () => {
  return (
    <AppSettingsProvider>
      <AuthProvider>
        <LiveOpsProvider>
          <BrowserRouter>
            <Routes>
              {/* Public Routes */}
              <Route path="/signin" element={<SignInPage />} />
              <Route path="/signup" element={<SignUpPage />} />

              {/* Protected Routes */}
              <Route element={<ProtectedRoute />}>
                <Route element={<Layout />}>
                  <Route path="/dashboard" element={<DashboardPage />} />
                  <Route path="/agents/node-failure" element={<NodeFailurePage />} />
                  <Route path="/agents/power-thermal" element={<PowerThermalPage />} />
                  <Route path="/agents/test-orchestration" element={<TestOrchestrationPage />} />
                  <Route path="/agents/alert-triage" element={<AlertTriagePage />} />
                  <Route path="/reports" element={<ReportsPage />} />
                  <Route path="/glossary" element={<GlossaryPage />} />
                </Route>
              </Route>

              <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
          </BrowserRouter>
        </LiveOpsProvider>
      </AuthProvider>
    </AppSettingsProvider>
  );
};

export default App;
