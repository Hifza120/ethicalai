import { Send } from "lucide-react"

export default function ChatInput({ value, onChange, onSend, disabled }) {

  function handleKeyDown(e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault()
      onSend(value)
    }
  }

  return (
    <div className="px-6 py-4 bg-white border-t border-stone/40">
      <div className="flex items-end gap-3 bg-parchment border border-stone/60 rounded-2xl px-4 py-3
                      focus-within:border-sage focus-within:ring-1 focus-within:ring-sage transition-all">
        <textarea
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask anything..."
          disabled={disabled}
          rows={1}
          className="flex-1 bg-transparent text-sm text-ink placeholder:text-stone resize-none
                     outline-none max-h-32 leading-relaxed"
          style={{ overflowY: "auto" }}
          onInput={(e) => {
            e.target.style.height = "auto"
            e.target.style.height = e.target.scrollHeight + "px"
          }}
        />
        <button
          onClick={() => onSend(value)}
          disabled={disabled || !value.trim()}
          className={`flex-shrink-0 w-8 h-8 rounded-xl flex items-center justify-center transition-all
            ${value.trim() && !disabled
              ? "bg-forest text-foam hover:bg-sage"
              : "bg-stone/20 text-stone cursor-not-allowed"
            }`}
        >
          <Send size={14} />
        </button>
      </div>
    </div>
  )
}