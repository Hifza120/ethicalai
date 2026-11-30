import { useState } from "react"
import { useNavigate, Link } from "react-router-dom"
import { Eye, EyeOff, Loader2, Mail, ArrowRight } from "lucide-react"
import toast from "react-hot-toast"
import { ROLES, API_ROUTES } from "../utils/constants"
import api from "../utils/api"
import LogoAnimated from "../components/shared/LogoAnimated"

export default function Register() {
  const navigate = useNavigate()

  const [form, setForm] = useState({
    name:     "",
    email:    "",
    password: "",
    confirm:  "",
    role:     ROLES.STUDENT,
    educatorCode: "",
  })
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading]           = useState(false)
  const [submitted, setSubmitted]       = useState(false)

  function handleChange(e) {
    setForm({ ...form, [e.target.name]: e.target.value })
  }

  async function handleSubmit(e) {
    e.preventDefault()
    if (!form.name || !form.email || !form.password || !form.confirm) {
      toast.error("Please fill in all fields")
      return
    }
    if (form.password !== form.confirm) {
      toast.error("Passwords do not match")
      return
    }
    if (form.password.length < 8) {
      toast.error("Password must be at least 8 characters")
      return
    }
    setLoading(true)
    try {
      await api.post(API_ROUTES.REGISTER, {
        name: form.name,
        email: form.email,
        password: form.password,
        role: form.role,
        educator_code: form.educatorCode || null,
      })
      setSubmitted(true)
    } catch (err) {
      toast.error(err.response?.data?.detail || "Registration failed. Try again.")
    } finally {
      setLoading(false)
    }
  }

  // ── Confirmation screen ──────────────────────────────────────────────
  if (submitted) {
    return (
      <div className="min-h-screen bg-parchment flex items-center justify-center p-6">
        <div className="w-full max-w-md">

          <div className="flex flex-col items-center mb-10">
            <LogoAnimated size={64} />
            <h1 className="text-forest text-2xl mt-4" style={{ fontFamily: "Georgia, serif" }}>
              Ethical AI
            </h1>
          </div>

          <div className="bg-white rounded-2xl border border-stone/30 shadow-sm p-8 text-center">

            {/* Icon */}
            <div className="w-16 h-16 rounded-2xl bg-foam border border-sage/20 flex items-center justify-center mx-auto mb-5">
              <Mail size={28} className="text-forest" />
            </div>

            <h2 className="text-ink text-xl mb-2" style={{ fontFamily: "Georgia, serif" }}>
              Account created
            </h2>

            <p className="text-stone text-sm leading-relaxed mb-2">
              Your account has been created for
            </p>
            <p className="text-forest text-sm font-semibold mb-5">
              {form.email}
            </p>

            <div className="bg-parchment border border-stone/30 rounded-xl px-5 py-4 text-left mb-6">
              <p className="text-xs text-stone leading-relaxed">
You can now sign in with this email address and the password you just chose.              </p>
            </div>

            <button
              onClick={() => navigate("/login")}
              className="btn-primary w-full flex items-center justify-center gap-2 py-3"
            >
              Go to Login
              <ArrowRight size={15} />
            </button>

            <p className="text-xs text-stone mt-5">
              Wrong email or role?{" "}
              <button
                onClick={() => { setSubmitted(false) }}
                className="text-sage hover:text-forest font-medium"
              >
                Register again
              </button>
            </p>

          </div>
        </div>
      </div>
    )
  }

  // ── Registration form ────────────────────────────────────────────────
  return (
    <div className="min-h-screen bg-parchment flex items-center justify-center p-6">
      <div className="w-full max-w-md">

        <div className="flex flex-col items-center mb-10">
          <LogoAnimated size={64} />
          <h1 className="text-forest text-2xl mt-4" style={{ fontFamily: "Georgia, serif" }}>
            Ethical AI
          </h1>
          <p className="text-stone text-sm mt-1">Create your account</p>
        </div>

        <div className="bg-white rounded-2xl border border-stone/30 shadow-sm p-8">

          <div className="mb-6">
            <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>Get started</h2>
            <p className="text-stone text-sm">Fill in your details to create an account</p>
          </div>

          <div className="flex rounded-xl border border-stone/40 overflow-hidden mb-6 bg-parchment">
            {[ROLES.STUDENT, ROLES.EDUCATOR].map((role) => (
              <button
                key={role}
                onClick={() => setForm({ ...form, role })}
                className={`flex-1 py-2.5 text-sm font-medium capitalize transition-colors duration-200
                  ${form.role === role ? "bg-forest text-foam" : "text-stone hover:text-ink"}`}
              >
                {role}
              </button>
            ))}
          </div>

          <form onSubmit={handleSubmit} className="flex flex-col gap-5">

            {form.role === ROLES.EDUCATOR && (
              <div>
                <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                  Educator access code
                </label>
                <input
                  type="text"
                  name="educatorCode"
                  value={form.educatorCode}
                  onChange={handleChange}
                  placeholder="Ask your administrator for this code"
                  className="input-field"
                />
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                Full name
              </label>
              <input
                type="text"
                name="name"
                value={form.name}
                onChange={handleChange}
                placeholder="Your full name"
                className="input-field"
              />
            </div>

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
              <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                Password
              </label>
              <div className="relative">
                <input
                  type={showPassword ? "text" : "password"}
                  name="password"
                  value={form.password}
                  onChange={handleChange}
                  placeholder="Minimum 8 characters"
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

            <div>
              <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                Confirm password
              </label>
              <input
                type="password"
                name="confirm"
                value={form.confirm}
                onChange={handleChange}
                placeholder="Re-enter your password"
                className="input-field"
              />
              {form.confirm && form.password !== form.confirm && (
                <p className="text-terra text-xs mt-1.5">Passwords do not match</p>
              )}
              {form.confirm && form.password === form.confirm && form.confirm.length > 0 && (
                <p className="text-sage text-xs mt-1.5">Passwords match</p>
              )}
            </div>

            <button
              type="submit"
              disabled={loading}
              className="btn-primary w-full flex items-center justify-center gap-2 py-3 mt-1"
            >
              {loading ? (
                <>
                  <Loader2 size={16} className="animate-spin" />
                  Creating account...
                </>
              ) : (
                "Create account"
              )}
            </button>

          </form>

          <p className="text-center text-sm text-stone mt-6">
            Already have an account?{" "}
            <Link to="/login" className="text-sage hover:text-forest font-medium">
              Sign in
            </Link>
          </p>

        </div>
      </div>
    </div>
  )
}