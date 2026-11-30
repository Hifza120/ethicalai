import { Navigate, Outlet } from "react-router-dom"
import useAuthStore from "../../store/authStore"

export default function ProtectedRoute({ allowedRoles }) {
  const { isAuthenticated, role } = useAuthStore()

  if (!isAuthenticated) return <Navigate to="/login" replace />
  if (!allowedRoles.includes(role)) return <Navigate to="/login" replace />

  return <Outlet />
}