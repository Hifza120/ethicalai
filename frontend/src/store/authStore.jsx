import { create } from "zustand"
import { persist } from "zustand/middleware"

// persist = the login survives a page refresh (stored in localStorage)
const useAuthStore = create(
  persist(
    (set) => ({
      user: null,
      token: null,
      role: null,
      isAuthenticated: false,

      login: (userData, token) => set({
        user: userData,
        token: token,
        role: userData.role,
        isAuthenticated: true,
      }),

      logout: () => set({
        user: null,
        token: null,
        role: null,
        isAuthenticated: false,
      }),

      updateUser: (userData) => set((state) => ({
        user: { ...state.user, ...userData },
      })),
    }),
    { name: "ethicalai-auth" }
  )
)

export default useAuthStore
