import { create } from 'zustand'
import { showDeviceNotification } from './lib/notify.js'

export const useAppStore = create((set) => ({
  sidebarCollapsed: false,
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  
  commandPaletteOpen: false,
  openCommandPalette: () => set({ commandPaletteOpen: true }),
  closeCommandPalette: () => set({ commandPaletteOpen: false }),
  
  notifications: [],
  addNotification: (n) => {
    set((s) => ({ notifications: [n, ...s.notifications].slice(0, 20) }))
    // Surface as an OS notification only when the tab is backgrounded and the
    // user has opted in. Local only — no remote push backend involved.
    try {
      if (typeof document !== 'undefined' && document.hidden) {
        showDeviceNotification(n.title || 'OrQuanta', { body: n.message || n.body || '' })
      }
    } catch {}
  },
  clearNotifications: () => set({ notifications: [] }),
}))

export const useMetricsStore = create((set) => ({
  health: null,
  gpuMetrics: null,
  costData: null,
  agentStates: {},
  
  setHealth: (health) => set({ health }),
  setGpuMetrics: (gpuMetrics) => set({ gpuMetrics }),
  setCostData: (costData) => set({ costData }),
  setAgentState: (agentId, state) => set((s) => ({
    agentStates: { ...s.agentStates, [agentId]: state }
  })),
}))
