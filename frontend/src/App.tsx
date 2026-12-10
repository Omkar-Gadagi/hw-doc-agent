import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import { useAuth } from "./auth";
import Layout from "./components/Layout";
import ChangeLogPage from "./pages/ChangeLogPage";
import ComparePage from "./pages/ComparePage";
import DocumentPage from "./pages/DocumentPage";
import LoginPage from "./pages/LoginPage";
import PrecedencePage from "./pages/PrecedencePage";
import ProfilePage from "./pages/ProfilePage";
import ProjectPage from "./pages/ProjectPage";
import ProjectsPage from "./pages/ProjectsPage";
import QuestionsPage from "./pages/QuestionsPage";

function RequireAuth({ children }: { children: ReactNode }) {
  const { token } = useAuth();
  const location = useLocation();
  if (!token) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<ProjectsPage />} />
        <Route path="projects/:projectId" element={<ProjectPage />} />
        <Route path="projects/:projectId/profile" element={<ProfilePage />} />
        <Route path="projects/:projectId/compare" element={<ComparePage />} />
        <Route path="projects/:projectId/changelog" element={<ChangeLogPage />} />
        <Route path="projects/:projectId/precedence" element={<PrecedencePage />} />
        <Route path="projects/:projectId/questions" element={<QuestionsPage />} />
        <Route path="projects/:projectId/documents/:documentId" element={<DocumentPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
