import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import OperationDialog, { useOperationDialog } from './OperationDialog.jsx'
import { request } from './api.js'
import App from './App.jsx'
import Login from './components/Login.jsx'
import './style.css'

class AppErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    console.error('前端运行错误', error, info)
  }

  render() {
    if (this.state.error) {
      return <main className="fatal-error" role="alert">
        <h1>页面遇到问题</h1>
        <OperationDialog title="页面遇到问题" message="请刷新页面后重试。已保存的对话仍可在历史中打开。"
          confirmLabel="刷新页面" onClose={() => window.location.reload()} />
      </main>
    }
    return this.props.children
  }
}

function Root() {
  const [user, setUser] = useState(null)
  const [checked, setChecked] = useState(false)
  const [ask, dialog] = useOperationDialog()
  const notify = message => ask({ message })
  useEffect(() => {
    request('/auth/me', { cache: 'no-store' }).then(setUser).catch(reason => {
      if (reason.status !== 401) notify(reason.message)
    }).finally(() => setChecked(true))
  }, [])
  return <>
    {!checked ? <div className="loading">正在加载…</div> : user
      ? <App user={user} onLogout={() => setUser(null)} ask={ask} notify={notify} />
      : <Login onLogin={setUser} notify={notify} />}
    {dialog}
  </>
}

createRoot(document.getElementById('root')).render(<AppErrorBoundary><Root /></AppErrorBoundary>)
