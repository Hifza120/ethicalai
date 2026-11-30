import { useState, useRef, useEffect } from "react"
import { Plus, Trash2, PanelLeft } from "lucide-react"
import toast from "react-hot-toast"
import useAuthStore from "../store/authStore"
import MessageBubble from "../components/chats/MessageBubble"
import ChatInput from "../components/chats/ChatInput"
import api from "../utils/api"
import { API_ROUTES } from "../utils/constants"

export default function Chat() {
  const { user } = useAuthStore()
  const [sessions, setSessions]       = useState([{ id: 1, title: "New conversation", messages: [], createdAt: new Date() }])
  const [activeId, setActiveId]       = useState(1)
  const [input, setInput]             = useState("")
  const [responding, setResponding]   = useState(false)
  const [drawerOpen, setDrawerOpen]   = useState(false)
  const bottomRef                     = useRef(null)

  const activeSession = sessions.find((s) => s.id === activeId)
  const messages      = activeSession?.messages || []

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages])

  function newSession() {
    const id = Date.now()
    setSessions((prev) => [...prev, { id, title: "New conversation", messages: [], createdAt: new Date() }])
    setActiveId(id)
    setDrawerOpen(false)
  }

  function deleteSession(id) {
    if (sessions.length === 1) { toast.error("You need at least one conversation"); return }
    setSessions((prev) => prev.filter((s) => s.id !== id))
    if (activeId === id) setActiveId(sessions[0].id)
  }

  function switchSession(id) {
    setActiveId(id)
    setDrawerOpen(false)
  }

  function updateSession(id, newMessage, isUser) {
    setSessions((prev) => prev.map((s) => {
      if (s.id !== id) return s
      const updated = [...s.messages, newMessage]
      const title = s.messages.length === 0 && isUser
        ? newMessage.text.slice(0, 32) + (newMessage.text.length > 32 ? "…" : "")
        : s.title
      return { ...s, messages: updated, title }
    }))
  }

  async function handleSend(text) {
    if (!text.trim() || responding) return
    const userMsg = { id: Date.now(), role: "user", text: text.trim(), timestamp: new Date() }
    updateSession(activeId, userMsg, true)
    setInput("")
    setResponding(true)
    try {
      const { data } = await api.post(API_ROUTES.CHAT, {
        message: text.trim(),
        session_id: activeSession?.serverId || null,
      })
      // remember the MongoDB session id so the next message continues the same conversation
      setSessions((prev) => prev.map((s) => s.id === activeId ? { ...s, serverId: data.session_id } : s))
      const botMsg = {
        id: Date.now() + 1, role: "bot", text: data.reply,
        intent: data.intent, confidence: data.confidence,
        tier: data.tier, source: data.source, timestamp: new Date(),
      }
      updateSession(activeId, botMsg, false)
    } catch (err) {
      toast.error(err.response?.data?.detail || "Could not reach the tutor server")
    } finally {
      setResponding(false)
    }
  }

  return (
    <div className="flex h-[calc(100vh-3.5rem)] -m-4 lg:-m-6">

      {/* Mobile drawer overlay */}
      {drawerOpen && (
        <div
          className="fixed inset-0 bg-black/40 z-20 lg:hidden"
          onClick={() => setDrawerOpen(false)}
        />
      )}

      {/* Sessions sidebar — drawer on mobile, static on desktop */}
      <div className={`
        fixed top-0 left-0 h-full z-30 w-64 bg-white border-r border-stone/40 flex flex-col transition-transform duration-300
        lg:static lg:z-auto lg:!transform-none lg:translate-x-0
        ${drawerOpen ? "translate-x-0" : "-translate-x-full"}
      `}>
        <div className="p-4 border-b border-stone/40">
          <button onClick={newSession} className="btn-primary w-full flex items-center justify-center gap-2 py-2">
            <Plus size={15} />
            New chat
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-2 flex flex-col gap-1">
          {sessions.map((s) => (
            <div
              key={s.id}
              onClick={() => switchSession(s.id)}
              className={`group flex items-center justify-between gap-2 px-3 py-2.5 rounded-lg cursor-pointer transition-colors
                ${s.id === activeId ? "bg-foam border border-sage/30" : "hover:bg-parchment"}`}
            >
              <div className="flex-1 min-w-0">
                <p className={`text-xs font-medium truncate ${s.id === activeId ? "text-forest" : "text-ink"}`}>
                  {s.title}
                </p>
                <p className="text-xs text-stone mt-0.5">{s.messages.length} messages</p>
              </div>
              <button
                onClick={(e) => { e.stopPropagation(); deleteSession(s.id) }}
                className="opacity-0 group-hover:opacity-100 text-stone hover:text-terra transition-all"
              >
                <Trash2 size={13} />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Chat area */}
      <div className="flex-1 flex flex-col bg-parchment min-w-0">

        {/* Mobile chat header */}
        <div className="lg:hidden flex items-center gap-3 px-4 h-12 bg-white border-b border-stone/40 flex-shrink-0">
          <button
            onClick={() => setDrawerOpen(true)}
            className="text-stone hover:text-ink transition-colors p-1"
          >
            <PanelLeft size={18} />
          </button>
          <p className="text-sm font-medium text-ink truncate flex-1">
            {activeSession?.title || "New conversation"}
          </p>
          <button onClick={newSession} className="text-stone hover:text-forest transition-colors p-1">
            <Plus size={18} />
          </button>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-4 lg:px-6 py-6 flex flex-col gap-4">
          {messages.length === 0 && (
            <div className="flex-1 flex flex-col items-center justify-center text-center py-20">
              <div className="w-14 h-14 rounded-2xl bg-foam flex items-center justify-center mb-4 border border-sage/20">
                <span className="text-2xl">∞</span>
              </div>
              <h3 className="text-ink mb-2" style={{ fontFamily: "Georgia, serif" }}>Start a conversation</h3>
              <p className="text-stone text-sm max-w-xs leading-relaxed">
                Ask me anything about your coursework. I'll help you learn while keeping academic integrity intact.
              </p>
              <div className="mt-8 flex flex-col gap-2 w-full max-w-sm">
                {[
                  "Explain recursion with a simple example",
                  "What is the difference between stack and queue?",
                  "Help me understand Big O notation",
                ].map((suggestion) => (
                  <button
                    key={suggestion}
                    onClick={() => handleSend(suggestion)}
                    className="text-left px-4 py-3 rounded-xl bg-white border border-stone/40 text-sm text-ink hover:border-sage hover:bg-foam transition-colors duration-200"
                  >
                    {suggestion}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg) => (
            <MessageBubble key={msg.id} message={msg} />
          ))}

          {responding && (
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 rounded-full bg-forest flex items-center justify-center flex-shrink-0">
                <span className="text-foam text-xs font-bold">AI</span>
              </div>
              <div className="bg-white border border-stone/40 rounded-2xl rounded-tl-sm px-4 py-3">
                <div className="flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-sage animate-bounce" style={{ animationDelay: "0ms" }} />
                  <span className="w-1.5 h-1.5 rounded-full bg-sage animate-bounce" style={{ animationDelay: "150ms" }} />
                  <span className="w-1.5 h-1.5 rounded-full bg-sage animate-bounce" style={{ animationDelay: "300ms" }} />
                </div>
              </div>
            </div>
          )}

          <div ref={bottomRef} />
        </div>

        <ChatInput value={input} onChange={setInput} onSend={handleSend} disabled={responding} />
      </div>
    </div>
  )
}