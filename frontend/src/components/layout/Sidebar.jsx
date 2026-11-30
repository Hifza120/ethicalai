import { NavLink, useNavigate } from "react-router-dom"
import { MessageSquare, History, LayoutDashboard, ScrollText, ClipboardList, Users, Settings, LogOut, X } from "lucide-react"
import useAuthStore from "../../store/authStore"
import { ROLES } from "../../utils/constants"
import LogoAnimated from "../shared/LogoAnimated"

const NAV = {
  [ROLES.STUDENT]: [
    { to: "/chat",      icon: MessageSquare,   label: "Chat"       },
    { to: "/history",   icon: History,         label: "History"    },
  ],
  [ROLES.EDUCATOR]: [
    { to: "/dashboard", icon: LayoutDashboard, label: "Dashboard"  },
    { to: "/logs",      icon: ScrollText,      label: "Query Logs" },
    { to: "/quizzes",   icon: ClipboardList,   label: "Quizzes & Notes" },
  ],
  [ROLES.ADMIN]: [
    { to: "/users",    icon: Users,         label: "Users"           },
    { to: "/logs",     icon: ScrollText,    label: "Query Logs"      },
    { to: "/quizzes",  icon: ClipboardList, label: "Quizzes & Notes" },
    { to: "/settings", icon: Settings,      label: "Settings"        },
  ],
}

export default function Sidebar({ onClose }) {
  const { user, role, logout } = useAuthStore()
  const navigate = useNavigate()
  const links = NAV[role] || []

  function handleLogout() {
    logout()
    navigate("/login")
  }

  return (
    <aside className="sidebar">
      <div className="flex items-center justify-between px-5 py-6 border-b border-white/10">
        <div className="flex items-center gap-3">
          <LogoAnimated size={36} variant="light" />
          <span className="text-foam text-base font-semibold" style={{ fontFamily: "Georgia, serif" }}>
            Ethical AI
          </span>
        </div>
        {/* Close button — mobile only */}
        <button
          onClick={onClose}
          className="lg:hidden text-foam/60 hover:text-foam transition-colors"
        >
          <X size={18} />
        </button>
      </div>

      <nav className="flex-1 px-3 py-5 flex flex-col gap-1">
        {links.map(({ to, icon: Icon, label }) => (
          <NavLink
            key={to}
            to={to}
            onClick={onClose}
            className={({ isActive }) => isActive ? "nav-link-active" : "nav-link"}
          >
            <Icon size={17} />
            {label}
          </NavLink>
        ))}
      </nav>

      <div className="px-3 py-4 border-t border-white/10">
        <div className="px-4 py-3 mb-2">
          <p className="text-foam text-sm font-medium truncate">{user?.name}</p>
          <p className="text-foam/40 text-xs capitalize">{role}</p>
        </div>
        <button onClick={handleLogout} className="nav-link w-full">
          <LogOut size={17} />
          Sign out
        </button>
      </div>
    </aside>
  )
}