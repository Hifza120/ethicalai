import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom"
import { Toaster } from "react-hot-toast"

import Login           from "./pages/Login.jsx"
import Register        from "./pages/Register.jsx"
import Chat            from "./pages/Chat.jsx"
import History         from "./pages/History.jsx"
import Dashboard       from "./pages/Dashboard.jsx"
import QueryLogs       from "./pages/QueryLogs.jsx"
import QuizManager     from "./pages/QuizManager.jsx"
import UserManagement  from "./pages/UserManagement.jsx"
import SystemSettings  from "./pages/SystemSettings.jsx"
import NotFound        from "./pages/NotFound.jsx"

import ProtectedRoute  from "./components/shared/ProtectedRoute.jsx"
import AppLayout       from "./components/layout/AppLayout.jsx"

import { ROLES } from "./utils/constants.js"

export default function App() {
  return (
    <BrowserRouter>
      <Toaster
        position="top-right"
        toastOptions={{
          style: {
            background: "#fff",
            color: "#2C3A35",
            border: "1px solid #C8BCA8",
            borderRadius: "10px",
            fontSize: "13px",
          },
          success: { iconTheme: { primary: "#1A4A42", secondary: "#E1F5EE" } },
          error:   { iconTheme: { primary: "#D85A30", secondary: "#FDF3EF" } },
        }}
      />

      <Routes>
        {/* Public routes */}
        <Route path="/"          element={<Navigate to="/login" replace />} />
        <Route path="/login"     element={<Login />} />
        <Route path="/register"  element={<Register />} />

        {/* Student routes */}
        <Route element={<ProtectedRoute allowedRoles={[ROLES.STUDENT]} />}>
          <Route element={<AppLayout />}>
            <Route path="/chat"     element={<Chat />} />
            <Route path="/history"  element={<History />} />
          </Route>
        </Route>

        {/* Educator routes (admin can open them too) */}
        <Route element={<ProtectedRoute allowedRoles={[ROLES.EDUCATOR, ROLES.ADMIN]} />}>
          <Route element={<AppLayout />}>
            <Route path="/dashboard"  element={<Dashboard />} />
            <Route path="/logs"       element={<QueryLogs />} />
            <Route path="/quizzes"    element={<QuizManager />} />
          </Route>
        </Route>

        {/* Admin routes */}
        <Route element={<ProtectedRoute allowedRoles={[ROLES.ADMIN]} />}>
          <Route element={<AppLayout />}>
            <Route path="/users"     element={<UserManagement />} />
            <Route path="/settings"  element={<SystemSettings />} />
          </Route>
        </Route>

        {/* 404 */}
        <Route path="*" element={<NotFound />} />
      </Routes>
    </BrowserRouter>
  )
}