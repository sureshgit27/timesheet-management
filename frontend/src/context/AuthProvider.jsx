import { useEffect, useMemo, useSyncExternalStore } from 'react'
import { AuthContext } from './authContext'
import { sessionManager } from '../services/api'
import { listenForSessionChanges } from '../services/browserSession'

export default function AuthProvider({ children, manager = sessionManager }) {
  const state = useSyncExternalStore(manager.subscribe, manager.getSnapshot, manager.getSnapshot)
  useEffect(() => {
    void manager.restore()
    return listenForSessionChanges(manager.externalChange)
  }, [manager])
  const value = useMemo(() => ({
    status: state.status,
    user: state.user,
    notice: state.notice,
    login: manager.login,
    register: manager.register,
    logout: manager.logout,
    restore: manager.restore,
    abandonSession: manager.abandonSession,
    accountChanged: manager.accountChanged,
    updateUser: manager.updateUser,
  }), [state.status, state.user, state.notice, manager])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
