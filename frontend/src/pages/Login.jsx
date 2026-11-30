import { useState } from "react"
import { useNavigate, Link } from "react-router-dom"
import { Eye, EyeOff, Loader2, X } from "lucide-react"
import toast from "react-hot-toast"
import useAuthStore from "../store/authStore"
import { ROLES, API_ROUTES } from "../utils/constants"
import api from "../utils/api"
import LogoAnimated from "../components/shared/LogoAnimated.jsx"

export default function Login() {
  const navigate = useNavigate()
  const login = useAuthStore((state) => state.login)

  const [form, setForm] = useState({ email: "", password: "", role: ROLES.STUDENT })
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)

  // Forgot password state
  const [forgotOpen, setForgotOpen] = useState(false)
  const [resetEmail, setResetEmail] = useState("")
  const [resetSending, setResetSending] = useState(false)
  const [resetSent, setResetSent] = useState(false)

  function handleChange(e) {
    setForm({ ...form, [e.target.name]: e.target.value })
  }

  async function handleSubmit(e) {
    e.preventDefault()
    if (!form.email || !form.password) {
      toast.error("Please fill in all fields")
      return
    }
    setLoading(true)
    try {
      const { data } = await api.post(API_ROUTES.LOGIN, form)
      login(data.user, data.token)
      const role = data.user.role
      toast.success("Welcome back!")
      if (role === ROLES.STUDENT) navigate("/chat")
      else if (role === ROLES.EDUCATOR) navigate("/dashboard")
      else navigate("/users")
    } catch (err) {
      toast.error(err.response?.data?.detail || "Could not reach the server")
    } finally {
      setLoading(false)
    }
  }

  async function handleResetRequest(e) {
    e.preventDefault()
    if (!resetEmail) {
      toast.error("Please enter your email address")
      return
    }
    setResetSending(true)
    try {
      await new Promise((r) => setTimeout(r, 1500))
      // Mock API call – replace with actual endpoint
      toast.success(`Password reset link sent to ${resetEmail}`)
      setResetSent(true)
      // Optionally auto-close after 3 seconds
      setTimeout(() => {
        setForgotOpen(false)
        setResetSent(false)
        setResetEmail("")
      }, 3000)
    } catch {
      toast.error("Failed to send reset link. Try again.")
    } finally {
      setResetSending(false)
    }
  }

  return (
    <div className="min-h-screen bg-parchment flex items-center justify-center p-6">
      <div className="w-full max-w-md">

        {/* Logo + title */}
        <div className="flex flex-col items-center mb-10">
          <LogoAnimated size={64} />
          <h1 className="text-forest text-2xl mt-4" style={{ fontFamily: "Georgia, serif" }}>
            Ethical AI
          </h1>
          <p className="text-stone text-sm mt-1 text-center">
            An intelligent academic assistant
          </p>
        </div>

        {/* Card */}
        <div className="bg-white rounded-2xl border border-stone/30 shadow-sm p-8">

          <div className="mb-6">
            <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>Welcome back</h2>
            <p className="text-stone text-sm">Sign in to your account to continue</p>
          </div>

          {/* Role switcher */}
          <div className="flex rounded-xl border border-stone/40 overflow-hidden mb-6 bg-parchment">
            {[ROLES.STUDENT, ROLES.EDUCATOR, ROLES.ADMIN].map((role) => (
              <button
                key={role}
                onClick={() => setForm({ ...form, role })}
                className={`flex-1 py-2.5 text-sm font-medium capitalize transition-colors duration-200
                  ${form.role === role
                    ? "bg-forest text-foam"
                    : "text-stone hover:text-ink"
                  }`}
              >
                {role}
              </button>
            ))}
          </div>

          <form onSubmit={handleSubmit} className="flex flex-col gap-5">
            <div>
              <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                Email address
              </label>
              <input
                type="email"
                name="email"
                value={form.email}
                onChange={handleChange}
                placeholder="you@university.edu"
                className="input-field"
              />
            </div>

            <div>
              <div className="flex justify-between items-center mb-1.5">
                <label className="block text-xs font-medium text-ink uppercase tracking-wide">
                  Password
                </label>
                <button
                  type="button"
                  onClick={() => {
                    setResetEmail(form.email || "")
                    setForgotOpen(true)
                    setResetSent(false)
                  }}
                  className="text-xs text-sage hover:text-forest transition-colors"
                >
                  Forgot password?
                </button>
              </div>
              <div className="relative">
                <input
                  type={showPassword ? "text" : "password"}
                  name="password"
                  value={form.password}
                  onChange={handleChange}
                  placeholder="Enter your password"
                  className="input-field pr-11"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-stone hover:text-ink transition-colors"
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="btn-primary w-full flex items-center justify-center gap-2 py-3 mt-1"
            >
              {loading ? (
                <>
                  <Loader2 size={16} className="animate-spin" />
                  Signing in...
                </>
              ) : (
                "Sign in"
              )}
            </button>
          </form>

          <p className="text-center text-sm text-stone mt-6">
            Don't have an account?{" "}
            <Link to="/register" className="text-sage hover:text-forest font-medium">
              Create one
            </Link>
          </p>

        </div>
      </div>

      {/* Forgot Password Modal */}
      {forgotOpen && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 relative">
            <button
              onClick={() => setForgotOpen(false)}
              className="absolute top-4 right-4 text-stone hover:text-ink transition-colors"
            >
              <X size={20} />
            </button>
            <h3 className="text-ink text-xl mb-2" style={{ fontFamily: "Georgia, serif" }}>
              Reset password
            </h3>
            <p className="text-stone text-sm mb-5">
              Enter your email address and we'll send you a link to reset your password.
            </p>
            {!resetSent ? (
              <form onSubmit={handleResetRequest}>
                <input
                  type="email"
                  value={resetEmail}
                  onChange={(e) => setResetEmail(e.target.value)}
                  placeholder="you@university.edu"
                  className="input-field w-full mb-4"
                  required
                />
                <button
                  type="submit"
                  disabled={resetSending}
                  className="btn-primary w-full flex items-center justify-center gap-2 py-2.5"
                >
                  {resetSending ? (
                    <>
                      <Loader2 size={16} className="animate-spin" />
                      Sending...
                    </>
                  ) : (
                    "Send reset link"
                  )}
                </button>
              </form>
            ) : (
              <div className="text-center py-4">
                <div className="w-12 h-12 rounded-full bg-foam flex items-center justify-center mx-auto mb-3">
                  <svg className="w-6 h-6 text-forest" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                  </svg>
                </div>
                <p className="text-ink font-medium">Check your inbox</p>
                <p className="text-stone text-sm mt-1">We sent a reset link to <strong>{resetEmail}</strong></p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}