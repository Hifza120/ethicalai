import useAuthStore from "../../store/authStore"

export default function Navbar({ title }) {
  const { user } = useAuthStore()

  return (
    <header className="h-14 bg-white border-b border-stone/40 flex items-center justify-between px-6 flex-shrink-0">
      <h2 className="text-ink text-base" style={{ fontFamily: "Georgia, serif" }}>
        {title}
      </h2>
      <div className="flex items-center gap-3">
        <span className="text-sm text-stone">{user?.email}</span>
        <div className="w-8 h-8 rounded-full bg-forest flex items-center justify-center text-foam text-xs font-semibold">
          {user?.name?.charAt(0).toUpperCase()}
        </div>
      </div>
    </header>
  )
}