import React, { useState } from 'react'
import { request } from '../api.js'

function Login({ onLogin, notify }) {
  const [registering, setRegistering] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [passwordConfirm, setPasswordConfirm] = useState('')

  async function submit(event) {
    event.preventDefault()
    if (registering && password !== passwordConfirm) {
      notify('两次输入的密码不一致。')
      return
    }
    try {
      const user = await request(registering ? '/auth/register' : '/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password, ...(registering ? { password_confirm: passwordConfirm } : {}) }),
      })
      try {
        await request('/auth/me', { cache: 'no-store' })
      } catch (reason) {
        if (reason.status !== 401) throw reason
        const prefix = registering ? '账号已创建，但无法保持登录。' : '账号验证已通过，但浏览器未能保持登录。'
        const hint = window.location.protocol === 'http:'
          ? '请允许本站的会话 Cookie，并联系管理员检查此 HTTP 入口的 Cookie 是否设为仅限 HTTPS。'
          : '请允许本站的会话 Cookie，然后使用同一地址重新登录。'
        throw new Error(prefix + hint)
      }
      if (registering) user.registrationNotice = '账号已创建。'
      onLogin(user)
    } catch (reason) {
      notify(reason.message)
    }
  }

  return (
    <main className="auth">
      <div className="auth-brand">
        <img src="/kangshang-logo2.svg" alt="" />
        <h1>康尚<wbr />知识问答助手</h1>
      </div>
      <form onSubmit={submit}>
        <h2>{registering ? '创建账号' : '登录'}</h2>
        <input required minLength={registering ? 3 : undefined} value={username} onChange={event => setUsername(event.target.value)}
          placeholder={registering ? '用户名，至少 3 个字符' : '用户名'} autoComplete="username" />
        <input required minLength={registering ? 8 : undefined} value={password} onChange={event => setPassword(event.target.value)}
          placeholder={registering ? '密码，至少 8 个字符' : '密码'} type="password" autoComplete={registering ? 'new-password' : 'current-password'} />
        {registering && <input required minLength="8" value={passwordConfirm} onChange={event => setPasswordConfirm(event.target.value)}
          placeholder="再次输入密码" type="password" autoComplete="new-password" />}
        <button>{registering ? '注册' : '登录'}</button>
        <button type="button" className="auth-switch" onClick={() => setRegistering(!registering)}>
          {registering ? '已有账号，返回登录' : '创建新用户'}
        </button>
        {!registering && <p className="muted">忘记密码请联系管理员重置。</p>}
      </form>
    </main>
  )
}

export default Login
