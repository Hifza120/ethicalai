import { useState, useEffect } from "react"
import { Search, Plus, Trash2, Shield, GraduationCap, BookOpen, X, Loader2 } from "lucide-react"
import toast from "react-hot-toast"
import api from "../utils/api"
import { API_ROUTES } from "../utils/constants"
import useAuthStore from "../store/authStore"

const ROLE_ICON = {
  student:  { icon: GraduationCap, className: "bg-foam text-forest"     },
  educator: { icon: BookOpen,      className: "bg-amber-50 text-copper"  },
  admin:    { icon: Shield,        className: "bg-orange-50 text-terra"  },
}

const EMPTY = { name: "", email: "", password: "", role: "student" }

export default function UserManagement() {
  const me = useAuthStore((s) => s.user)
  const [users, setUsers]   = useState([])
  const [search, setSearch] = useState("")
  const [filter, setFilter] = useState("all")
  const [modal, setModal]   = useState(false)
  const [form, setForm]     = useState(EMPTY)
  const [saving, setSaving] = useState(false)

  function load() {
    api.get(API_ROUTES.USERS)
      .then((r) => setUsers(r.data))
      .catch((err) => toast.error(err.response?.data?.detail || "Could not load users"))
  }
  useEffect(load, [])

  const filtered = users.filter((u) => {
    const matchSearch = u.name.toLowerCase().includes(search.toLowerCase()) ||
                        u.email.toLowerCase().includes(search.toLowerCase())
    const matchFilter = filter === "all" || u.role === filter
    return matchSearch && matchFilter
  })

  async function deleteUser(user) {
    if (!window.confirm(`Remove ${user.name}? Their chat sessions will be deleted.`)) return
    try {
      await api.delete(`${API_ROUTES.USERS}/${user.id}`)
      setUsers((prev) => prev.filter((u) => u.id !== user.id))
      toast.success("User removed")
    } catch (err) {
      toast.error(err.response?.data?.detail || "Could not remove user")
    }
  }

  async function addUser(e) {
    e.preventDefault()
    setSaving(true)
    try {
      await api.post(API_ROUTES.USERS, form)
      toast.success("User created")
      setModal(false); setForm(EMPTY); load()
    } catch (err) {
      toast.error(err.response?.data?.detail || "Could not create user")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="max-w-5xl mx-auto">

      <div className="flex items-start justify-between mb-6">
        <div>
          <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>User Management</h2>
          <p className="text-stone text-sm">{users.length} total users</p>
        </div>
        <button onClick={() => setModal(true)} className="btn-primary flex items-center gap-2">
          <Plus size={15} />
          Add user
        </button>
      </div>

      <div className="flex items-center gap-3 mb-6">
        <div className="relative flex-1">
          <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-stone" />
          <input
            type="text"
            placeholder="Search users..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="input-field pl-10"
          />
        </div>
        <div className="flex rounded-xl border border-stone/40 overflow-hidden bg-white">
          {["all", "student", "educator", "admin"].map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`px-4 py-2 text-xs font-medium capitalize transition-colors
                ${filter === f ? "bg-forest text-foam" : "text-stone hover:text-ink"}`}
            >
              {f}
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-3">
        {filtered.length === 0 && <div className="text-center py-16 text-stone text-sm">No users found</div>}
        {filtered.map((user) => {
          const { icon: Icon, className } = ROLE_ICON[user.role]
          const isMe = me?.email === user.email
          return (
            <div
              key={user.id}
              className="bg-white border border-stone/40 rounded-xl px-5 py-4 flex items-center gap-4
                         hover:border-sage/60 transition-colors"
            >
              <div className={`w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0 ${className}`}>
                <Icon size={18} />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-ink">{user.name}</p>
                <p className="text-xs text-stone mt-0.5">{user.email}</p>
              </div>
              <div className="text-xs text-stone text-center">
                <p className="font-medium text-ink capitalize">{user.role}</p>
                <p>Joined {user.joined}</p>
              </div>
              {user.role === "student" && (
                <div className="text-xs text-stone text-center w-16">
                  <p className="font-medium text-ink">{user.queries}</p>
                  <p>queries</p>
                </div>
              )}
              <button
                onClick={() => deleteUser(user)}
                disabled={isMe}
                title={isMe ? "You cannot remove your own account" : "Remove user"}
                className="text-stone hover:text-terra transition-colors p-1.5 rounded-lg hover:bg-orange-50 disabled:opacity-30 disabled:cursor-not-allowed"
              >
                <Trash2 size={15} />
              </button>
            </div>
          )
        })}
      </div>

      {modal && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <form onSubmit={addUser} className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 relative flex flex-col gap-4">
            <button type="button" onClick={() => setModal(false)} className="absolute top-4 right-4 text-stone hover:text-ink">
              <X size={20} />
            </button>
            <h3 className="text-ink text-xl" style={{ fontFamily: "Georgia, serif" }}>Add user</h3>
            <input className="input-field" placeholder="Full name" value={form.name}
                   onChange={(e) => setForm({ ...form, name: e.target.value })} required />
            <input className="input-field" type="email" placeholder="Email" value={form.email}
                   onChange={(e) => setForm({ ...form, email: e.target.value })} required />
            <input className="input-field" type="password" placeholder="Password (min 8 characters)" value={form.password}
                   onChange={(e) => setForm({ ...form, password: e.target.value })} required minLength={8} />
            <select className="input-field capitalize" value={form.role}
                    onChange={(e) => setForm({ ...form, role: e.target.value })}>
              <option value="student">student</option>
              <option value="educator">educator</option>
              <option value="admin">admin</option>
            </select>
            <button type="submit" disabled={saving} className="btn-primary flex items-center justify-center gap-2 py-2.5">
              {saving ? <><Loader2 size={16} className="animate-spin" /> Creating...</> : "Create user"}
            </button>
          </form>
        </div>
      )}

    </div>
  )
}
