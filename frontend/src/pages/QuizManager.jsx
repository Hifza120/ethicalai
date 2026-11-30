import { useState, useEffect } from "react"
import { Upload, Trash2, Loader2, ClipboardList, FileText, Plus } from "lucide-react"
import toast from "react-hot-toast"
import api from "../utils/api"
import { API_ROUTES } from "../utils/constants"

const toInput = (iso) => {            // ISO (UTC) -> value for <input type="datetime-local"> in the teacher's own time zone
  if (!iso) return ""
  const d = new Date(iso), p = (n) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}
const toISO = (v) => (v ? new Date(v).toISOString() : null)
const fmt = (iso) => new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
const STATUS = {
  live:      { label: "Live now",  cls: "bg-foam text-forest" },
  scheduled: { label: "Scheduled", cls: "bg-amber-50 text-copper" },
  ended:     { label: "Ended",     cls: "bg-parchment text-stone" },
  inactive:  { label: "Switched off", cls: "bg-parchment text-stone" },
}

const TOPICS = ["Calculus", "Psychology", "Business Law", "Programming Fundamentals", "Data Structures"]

// "1. What is a stack?" / "Q2) ..." -> "What is a stack?"
const NUMBERING = /^\s*(?:q(?:uestion)?\s*)?\d{1,3}\s*[.):\-]\s*/i
function parseQuestions(text) {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
  const numbered = lines.some((l) => NUMBERING.test(l))
  if (!numbered) return lines                       // one question per line
  const out = []                                    // numbered quiz: wrapped lines (PDF/Word) belong to the previous question
  for (const l of lines) {
    if (NUMBERING.test(l)) out.push(l.replace(NUMBERING, "").trim())
    else if (out.length) out[out.length - 1] += " " + l
  }
  return out.filter(Boolean)
}

function FileButton({ onText }) {
  const [busy, setBusy] = useState(false)
  async function pick(e) {
    const f = e.target.files?.[0]
    e.target.value = ""
    if (!f) return
    const fd = new FormData()
    fd.append("file", f)
    setBusy(true)
    try {
      const { data } = await api.post(API_ROUTES.EXTRACT, fd)   // the server reads PDF / DOCX / TXT
      onText(data.text)
      toast.success("File read. Please check the text below before saving")
    } catch (err) {
      toast.error(err.response?.data?.detail || "Could not read this file")
    } finally {
      setBusy(false)
    }
  }
  return (
    <label className="inline-flex items-center gap-2 px-3 py-2 rounded-xl border border-stone/40 bg-white text-xs text-ink hover:border-sage cursor-pointer transition-colors">
      {busy ? <Loader2 size={13} className="animate-spin" /> : <Upload size={13} />}
      {busy ? "Reading..." : "Upload PDF / Word / text"}
      <input type="file" accept=".pdf,.docx,.txt,.md,.csv" className="hidden" onChange={pick} disabled={busy} />
    </label>
  )
}

function TopicInput({ value, onChange }) {
  return (
    <>
      <input list="topic-list" className="input-field" placeholder="Course / topic (e.g. Data Structures)"
             value={value} onChange={(e) => onChange(e.target.value)} />
      <datalist id="topic-list">{TOPICS.map((t) => <option key={t} value={t} />)}</datalist>
    </>
  )
}

