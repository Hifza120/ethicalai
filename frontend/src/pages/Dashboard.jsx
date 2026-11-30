import { useState, useEffect } from "react"
import api from "../utils/api"
import { API_ROUTES } from "../utils/constants"
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, PieChart, Pie, Cell } from "recharts"
import { Users, MessageSquare, Ban, TrendingUp } from "lucide-react"

const CustomTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null
  return (
    <div className="bg-white border border-stone/40 rounded-xl px-4 py-3 shadow-sm text-xs">
      <p className="font-medium text-ink mb-2">{label}</p>
      {payload.map((p) => (
        <p key={p.name} style={{ color: p.fill }} className="capitalize">
          {p.name}: {p.value}
        </p>
      ))}
    </div>
  )
}

export default function Dashboard() {
  const [data, setData] = useState({ students: 0, queries_today: 0, blocked_today: 0, avg_confidence: 0,
                                     weekly: [], totals: { allowed: 0, blocked: 0, warning: 0 } })
  useEffect(() => {
    api.get(API_ROUTES.STATS).then((r) => setData(r.data)).catch(() => {})
  }, [])

  const WEEKLY = data.weekly
  const PIE_DATA = [
    { name: "Allowed", value: data.totals.allowed, color: "#1A4A42" },
    { name: "Blocked", value: data.totals.blocked, color: "#D85A30" },
    { name: "Warning", value: data.totals.warning, color: "#B87333" },
  ]
  const STATS = [
    { label: "Total Students",  value: data.students,          icon: Users,         color: "bg-foam text-forest"     },
    { label: "Queries Today",   value: data.queries_today,     icon: MessageSquare, color: "bg-amber-50 text-copper" },
    { label: "Blocked Today",   value: data.blocked_today,     icon: Ban,           color: "bg-orange-50 text-terra" },
    { label: "Avg Confidence",  value: `${data.avg_confidence}%`, icon: TrendingUp, color: "bg-foam text-sage"       },
  ]

  return (
    <div className="max-w-5xl mx-auto flex flex-col gap-6">

      <div>
        <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>Dashboard</h2>
        <p className="text-stone text-sm">Weekly overview of student query activity</p>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {STATS.map(({ label, value, icon: Icon, color }) => (
          <div key={label} className="bg-white border border-stone/40 rounded-xl p-5">
            <div className={`w-10 h-10 rounded-xl flex items-center justify-center mb-3 ${color}`}>
              <Icon size={18} />
            </div>
            <p className="text-2xl font-semibold text-ink">{value}</p>
            <p className="text-xs text-stone mt-1">{label}</p>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">

        <div className="col-span-2 bg-white border border-stone/40 rounded-xl p-5">
          <p className="text-sm font-medium text-ink mb-4" style={{ fontFamily: "Georgia, serif" }}>
            Query activity — this week
          </p>
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={WEEKLY} barSize={10} barGap={3}>
              <XAxis dataKey="day" tick={{ fontSize: 11, fill: "#C8BCA8" }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: "#C8BCA8" }} axisLine={false} tickLine={false} />
              <Tooltip content={<CustomTooltip />} cursor={{ fill: "rgba(200,188,168,0.1)" }} />
              <Bar dataKey="allowed" fill="#1A4A42" radius={[4, 4, 0, 0]} />
              <Bar dataKey="warning" fill="#B87333" radius={[4, 4, 0, 0]} />
              <Bar dataKey="blocked" fill="#D85A30" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
          <div className="flex items-center gap-5 mt-3">
            {[
              { color: "#1A4A42", label: "Allowed"  },
              { color: "#B87333", label: "Warning"  },
              { color: "#D85A30", label: "Blocked"  },
            ].map(({ color, label }) => (
              <div key={label} className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-sm" style={{ background: color }} />
                <span className="text-xs text-stone">{label}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white border border-stone/40 rounded-xl p-5">
          <p className="text-sm font-medium text-ink mb-4" style={{ fontFamily: "Georgia, serif" }}>
            Overall breakdown
          </p>
          <ResponsiveContainer width="100%" height={180}>
            <PieChart>
              <Pie
                data={PIE_DATA}
                cx="50%"
                cy="50%"
                innerRadius={50}
                outerRadius={75}
                paddingAngle={3}
                dataKey="value"
              >
                {PIE_DATA.map((entry) => (
                  <Cell key={entry.name} fill={entry.color} />
                ))}
              </Pie>
              <Tooltip
                formatter={(value, name) => [value, name]}
                contentStyle={{ fontSize: 11, borderRadius: 8, border: "1px solid #C8BCA8" }}
              />
            </PieChart>
          </ResponsiveContainer>
          <div className="flex flex-col gap-2 mt-2">
            {PIE_DATA.map(({ name, value, color }) => (
              <div key={name} className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="w-2.5 h-2.5 rounded-full" style={{ background: color }} />
                  <span className="text-xs text-stone">{name}</span>
                </div>
                <span className="text-xs font-medium text-ink">{value}</span>
              </div>
            ))}
          </div>
        </div>

      </div>
    </div>
  )
}