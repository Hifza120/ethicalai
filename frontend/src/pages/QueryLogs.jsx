import { useState, useEffect } from "react"
import toast from "react-hot-toast"
import api from "../utils/api"
import { API_ROUTES } from "../utils/constants"
import { Search, Check, Ban, AlertTriangle } from "lucide-react"

const BADGE = {
  allowed: { icon: Check,         className: "badge-allowed", label: "Allowed"  },
  blocked: { icon: Ban,           className: "badge-blocked", label: "Blocked"  },
  warning: { icon: AlertTriangle, className: "badge-warning", label: "Warning"  },
}

const FILTERS = ["all", "allowed", "blocked", "warning"]

export default function QueryLogs() {
  const [search, setSearch]   = useState("")
  const [filter, setFilter]   = useState("all")
  const [logs, setLogs]       = useState([])

  useEffect(() => {
    api.get(API_ROUTES.LOGS)
      .then((r) => setLogs(r.data.map((l) => ({
        id: l.id,
        student: l.name || l.email,
        query: l.message,
        intent: l.ui_intent,
        confidence: l.confidence,
        time: new Date(l.date).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }),
      }))))
      .catch((err) => toast.error(err.response?.data?.detail || "Could not load logs"))
  }, [])

  const filtered = logs.filter((log) => {
    const matchSearch = log.student.toLowerCase().includes(search.toLowerCase()) ||
                        log.query.toLowerCase().includes(search.toLowerCase())
    const matchFilter = filter === "all" || log.intent === filter
    return matchSearch && matchFilter
  })

  return (
    <div className="max-w-5xl mx-auto">

      <div className="mb-6">
        <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>Query Logs</h2>
        <p className="text-stone text-sm">All student queries with intent classification</p>
      </div>

      <div className="flex items-center gap-3 mb-6">
        <div className="relative flex-1">
          <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-stone" />
          <input
            type="text"
            placeholder="Search by student or query..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="input-field pl-10"
          />
        </div>
        <div className="flex rounded-xl border border-stone/40 overflow-hidden bg-white">
          {FILTERS.map((f) => (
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

<div className="bg-white border border-stone/40 rounded-xl overflow-hidden">
  <div className="overflow-x-auto">
  <table className="w-full min-w-[600px]">
         <thead>
            <tr className="border-b border-stone/40 bg-parchment">
              {["Student", "Query", "Intent", "Confidence", "Time"].map((h) => (
                <th key={h} className="text-left text-xs font-medium text-stone uppercase tracking-wide px-5 py-3">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 && (
              <tr>
                <td colSpan={5} className="text-center text-stone text-sm py-12">
                  No logs found
                </td>
              </tr>
            )}
            {filtered.map((log, i) => {
              const { icon: Icon, className, label } = BADGE[log.intent]
              return (
                <tr
                  key={log.id}
                  className={`border-b border-stone/20 hover:bg-parchment/50 transition-colors
                    ${i === filtered.length - 1 ? "border-b-0" : ""}`}
                >
                  <td className="px-5 py-3.5 text-sm font-medium text-ink whitespace-nowrap">
                    {log.student}
                  </td>
                  <td className="px-5 py-3.5 text-sm text-stone max-w-xs truncate">
                    {log.query}
                  </td>
                  <td className="px-5 py-3.5">
                    <span className={`inline-flex items-center gap-1 ${className}`}>
                      <Icon size={11} />
                      {label}
                    </span>
                  </td>
                  <td className="px-5 py-3.5">
                    <div className="flex items-center gap-2">
                      <div className="w-16 h-1.5 rounded-full bg-stone/20 overflow-hidden">
                        <div
                          className="h-full rounded-full bg-forest"
                          style={{ width: `${log.confidence}%` }}
                        />
                      </div>
                      <span className="text-xs text-stone">{log.confidence}%</span>
                    </div>
                  </td>
                  <td className="px-5 py-3.5 text-xs text-stone whitespace-nowrap">
                    {log.time}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
    </div>
  )
}