export default function QuizManager() {
  const [tab, setTab] = useState("quizzes")

  const [quizzes, setQuizzes] = useState([])
  const [qForm, setQForm]     = useState({ title: "", topic: "", text: "", active: true, starts: "", ends: "" })
  const [editing, setEditing] = useState(null)   // { id, starts, ends } while changing a quiz time
  const [notes, setNotes]     = useState([])
  const [nForm, setNForm]     = useState({ title: "", topic: "", text: "" })
  const [saving, setSaving]   = useState(false)

  const err = (e, fallback) => toast.error(e.response?.data?.detail || fallback)
  const loadQuizzes = () => api.get(API_ROUTES.QUIZZES).then((r) => setQuizzes(r.data)).catch((e) => err(e, "Could not load quizzes"))
  const loadNotes   = () => api.get(API_ROUTES.NOTES).then((r) => setNotes(r.data)).catch((e) => err(e, "Could not load notes"))
  useEffect(() => { loadQuizzes(); loadNotes() }, [])

  const questions = parseQuestions(qForm.text)

  async function saveQuiz(e) {
    e.preventDefault()
    if (!qForm.title.trim() || questions.length === 0) { toast.error("Add a title and at least one question"); return }
    setSaving(true)
    try {
      if (qForm.starts && qForm.ends && new Date(qForm.ends) <= new Date(qForm.starts)) {
        toast.error("The end time must be after the start time"); setSaving(false); return
      }
      await api.post(API_ROUTES.QUIZZES, {
        title: qForm.title, topic: qForm.topic, questions, active: qForm.active,
        starts_at: toISO(qForm.starts), ends_at: toISO(qForm.ends),
      })
      toast.success("Quiz uploaded")
      setQForm({ title: "", topic: "", text: "", active: true, starts: "", ends: "" })
      loadQuizzes()
    } catch (e2) { err(e2, "Could not upload quiz") } finally { setSaving(false) }
  }

  async function toggleQuiz(z) {
    try { await api.patch(`${API_ROUTES.QUIZZES}/${z.id}`, { active: !z.active }); loadQuizzes() }
    catch (e) { err(e, "Could not update quiz") }
  }
  async function saveSchedule() {
    if (editing.starts && editing.ends && new Date(editing.ends) <= new Date(editing.starts)) {
      toast.error("The end time must be after the start time"); return
    }
    try {
      await api.patch(`${API_ROUTES.QUIZZES}/${editing.id}/schedule`, { starts_at: toISO(editing.starts), ends_at: toISO(editing.ends) })
      toast.success("Quiz time updated")
      setEditing(null); loadQuizzes()
    } catch (e) { err(e, "Could not update the time") }
  }
  async function deleteQuiz(z) {
    if (!window.confirm(`Delete quiz "${z.title}"?`)) return
    try { await api.delete(`${API_ROUTES.QUIZZES}/${z.id}`); loadQuizzes() } catch (e) { err(e, "Could not delete quiz") }
  }

  async function saveNote(e) {
    e.preventDefault()
    if (!nForm.title.trim() || nForm.text.trim().split(/\s+/).length < 10) { toast.error("Add a title and at least 10 words of notes"); return }
    setSaving(true)
    try {
      await api.post(API_ROUTES.NOTES, nForm)
      toast.success("Notes saved. The tutor will use them from now on")
      setNForm({ title: "", topic: "", text: "" })
      loadNotes()
    } catch (e2) { err(e2, "Could not save notes") } finally { setSaving(false) }
  }
  async function deleteNote(n) {
    if (!window.confirm(`Delete notes "${n.title}"?`)) return
    try { await api.delete(`${API_ROUTES.NOTES}/${n.id}`); loadNotes() } catch (e) { err(e, "Could not delete notes") }
  }

  const tabBtn = (id, Icon, label) => (
    <button
      onClick={() => setTab(id)}
      className={`flex items-center gap-2 px-4 py-2 text-xs font-medium transition-colors
        ${tab === id ? "bg-forest text-foam" : "text-stone hover:text-ink"}`}
    >
      <Icon size={13} /> {label}
    </button>
  )

  return (
    <div className="max-w-3xl mx-auto">
      <div className="mb-6">
        <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>Quizzes &amp; Notes</h2>
        <p className="text-stone text-sm">
          Upload your quiz so the tutor never hands out its answers, and upload your notes so explanations follow your teaching.
        </p>
      </div>

      <div className="flex rounded-xl border border-stone/40 overflow-hidden bg-white w-fit mb-6">
        {tabBtn("quizzes", ClipboardList, "Quizzes")}
        {tabBtn("notes", FileText, "Teacher notes")}
      </div>

      {tab === "quizzes" && (
        <div className="flex flex-col gap-5">
          <form onSubmit={saveQuiz} className="bg-white border border-stone/40 rounded-xl p-6 flex flex-col gap-4">
            <p className="text-sm font-medium text-ink" style={{ fontFamily: "Georgia, serif" }}>Upload a quiz</p>
            <input className="input-field" placeholder="Quiz title (e.g. Quiz 2 - Stacks and Queues)"
                   value={qForm.title} onChange={(e) => setQForm({ ...qForm, title: e.target.value })} />
            <TopicInput value={qForm.topic} onChange={(v) => setQForm({ ...qForm, topic: v })} />
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-medium text-ink uppercase tracking-wide">Questions (one per line)</label>
                <FileButton onText={(t) => setQForm((f) => ({ ...f, text: t }))} />
              </div>
              <textarea rows={7} className="input-field resize-y"
                        placeholder={"1. What is the difference between a stack and a queue?\n2. Explain Big O notation.\n3. ..."}
                        value={qForm.text} onChange={(e) => setQForm({ ...qForm, text: e.target.value })} />
              <p className="text-xs text-stone mt-1">{questions.length} question(s) detected. Numbering like "1." or "Q2)" is removed automatically. After uploading a PDF, delete any heading lines (name, date, marks) that are not questions.</p>
            </div>
            <div>
              <p className="text-xs font-medium text-ink uppercase tracking-wide mb-1.5">Quiz time (optional)</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-stone mb-1">Starts at</label>
                  <input type="datetime-local" className="input-field" value={qForm.starts}
                         onChange={(e) => setQForm({ ...qForm, starts: e.target.value })} />
                </div>
                <div>
                  <label className="block text-xs text-stone mb-1">Ends at</label>
                  <input type="datetime-local" className="input-field" value={qForm.ends}
                         onChange={(e) => setQForm({ ...qForm, ends: e.target.value })} />
                </div>
              </div>
              <p className="text-xs text-stone mt-1.5">
                Only during this time the tutor will refuse to give the quiz answers. Before the start or after the end, students can ask about these topics normally. Leave empty to protect the quiz from now until you switch it off.
              </p>
            </div>
            <label className="flex items-center gap-2 text-sm text-ink cursor-pointer">
              <input type="checkbox" checked={qForm.active} onChange={(e) => setQForm({ ...qForm, active: e.target.checked })} />
              Switch this quiz on (it still follows the time above)
            </label>
            <button type="submit" disabled={saving} className="btn-primary flex items-center justify-center gap-2 py-2.5">
              {saving ? <><Loader2 size={15} className="animate-spin" /> Uploading...</> : <><Plus size={15} /> Upload quiz</>}
            </button>
          </form>

          {quizzes.length === 0 && <p className="text-center text-stone text-sm py-6">No quizzes uploaded yet</p>}
          {quizzes.map((z) => {
            const st = STATUS[z.status] || STATUS.inactive
            return (
              <div key={z.id} className="bg-white border border-stone/40 rounded-xl px-5 py-4">
                <div className="flex items-center gap-3 flex-wrap">
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-ink truncate">{z.title}</p>
                    <p className="text-xs text-stone mt-0.5">{z.topic || "No topic"} · {z.questions.length} questions · {z.created}</p>
                  </div>
                  <span className={`text-xs font-medium px-3 py-1.5 rounded-full ${st.cls}`}>{st.label}</span>
                  <button onClick={() => toggleQuiz(z)}
                          className="text-xs font-medium px-3 py-1.5 rounded-full border border-stone/40 text-ink hover:border-sage transition-colors">
                    {z.active ? "Switch off" : "Switch on"}
                  </button>
                  <button onClick={() => deleteQuiz(z)} className="text-stone hover:text-terra p-1.5 rounded-lg hover:bg-orange-50">
                    <Trash2 size={15} />
                  </button>
                </div>

                <div className="mt-3 flex items-center gap-3 flex-wrap text-xs text-stone">
                  <span>
                    {z.starts_at ? `From ${fmt(z.starts_at)}` : "Starts immediately"}
                    {" · "}
                    {z.ends_at ? `until ${fmt(z.ends_at)}` : "no end time"}
                  </span>
                  <button onClick={() => setEditing({ id: z.id, starts: toInput(z.starts_at), ends: toInput(z.ends_at) })}
                          className="text-sage hover:text-forest font-medium">Change time</button>
                </div>

                {editing?.id === z.id && (
                  <div className="mt-3 p-3 rounded-xl bg-parchment border border-stone/30 grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs text-stone mb-1">Starts at</label>
                      <input type="datetime-local" className="input-field" value={editing.starts}
                             onChange={(e) => setEditing({ ...editing, starts: e.target.value })} />
                    </div>
                    <div>
                      <label className="block text-xs text-stone mb-1">Ends at</label>
                      <input type="datetime-local" className="input-field" value={editing.ends}
                             onChange={(e) => setEditing({ ...editing, ends: e.target.value })} />
                    </div>
                    <div className="sm:col-span-2 flex gap-2">
                      <button onClick={saveSchedule} className="btn-primary py-2 px-4 text-xs">Save time</button>
                      <button onClick={() => setEditing(null)} className="text-xs text-stone hover:text-ink px-3">Cancel</button>
                    </div>
                  </div>
                )}

                <details className="mt-3">
                  <summary className="text-xs text-sage cursor-pointer">Show questions</summary>
                  <ol className="list-decimal pl-5 mt-2 text-xs text-stone flex flex-col gap-1">
                    {z.questions.map((q, i) => <li key={i}>{q}</li>)}
                  </ol>
                </details>
              </div>
            )
          })}
        </div>
      )}

      {tab === "notes" && (
        <div className="flex flex-col gap-5">
          <form onSubmit={saveNote} className="bg-white border border-stone/40 rounded-xl p-6 flex flex-col gap-4">
            <p className="text-sm font-medium text-ink" style={{ fontFamily: "Georgia, serif" }}>Upload teacher notes</p>
            <input className="input-field" placeholder="Notes title (e.g. Stacks and Queues - Week 3)"
                   value={nForm.title} onChange={(e) => setNForm({ ...nForm, title: e.target.value })} />
            <TopicInput value={nForm.topic} onChange={(v) => setNForm({ ...nForm, topic: v })} />
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-medium text-ink uppercase tracking-wide">Notes</label>
                <FileButton onText={(t) => setNForm((f) => ({ ...f, text: t }))} />
              </div>
              <textarea rows={10} className="input-field resize-y"
                        placeholder="Paste your notes here. Separate topics with a blank line so the tutor can find the right part."
                        value={nForm.text} onChange={(e) => setNForm({ ...nForm, text: e.target.value })} />
            </div>
            <button type="submit" disabled={saving} className="btn-primary flex items-center justify-center gap-2 py-2.5">
              {saving ? <><Loader2 size={15} className="animate-spin" /> Saving...</> : <><Plus size={15} /> Save notes</>}
            </button>
          </form>

          {notes.length === 0 && <p className="text-center text-stone text-sm py-6">No notes uploaded yet</p>}
          {notes.map((n) => (
            <div key={n.id} className="bg-white border border-stone/40 rounded-xl px-5 py-4 flex items-start gap-3">
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-ink truncate">{n.title}</p>
                <p className="text-xs text-stone mt-0.5">{n.topic || "No topic"} · {n.words} words · {n.created}</p>
                <p className="text-xs text-stone mt-2 line-clamp-2">{n.preview}</p>
              </div>
              <button onClick={() => deleteNote(n)} className="text-stone hover:text-terra p-1.5 rounded-lg hover:bg-orange-50">
                <Trash2 size={15} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}