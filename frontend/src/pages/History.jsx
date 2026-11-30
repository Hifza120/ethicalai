import { useState, useEffect } from "react"
import api from "../utils/api"
import { API_ROUTES } from "../utils/constants"
import { Search, MessageSquare, ChevronRight } from "lucide-react"

export default function History() {
  const [search, setSearch] = useState("")
  const [sessions, setSessions] = useState([])

  useEffect(() => {
    api.get(API_ROUTES.HISTORY).then((r) => setSessions(r.data)).catch(() => {})
  }, [])

  const filtered = sessions.filter((s) =>
    s.title.toLowerCase().includes(search.toLowerCase())
  )

  return (
    <div className="max-w-3xl mx-auto">

      <div className="mb-6">
        <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>Session History</h2>
        <p className="text-stone text-sm">Your past conversations</p>
      </div>

      <div className="relative mb-6">
        <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-stone" />
        <input
          type="text"
          placeholder="Search sessions..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="input-field pl-10"
        />
      </div>

      <div className="flex flex-col gap-3">
        {filtered.length === 0 && (
          <div className="text-center py-16 text-stone text-sm">No sessions found</div>
        )}

        {filtered.map((session) => (
          <div
            key={session.id}
            className="bg-white border border-stone/40 rounded-xl px-5 py-4 flex items-center gap-4
                       hover:border-sage hover:shadow-sm transition-all cursor-pointer group"
          >
            <div className="w-10 h-10 rounded-xl bg-foam flex items-center justify-center flex-shrink-0">
              <MessageSquare size={18} className="text-forest" />
            </div>

            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-ink truncate">{session.title}</p>
              <p className="text-xs text-stone mt-0.5">{session.date} · {session.messages} messages</p>
            </div>

            <ChevronRight size={15} className="text-stone group-hover:text-forest transition-colors flex-shrink-0" />
          </div>
        ))}
      </div>

    </div>
  )
}