import { useState, useEffect } from "react"
import api from "../utils/api"
import { API_ROUTES } from "../utils/constants"
import { Save, Loader2 } from "lucide-react"
import toast from "react-hot-toast"

export default function SystemSettings() {
  const [saving, setSaving] = useState(false)
  const [settings, setSettings] = useState({
    blockThreshold:    85,
    warningThreshold:  60,
    blockedMessage:    "This query has been identified as an academic misuse attempt. I can help you understand concepts instead.",
    warningMessage:    "This query appears borderline. I want to ensure I'm helping you learn, not just giving answers.",
    allowedMessage:    "This is a valid learning query. I'm happy to help!",
    maxQueriesPerDay:  100,
    sessionTimeout:    30,
    modelName:         "DistilBERT intent ensemble + Qwen LoRA tutor",
  })

  useEffect(() => {
    api.get(API_ROUTES.SETTINGS)
      .then((r) => { if (r.data && Object.keys(r.data).length) setSettings((prev) => ({ ...prev, ...r.data })) })
      .catch(() => {})
  }, [])

  function handleChange(key, value) {
    setSettings((prev) => ({ ...prev, [key]: value }))
  }

  async function handleSave() {
    setSaving(true)
    try {
      await api.put(API_ROUTES.SETTINGS, settings)
      toast.success("Settings saved successfully")
    } catch (err) {
      toast.error(err.response?.data?.detail || "Could not save settings")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="max-w-2xl mx-auto">

      <div className="mb-6">
        <h2 className="text-ink mb-1" style={{ fontFamily: "Georgia, serif" }}>System Settings</h2>
        <p className="text-stone text-sm">Configure classification thresholds and system behaviour</p>
      </div>

      <div className="flex flex-col gap-5">

        <div className="bg-white border border-stone/40 rounded-xl p-6">
          <p className="text-sm font-medium text-ink mb-4" style={{ fontFamily: "Georgia, serif" }}>
            Classification thresholds
          </p>
          <div className="flex flex-col gap-5">

            <div>
              <div className="flex justify-between mb-2">
                <label className="text-xs font-medium text-ink uppercase tracking-wide">
                  Block threshold
                </label>
                <span className="text-xs font-medium text-terra">{settings.blockThreshold}%</span>
              </div>
              <input
                type="range" min={50} max={99}
                value={settings.blockThreshold}
                onChange={(e) => handleChange("blockThreshold", Number(e.target.value))}
                className="w-full accent-terra"
              />
              <p className="text-xs text-stone mt-1">
                Queries above this confidence are blocked automatically
              </p>
            </div>

            <div>
              <div className="flex justify-between mb-2">
                <label className="text-xs font-medium text-ink uppercase tracking-wide">
                  Warning threshold
                </label>
                <span className="text-xs font-medium text-copper">{settings.warningThreshold}%</span>
              </div>
              <input
                type="range" min={30} max={84}
                value={settings.warningThreshold}
                onChange={(e) => handleChange("warningThreshold", Number(e.target.value))}
                className="w-full accent-copper"
              />
              <p className="text-xs text-stone mt-1">
                Queries between warning and block threshold show a caution message
              </p>
            </div>

          </div>
        </div>

        <div className="bg-white border border-stone/40 rounded-xl p-6">
          <p className="text-sm font-medium text-ink mb-4" style={{ fontFamily: "Georgia, serif" }}>
            Response messages
          </p>
          <div className="flex flex-col gap-4">
            {[
              { key: "blockedMessage", label: "Blocked response"  },
              { key: "warningMessage", label: "Warning response"  },
              { key: "allowedMessage", label: "Allowed response"  },
            ].map(({ key, label }) => (
              <div key={key}>
                <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                  {label}
                </label>
                <textarea
                  rows={2}
                  value={settings[key]}
                  onChange={(e) => handleChange(key, e.target.value)}
                  className="input-field resize-none"
                />
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white border border-stone/40 rounded-xl p-6">
          <p className="text-sm font-medium text-ink mb-4" style={{ fontFamily: "Georgia, serif" }}>
            System limits
          </p>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                Max queries / day
              </label>
              <input
                type="number"
                value={settings.maxQueriesPerDay}
                onChange={(e) => handleChange("maxQueriesPerDay", Number(e.target.value))}
                className="input-field"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-ink mb-1.5 uppercase tracking-wide">
                Session timeout (min)
              </label>
              <input
                type="number"
                value={settings.sessionTimeout}
                onChange={(e) => handleChange("sessionTimeout", Number(e.target.value))}
                className="input-field"
              />
            </div>
          </div>
        </div>

        <div className="bg-white border border-stone/40 rounded-xl p-6">
          <p className="text-sm font-medium text-ink mb-4" style={{ fontFamily: "Georgia, serif" }}>
            Model info
          </p>
          <input
            type="text"
            value={settings.modelName}
            onChange={(e) => handleChange("modelName", e.target.value)}
            className="input-field"
          />
          <p className="text-xs text-stone mt-2">Current classification model in use</p>
        </div>

        <button
          onClick={handleSave}
          disabled={saving}
          className="btn-primary flex items-center justify-center gap-2 py-3"
        >
          {saving ? (
            <>
              <Loader2 size={15} className="animate-spin" />
              Saving...
            </>
          ) : (
            <>
              <Save size={15} />
              Save settings
            </>
          )}
        </button>

      </div>
    </div>
  )
}