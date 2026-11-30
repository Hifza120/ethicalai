function formatTime(date) {
  return new Date(date).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
}

export default function MessageBubble({ message }) {
  const { role, text, timestamp } = message

  if (role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[70%]">
          <div className="bg-forest text-foam text-sm px-4 py-3 rounded-2xl rounded-tr-sm leading-relaxed">
            {text}
          </div>
          <p className="text-xs text-stone mt-1 text-right">{formatTime(timestamp)}</p>
        </div>
      </div>
    )
  }

  return (
    <div className="flex items-start gap-3 max-w-[80%]">
      <div className="w-8 h-8 rounded-full bg-forest flex items-center justify-center flex-shrink-0 mt-1">
        <span className="text-foam text-xs font-bold">AI</span>
      </div>
      <div className="flex-1">
        <div className="text-sm px-4 py-3 rounded-2xl rounded-tl-sm leading-relaxed bg-white border border-stone/40 text-ink">
          {text}
        </div>
        <p className="text-xs text-stone mt-1">{formatTime(timestamp)}</p>
      </div>
    </div>
  )
}