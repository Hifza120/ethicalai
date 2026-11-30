import axios from "axios"
import useAuthStore from "../store/authStore"

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || "http://localhost:8000",
  timeout: 180000, // the local model can be slow, especially on CPU
})

api.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    // expired / invalid token -> log out (but not for the login call itself)
    if (err.response?.status === 401 && !err.config?.url?.includes("/auth/")) {
      useAuthStore.getState().logout()
      window.location.href = "/login"
    }
    return Promise.reject(err)
  }
)

export default api
