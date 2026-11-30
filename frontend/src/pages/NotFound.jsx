import { useNavigate } from "react-router-dom"

export default function NotFound() {
  const navigate = useNavigate()

  return (
    <div className="min-h-screen bg-parchment flex flex-col items-center justify-center gap-4">
      <h1 className="text-forest text-6xl font-bold" style={{ fontFamily: "Georgia, serif" }}>404</h1>
      <p className="text-ink text-lg">Page not found</p>
      <p className="text-stone text-sm">The page you're looking for doesn't exist.</p>
      <button onClick={() => navigate(-1)} className="btn-primary mt-4">
        Go back
      </button>
    </div>
  )
}