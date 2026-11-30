import { Outlet, useLocation, NavLink } from "react-router-dom"
import { MessageSquare, History, LayoutDashboard, ScrollText, Users, Settings } from "lucide-react"
import Sidebar from "./Sidebar"
import Navbar from "./Navbar"
import useAuthStore from "../../store/authStore"
import { ROLES } from "../../utils/constants"

const PAGE_TITLES = {
  "/chat":      "Chat",
  "/history":   "Session History",
  "/dashboard": "Dashboard",
  "/logs":      "Query Logs",
  "/users":     "User Management",
  "/settings":  "System Settings",
}

const MOBILE_NAV = {
  [ROLES.STUDENT]: [
    { to: "/chat",      icon: MessageSquare, label: "Chat"      },
    { to: "/history",   icon: History,       label: "History"   },
  ],
  [ROLES.EDUCATOR]: [
    { to: "/dashboard", icon: LayoutDashboard, label: "Dashboard" },
    { to: "/logs",      icon: ScrollText,      label: "Logs"      },
  ],
  [ROLES.ADMIN]: [
    { to: "/users",    icon: Users,    label: "Users"    },
    { to: "/settings", icon: Settings, label: "Settings" },
  ],
}

export default function AppLayout() {
  const { pathname } = useLocation()
  const { role } = useAuthStore()
  const mobileLinks = MOBILE_NAV[role] || []

  return (
    <div className="flex min-h-screen bg-parchment">

      {/* Sidebar — desktop only */}
      <div className="hidden lg:block">
        <Sidebar />
      </div>

      <div className="flex-1 flex flex-col min-w-0">
        <Navbar title={PAGE_TITLES[pathname] || "Ethical AI"} />

        <main className="flex-1 p-4 lg:p-6 overflow-y-auto pb-20 lg:pb-6">
          <Outlet />
        </main>

        {/* Bottom tab bar — mobile only */}
        <nav className="lg:hidden fixed bottom-0 left-0 right-0 h-16 bg-white border-t border-stone/40 flex z-20">
          {mobileLinks.map(({ to, icon: Icon, label }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `flex-1 flex flex-col items-center justify-center gap-1 text-xs font-medium transition-colors
                 ${isActive ? "text-forest" : "text-stone"}`
              }
            >
              {({ isActive }) => (
                <>
                  <div className={`p-1.5 rounded-xl transition-colors ${isActive ? "bg-foam" : ""}`}>
                    <Icon size={18} />
                  </div>
                  {label}
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </div>
    </div>
  )
}