import React, { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Database, HelpCircle, LogOut, MessageSquare, PanelLeft, Pencil, Plus,
  RefreshCw, Send, Settings, SlidersHorizontal, Trash2, Users, X,
} from 'lucide-react'
import OperationDialog, { useOperationDialog } from './OperationDialog.jsx'
import './style.css'

const displayConversationName = name => name.replace(/^Untitled(?= - |$)/, '未命名对话')
const reasoningLabels = { simple: '简单问答', complex: '多步推理', react: '边推理边执行', rewoo: '先规划再执行' }
const reasoningLabel = id => reasoningLabels[id.toLowerCase()] || '其他推理方式'
const connectionMessage = '无法连接知识问答服务。请确认使用管理员提供的局域网地址，并检查服务是否已启动。'
const unexpectedResponse = '服务返回了非预期内容，请检查访问地址和接口代理。'
function indexingError(detail) {
  if (typeof detail === 'string' && /libmagic/i.test(detail)) return '当前服务器缺少该格式解析所需的 libmagic。'
  return localizedError(detail, '索引建立失败，请联系管理员查看服务日志。')
}

function localizedError(detail, fallback) {
  if (typeof detail !== 'string') return fallback
  if (/rate limit|\b429\b/i.test(detail)) return '模型服务请求过多，请稍后重试。'
  return /^[\u3400-\u9fff]/.test(detail.trim()) ? detail : fallback
}

function responseError(status, detail) {
  const fallback = {
    401: '登录会话已失效，请重新登录。',
    403: '没有执行此操作的权限。',
    404: '找不到对应的接口或记录，请确认访问的是新版服务。',
    413: '文件超过服务允许的上传大小。',
    422: '输入内容格式不正确。',
    429: '请求过于频繁，请稍后重试。',
    502: '服务暂时不可达，请联系管理员检查后端服务。',
    503: '服务暂时不可用，请稍后重试。',
    504: '等待服务响应超时，请稍后重试。',
  }[status] || '请求失败，请稍后重试。'
  return Object.assign(new Error(localizedError(detail, fallback)), { status })
}

async function apiFetch(path, options) {
  try {
    return await fetch(`/api/v1${path}`, { ...options, credentials: 'same-origin' })
  } catch {
    throw new Error(connectionMessage)
  }
}

const Markdown = lazy(() => import('./Markdown.jsx'))

const request = async (path, options = {}) => {
  const response = await apiFetch(path, options)
  if (response.status === 204) return
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const fields = { username: '用户名', password: '密码', password_confirm: '确认密码', current_password: '当前密码', name: '名称', model: '模型标识' }
    const detail = Array.isArray(data?.detail)
      ? data.detail.map(item => {
        const field = fields[item.loc?.at(-1)] || '输入内容'
        if (item.type === 'string_too_short') return field + '长度不足。'
        if (item.type === 'string_too_long') return field + '长度过长。'
        if (item.type === 'missing') return '请填写' + field + '。'
        return field + '格式不正确。'
      }).join('')
      : data?.detail
    throw responseError(response.status, detail)
  }
  if (data === null) throw new Error(unexpectedResponse)
  return data
}

const uploadRequest = (path, body, onProgress) => new Promise((resolve, reject) => {
  const xhr = new XMLHttpRequest()
  xhr.open('POST', `/api/v1${path}`)
  xhr.upload.onprogress = event => {
    if (event.lengthComputable) onProgress(Math.round(event.loaded * 100 / event.total))
  }
  xhr.onerror = () => reject(new Error('网络错误，文件上传中断。'))
  xhr.onload = () => {
    let data
    try { data = JSON.parse(xhr.responseText) } catch {
      reject(xhr.status >= 400 ? responseError(xhr.status) : new Error(unexpectedResponse))
      return
    }
    if (xhr.status < 200 || xhr.status >= 300) reject(responseError(xhr.status, data?.detail))
    else resolve(data)
  }
  xhr.send(body)
})

async function streamRequest(path, options, onEvent) {
  const response = await apiFetch(path, options)
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw responseError(response.status, data?.detail)
  }
  if (!response.headers.get('content-type')?.includes('text/event-stream')) throw new Error(unexpectedResponse)
  if (!response.body) throw new Error('浏览器不支持流式响应。')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let completed = false
  while (true) {
    const { value, done } = await reader.read().catch(() => {
      throw new Error('回答传输中断，请检查网络后重试。')
    })
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done })
    const blocks = buffer.split(/\r?\n\r?\n/)
    buffer = blocks.pop() || ''
    for (const block of blocks) {
      const event = block.match(/^event:\s*(.+)$/m)?.[1]
      const data = block.match(/^data:\s*(.*)$/m)?.[1]
      if (event && data !== undefined) {
        let payload
        try { payload = JSON.parse(data) } catch { throw new Error(unexpectedResponse) }
        if (event === 'done' || event === 'error') completed = true
        onEvent(event, payload)
      }
    }
    if (done) break
  }
  if (!completed) throw new Error('回答传输中断，请检查网络后重试。')
}

function EvidenceCard({ evidence, indexId }) {
  const start = evidence.highlight_start
  const end = evidence.highlight_end
  const excerpt = evidence.excerpt || ''
  const highlightTerm = start !== null && start !== undefined && end > start
    ? excerpt.slice(start, end)
    : undefined
  const mathExcerpt = excerpt.replace(
    /\\\$(?=\\(?:mathrm|text|frac|sqrt|times|circ|leq|geq|pm|cdot|alpha|beta))/g,
    '$',
  )
  return <details className="evidence-card">
    <summary><span>{evidence.source}</span><span className="evidence-meta">{evidence.page && `第 ${evidence.page} 页`}{typeof evidence.score === 'number' && `　相关度 ${evidence.score.toFixed(2)}`}</span></summary>
    <blockquote className="evidence-markdown"><Markdown highlightTerm={highlightTerm}>{mathExcerpt}</Markdown></blockquote>
    {evidence.file_id && <a href={`/api/v1/indexes/${indexId}/files/${evidence.file_id}/download`} target="_blank" rel="noreferrer">查看来源文件</a>}
  </details>
}

const defaultPreferences = {
  retrieval_mode: 'hybrid', num_retrieval: 10, mmr: false, prioritize_table: false,
  use_reranking: false, use_llm_reranking: false, reranking_llm: '',
  language: 'zh', reasoning: 'simple', max_context_length: 32000,
  history_turns: 5, citation: 'highlight', mindmap: false,
  chat_model: '', embedding_model: '', reranking_model: '',
}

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
      <img src="/kangshang-logo2.svg" alt="康尚" />
      <h1>康尚知识问答助手</h1>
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

const sections = [
  { id: 'chat', label: '问答', Icon: MessageSquare },
  { id: 'knowledge', label: '知识库', Icon: Database },
  { id: 'users', label: '用户管理', Icon: Users },
  { id: 'settings', label: '设置', Icon: Settings },
  { id: 'help', label: '帮助', Icon: HelpCircle },
]

function pageFromLocation(admin) {
  const path = window.location.pathname.replace(/^\/|\/$/g, '')
  return sections.some(({ id }) => id === path && (admin || id !== 'users')) ? path : 'chat'
}

function followUpQuestions({ text, evidence }) {
  const questions = []
  if (/(重量|质量|\bkg\b)/i.test(text)) questions.push('把上文提到的重量换算成磅。')
  if (/(尺寸|规格|参数|型号|\bmm\b)/i.test(text)) questions.push('把上文提到的型号和参数整理成表格。')
  if (evidence?.length) questions.push('刚才的结论在资料中对应哪些段落？')
  questions.push('把上一个回答归纳成三个要点。', '这个问题还有哪些信息需要确认？')
  return questions.slice(0, 3)
}

function App({ user, onLogout, ask, notify }) {
  const [page, setPage] = useState(() => pageFromLocation(user.admin))
  const [supportedTypes, setSupportedTypes] = useState([])
  const [sending, setSending] = useState(false)
  const [mobilePanel, setMobilePanel] = useState(null)
  const [collapsed, setCollapsed] = useState(false)
  const [leftWidth, setLeftWidth] = useState(250)
  const [rightWidth, setRightWidth] = useState(300)
  const [resizeSide, setResizeSide] = useState(null)
  const [conversations, setConversations] = useState([])
  const [activeId, setActiveId] = useState(null)
  const [messages, setMessages] = useState([])
  const [question, setQuestion] = useState('')
  const [documents, setDocuments] = useState([])
  const [indexId, setIndexId] = useState(null)
  const [selectedIds, setSelectedIds] = useState([])
  const [models, setModels] = useState({ chat_models: [], reasoning_modes: [] })
  const [model, setModel] = useState('')
  const [reasoning, setReasoning] = useState('simple')
  const [visibility, setVisibility] = useState('private')
  const [scope, setScope] = useState('select')
  const [preferences, setPreferences] = useState(defaultPreferences)
  const [settingsTab, setSettingsTab] = useState('user')
  const [modelKind, setModelKind] = useState('chat')
  const [modelForm, setModelForm] = useState({ name: '', model: '', base_url: '', api_key: '', is_default: false })
  const [uploadProgress, setUploadProgress] = useState(null)
  const [passwordForm, setPasswordForm] = useState({ current_password: '', password: '', password_confirm: '' })
  const [retentionDays, setRetentionDays] = useState(0)
  const [users, setUsers] = useState([])
  const messagesEndRef = useRef(null)

  async function refreshDocuments(targetIndex = indexId) {
    if (targetIndex == null) return
    const list = await request(`/indexes/${targetIndex}/files`)
    setDocuments(list)
    setSelectedIds(current => {
      if (!current.length) return list.map(file => file.id)
      const previousIds = new Set(documents.map(file => file.id))
      const availableIds = new Set(list.map(file => file.id))
      const newlyAdded = list.filter(file => !previousIds.has(file.id)).map(file => file.id)
      return [...current.filter(id => availableIds.has(id)), ...newlyAdded]
    })
  }

  useEffect(() => {
    if (user.registrationNotice) notify(user.registrationNotice)
    request('/models').then(data => {
      setModels(data)
      setModel(data.default_chat_model || data.chat_models?.[0]?.id || '')
    }).catch(reason => notify(reason.message))
    request('/conversations').then(setConversations).catch(reason => notify(reason.message))
    request('/preferences').then(data => {
      setPreferences({ ...defaultPreferences, ...data })
      if (data.chat_model) setModel(data.chat_model)
      if (data.reasoning) setReasoning(data.reasoning)
    }).catch(reason => notify(reason.message))
    if (user.admin) request('/admin/settings').then(data => setRetentionDays(data.retention_days)).catch(reason => notify(`读取数据保留设置失败：${reason.message}`))
    request('/indexes').then(indexes => {
      const primary = indexes[0]
      if (!primary) return
      setIndexId(primary.id)
      setSupportedTypes(primary.supported_file_types || [])
      return refreshDocuments(primary.id)
    }).catch(reason => notify(reason.message))
  }, [])

  useEffect(() => {
    const syncPage = () => {
      setPage(pageFromLocation(user.admin))
      setMobilePanel(null)
    }
    window.addEventListener('popstate', syncPage)
    return () => window.removeEventListener('popstate', syncPage)
  }, [user.admin])

  function navigate(nextPage) {
    const path = '/' + nextPage
    if (window.location.pathname !== path) window.history.pushState(null, '', path)
    setPage(nextPage)
    setMobilePanel(null)
  }

  async function createConversation() {
    const conversation = await request('/conversations', { method: 'POST' })
    setConversations(current => [conversation, ...current])
    setActiveId(conversation.id)
    setMessages([])
    return conversation.id
  }

  async function openConversation(conversation) {
    setActiveId(conversation.id)
    try {
      const full = await request(`/conversations/${conversation.id}`)
      const evidenceHistory = full.retrieval_messages || []
      setMessages((full.messages || []).flatMap(([userText, assistantText], index) => [
        { role: 'user', text: userText },
        {
          role: 'assistant',
          text: assistantText,
          evidence: Array.isArray(evidenceHistory[index]) ? evidenceHistory[index] : [],
        },
      ]))
    } catch (reason) {
      notify(reason.message)
    }
  }

  async function renameConversation(conversation) {
    const name = await ask({ title: '重命名对话', initialValue: displayConversationName(conversation.name) })
    if (!name?.trim() || name.trim() === displayConversationName(conversation.name)) return
    try {
      const updated = await request(`/conversations/${conversation.id}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim() }),
      })
      setConversations(current => current.map(item => item.id === updated.id ? updated : item))
      notify('对话名称已更新。')
    } catch (reason) { notify(reason.message) }
  }

  async function deleteConversation(conversation) {
    if (!(await ask({ title: '删除对话', message: `确定删除“${displayConversationName(conversation.name)}”？`, cancelable: true, confirmLabel: '删除' }))) return
    try {
      await request(`/conversations/${conversation.id}`, { method: 'DELETE' })
      setConversations(current => current.filter(item => item.id !== conversation.id))
      if (activeId === conversation.id) { setActiveId(null); setMessages([]) }
      notify('对话已删除。')
    } catch (reason) { notify(reason.message) }
  }

  const setPreference = (key, value) => setPreferences(current => ({ ...current, [key]: value }))

  async function sendQuestion(text = question) {
    const submitted = text.trim()
    if (!submitted || sending) return
    setSending(true)
    let conversationId = activeId
    if (!conversationId) {
      try { conversationId = await createConversation() } catch (reason) {
        setSending(false)
        notify(reason.message)
        return
      }
    }
    setQuestion('')
    setMessages(current => [...current, { role: 'user', text: submitted }, { role: 'assistant', text: '', pending: true }])
    try {
      await streamRequest(`/conversations/${conversationId}/chat/advanced`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: submitted, model, reasoning,
          filters: {
            scope, file_ids: selectedIds, ...preferences,
            answer_language: preferences.language,
            citation: preferences.citation,
            mindmap: preferences.mindmap,
            reranking_model: preferences.reranking_model,
          },
        }),
      }, (event, data) => {
        if (event === 'token') {
          setMessages(current => {
            const next = [...current]
            const last = next[next.length - 1]
            if (last?.role === 'assistant') next[next.length - 1] = { ...last, text: last.text + data }
            return next
          })
        } else if (event === 'evidence') {
          setMessages(current => {
            const next = [...current]
            const last = next[next.length - 1]
            if (last?.role === 'assistant') next[next.length - 1] = { ...last, evidence: data }
            return next
          })
        } else if (event === 'error') {
          notify(localizedError(data, '回答生成失败，请稍后重试。'))
          setMessages(current => {
            const next = [...current]
            const last = next[next.length - 1]
            if (last?.role === 'assistant') next[next.length - 1] = { ...last, pending: false, failed: true, text: last.text || '回答生成失败。' }
            return next
          })
        } else if (event === 'done') {
          setMessages(current => {
            const next = [...current]
            const last = next[next.length - 1]
            if (last?.role === 'assistant') next[next.length - 1] = { ...last, pending: false, text: data.message || last.text }
            return next
          })
        }
      })
      const updated = await request('/conversations')
      setConversations(updated)
    } catch (reason) {
      setMessages(current => {
        const next = [...current]
        const last = next[next.length - 1]
        if (last?.role === 'assistant') next[next.length - 1] = { ...last, pending: false, failed: true, text: last.text || '回答生成失败。' }
        return next
      })
      notify(reason.message)
    } finally {
      setSending(false)
    }
  }

  async function uploadDocument(event) {
    const selectedFiles = Array.from(event.target.files || [])
    if (!selectedFiles.length) return
    if (indexId == null) {
      event.target.value = ''
      notify('知识库尚未加载，请稍后重试。')
      return
    }
    const files = selectedFiles
    setUploadProgress({ stage: 'uploading', percent: 0, files: files.map(file => ({ name: file.name, status: 'uploading' })) })
    const body = new FormData()
    files.forEach(file => body.append('uploads', file))
    try {
      const job = await uploadRequest(`/indexes/${indexId}/files/batch?visibility=${visibility}`, body, percent => {
        setUploadProgress(current => current ? { ...current, stage: 'uploading', percent: Math.min(60, Math.round(percent * 0.6)) } : current)
      })
      setUploadProgress(current => current ? { ...current, stage: 'indexing', percent: 65, jobId: job.id } : current)
      let result
      do {
        await new Promise(resolve => setTimeout(resolve, 1000))
        result = await request(`/indexes/${indexId}/jobs/${job.id}`)
        setUploadProgress(current => current ? {
          ...current,
          stage: result.status === 'complete' ? 'complete' : 'indexing',
          percent: result.status === 'complete' ? 100 : 60,
          files: result.files,
        } : current)
      } while (result.status !== 'complete')
      await refreshDocuments()
      const completedIds = result.files.filter(file => file.status === 'complete').map(file => file.id)
      setSelectedIds(current => [...new Set([...current, ...completedIds])])
      const failed = result.files.filter(file => file.status === 'failed')
      const outcome = [`索引完成 ${completedIds.length} 个文件，失败 ${failed.length} 个。`, ...failed.map(file => `${file.name}：${indexingError(file.error)}`)]
      notify(outcome.join('\n'))
    } catch (reason) {
      setUploadProgress(null)
      notify(reason.message)
    } finally {
      event.target.value = ''
    }
  }

  async function changeVisibility(file, nextVisibility) {
    try {
      await request(`/indexes/${indexId}/files/${file.id}/visibility`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ visibility: nextVisibility }),
      })
      await refreshDocuments()
      notify(nextVisibility === 'public' ? '文档已公开。' : '文档已设为私有。')
    } catch (reason) { notify(reason.message) }
  }

  async function renameFile(file) {
    const name = await ask({ title: '重命名文件', message: '请保留文件扩展名。', initialValue: file.name })
    if (!name?.trim() || name.trim() === file.name) return
    try {
      await request(`/indexes/${indexId}/files/${file.id}/name`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim() }),
      })
      await refreshDocuments()
      notify('文件名已更新。')
    } catch (reason) { notify(reason.message) }
  }

  async function deleteFile(file) {
    if (!(await ask({ title: '删除文件', message: `确定删除“${file.name}”及其检索索引？此操作无法撤销。`, cancelable: true, confirmLabel: '删除' }))) return
    try {
      await request(`/indexes/${indexId}/files/${file.id}`, { method: 'DELETE' })
      setSelectedIds(current => current.filter(id => id !== file.id))
      await refreshDocuments()
      notify('文件及其索引已删除。')
    } catch (reason) { notify(reason.message) }
  }

  async function loadUsers() {
    try { setUsers(await request('/auth/users')) } catch (reason) { notify(reason.message) }
  }

  async function savePreferences() {
    try {
      const saved = await request('/preferences', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(preferences),
      })
      setPreferences({ ...defaultPreferences, ...saved })
      notify('设置已保存。')
    } catch (reason) { notify(reason.message) }
  }

  async function addModel(event) {
    event.preventDefault()
    try {
      await request('/models', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...modelForm, kind: modelKind }),
      })
      const updated = await request('/models')
      setModels(updated)
      setModelForm({ name: '', model: '', base_url: '', api_key: '', is_default: false })
      notify('模型已添加并保存到服务器。')
      const saved = await request('/preferences')
      setPreferences({ ...defaultPreferences, ...saved })
    } catch (reason) { notify(reason.message) }
  }

  async function changePassword(event) {
    event.preventDefault()
    if (passwordForm.password !== passwordForm.password_confirm) {
      notify('两次输入的新密码不一致。')
      return
    }
    try {
      await request('/auth/password', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(passwordForm),
      })
      setPasswordForm({ current_password: '', password: '', password_confirm: '' })
      notify('密码已更新。')
    } catch (reason) { notify(reason.message) }
  }

  async function saveRetention(event) {
    event.preventDefault()
    try {
      const saved = await request('/admin/settings', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ retention_days: Number(retentionDays) }),
      })
      setRetentionDays(saved.retention_days)
      notify(saved.retention_days ? `数据保留期已设为 ${saved.retention_days} 天。` : '数据自动过期清理已关闭。')
    } catch (reason) { notify(reason.message) }
  }

  async function resetUserPassword(account) {
    const password = await ask({ title: '重置用户密码', message: `为账号 ${account.username} 设置新密码（至少 8 个字符）。`, password: true })
    if (!password) return
    if (password.length < 8) { notify('密码至少需要 8 个字符。'); return }
    try {
      await request(`/auth/users/${account.id}/password`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password }),
      })
      notify(`账号 ${account.username} 的密码已重置。`)
    } catch (reason) { notify(reason.message) }
  }

  useEffect(() => { if (page === 'users' && user.admin) loadUsers() }, [page, user.admin])
  const visibleSections = user.admin ? sections : sections.filter(section => section.id !== 'users')

  useEffect(() => {
    if (!resizeSide) return undefined
    const resize = event => {
      if (resizeSide === 'left') setLeftWidth(Math.max(190, Math.min(440, event.clientX)))
      if (resizeSide === 'right') setRightWidth(Math.max(240, Math.min(480, window.innerWidth - event.clientX)))
    }
    const finish = () => setResizeSide(null)
    window.addEventListener('pointermove', resize)
    window.addEventListener('pointerup', finish)
    document.body.classList.add('resizing-columns')
    return () => {
      window.removeEventListener('pointermove', resize)
      window.removeEventListener('pointerup', finish)
      document.body.classList.remove('resizing-columns')
    }
  }, [resizeSide])

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' })
  }, [messages])

  useEffect(() => {
    if (!mobilePanel) return
    const closeOnEscape = event => {
      if (event.key === 'Escape') setMobilePanel(null)
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [mobilePanel])

  return (
    <div className={`shell ${resizeSide ? 'is-resizing' : ''}`}>
      <aside id="chat-history" className={`sidebar ${collapsed ? 'collapsed' : ''} ${mobilePanel === 'history' ? 'mobile-open' : ''}`} style={{ width: collapsed ? 58 : leftWidth, flexBasis: collapsed ? 58 : leftWidth }}>
        <div className="brand"><img src="/kangshang-logo2.svg" alt="康尚" /><span>康尚知识问答</span>
          <button className="mobile-panel-close" onClick={() => setMobilePanel(null)} aria-label="关闭对话历史"><X size={20} /></button>
        </div>
        <button className="new" disabled={sending} onClick={() => {
          createConversation().then(() => navigate('chat')).catch(reason => notify(reason.message))
        }}><Plus size={17} /><span>新建对话</span></button>
        <div className="history">
          {conversations.map(conversation => <div className={`history-item ${activeId === conversation.id ? 'selected' : ''}`} key={conversation.id}>
            <button title={displayConversationName(conversation.name)} disabled={sending} onClick={() => {
              navigate('chat')
              openConversation(conversation)
            }}>{displayConversationName(conversation.name)}</button>
            <span><button title="重命名" onClick={() => renameConversation(conversation)}>✎</button><button title="删除" disabled={sending} onClick={() => deleteConversation(conversation)}>×</button></span>
          </div>)}
        </div>
        <button className="collapse" onClick={() => setCollapsed(!collapsed)} aria-label="折叠对话栏"><PanelLeft size={18} /></button>
      </aside>
      {!collapsed && <div className="column-resizer" role="separator" aria-label="调整对话历史宽度" onPointerDown={event => { event.preventDefault(); setResizeSide('left') }} />}

      <section className="main">
        <header className="app-header">
          <button className="mobile-panel-toggle" aria-label="对话历史" aria-controls="chat-history" aria-expanded={mobilePanel === 'history'}
            onClick={() => setMobilePanel(current => current === 'history' ? null : 'history')}><PanelLeft size={20} /></button>
          <b>{visibleSections.find(item => item.id === page)?.label}</b><span className="account-name">{user.username}</span>
          {page === 'chat' && <button className="mobile-panel-toggle" aria-label="检索设置" aria-controls="retrieval-panel" aria-expanded={mobilePanel === 'retrieval'}
            onClick={() => setMobilePanel(current => current === 'retrieval' ? null : 'retrieval')}><SlidersHorizontal size={18} />检索</button>}
          <button onClick={async () => {
          try {
            await request('/auth/logout', { method: 'POST' })
            onLogout()
            notify('已退出登录。')
          } catch (reason) { notify(reason.message) }
        }} aria-label="退出登录"><LogOut size={16} /></button></header>

        {page === 'chat' && <div className="workspace">
          <main className="conversation">
            <div className="messages">
              {!messages.length && <div className="empty"><h2>你好，{user.username}</h2><p>选择知识范围，输入问题开始检索。</p></div>}
              {messages.map((message, index) => <div key={index} className={`bubble ${message.role} ${message.pending ? 'pending' : ''}`}>
                <div className="markdown-content"><Suspense fallback={<div>{message.text}</div>}><Markdown>{message.text || (message.pending ? '正在检索并生成回答…' : '')}</Markdown></Suspense></div>
                {message.pending && <span className="stream-cursor" aria-label="正在生成回答" />}
                {message.evidence?.length > 0 && <div className="evidence-list"><h4>{message.evidence.some(item => item.kind === 'retrieved') ? '检索来源' : '来源 · 引用资料'}</h4>{message.evidence.some(item => item.kind === 'retrieved') && <p className="muted evidence-fallback-note">模型没有精确匹配出引用原文，以下列出本次实际检索并提供给模型的资料片段。</p>}{message.evidence.map((item, itemIndex) => <EvidenceCard key={`${item.file_id || item.source}-${itemIndex}`} evidence={item} indexId={indexId} />)}</div>}
                {index === messages.length - 1 && message.role === 'assistant' && !message.pending && !message.failed && message.text?.trim() && (
                  <div className="follow-ups" aria-label="可继续追问">
                    <h4>可继续追问</h4>
                    <div>{followUpQuestions(message).map(text => <button key={text} disabled={sending} onClick={() => sendQuestion(text)}>{text}</button>)}</div>
                  </div>
                )}
              </div>)}
              <div ref={messagesEndRef} />
            </div>
            <div className="composer">
              <label className="attach" title="选择一个或多个文档"><Plus size={21} /><input type="file" multiple accept={supportedTypes.join(',') || undefined} onChange={uploadDocument} aria-label="添加文档" /></label>
              <textarea value={question} onChange={event => setQuestion(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); sendQuestion() } }} aria-label="输入问题" placeholder="输入你的问题…" />
              <select value={model} onChange={event => setModel(event.target.value)} aria-label="聊天模型">{models.chat_models.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
              <select value={reasoning} onChange={event => setReasoning(event.target.value)} aria-label="推理方式">{models.reasoning_modes.map(item => <option key={item} value={item}>{reasoningLabel(item)}</option>)}</select>
              <button className="send" disabled={sending || !question.trim()} onClick={() => sendQuestion()} aria-label="发送"><Send size={18} /></button>
            </div>
          </main>
          <div className="column-resizer right-resizer" role="separator" aria-label="调整检索面板宽度" onPointerDown={event => { event.preventDefault(); setResizeSide('right') }} />
          <aside id="retrieval-panel" className={`context ${mobilePanel === 'retrieval' ? 'mobile-open' : ''}`} style={{ width: rightWidth, flexBasis: rightWidth }}>
            <div className="context-scroll">
            <div className="context-title">检索与回答
              <button className="mobile-panel-close" onClick={() => setMobilePanel(null)} aria-label="关闭检索设置"><X size={20} /></button>
            </div>
            <details open className="context-section"><summary>检索范围</summary>
              <select value={scope} onChange={event => setScope(event.target.value)}><option value="all">搜索全部可访问文件</option><option value="select">搜索指定文件</option></select>
              <div className="document-list">
                {documents.map(file => <label key={file.id} className="document-option"><input type="checkbox" checked={scope === 'all' || selectedIds.includes(file.id)} disabled={scope === 'all'} onChange={event => setSelectedIds(current => event.target.checked ? [...current, file.id] : current.filter(id => id !== file.id))} /><span title={file.name}>{file.name}</span></label>)}
                {!documents.length && <p className="muted">还没有可检索的文档</p>}
              </div>
            </details>
            <details className="context-section"><summary>更多选项</summary>
              <label>回答语言<select value={preferences.language} onChange={event => setPreference('language', event.target.value)}><option value="zh">中文</option><option value="en">英文</option></select></label>
              <label>引用样式<select value={preferences.citation} onChange={event => setPreference('citation', event.target.value)}><option value="highlight">高亮引用</option><option value="inline">行内引用</option><option value="off">不显示引用</option></select></label>
              <label className="check-option"><input type="checkbox" checked={preferences.mindmap} onChange={event => setPreference('mindmap', event.target.checked)} />生成思维导图</label>
            </details>
            <details className="context-section"><summary>检索模式</summary>
              <label>检索模式<select value={preferences.retrieval_mode} onChange={event => setPreference('retrieval_mode', event.target.value)}><option value="hybrid">混合检索（语义相似度 + 关键词）</option><option value="vector">向量检索（语义相似度）</option><option value="text">全文检索（关键词）</option></select></label>
              <p className="muted retrieval-help">向量检索会比较问题与文档片段的语义向量，因此换一种说法仍可能找到相近内容。全文检索按词语匹配，适合型号、编号和原文短语。混合检索会合并两路结果。重排序会再用相关性模型对候选片段评分并调整顺序。</p>
              <label>检索片段数量<input type="number" min="1" max="50" value={preferences.num_retrieval} onChange={event => setPreference('num_retrieval', Number(event.target.value))} /></label>
              <label className="check-option"><input type="checkbox" checked={preferences.use_reranking} onChange={event => setPreference('use_reranking', event.target.checked)} />启用重排序</label>
              <label>重排模型<select value={preferences.reranking_model} onChange={event => setPreference('reranking_model', event.target.value)}><option value="">默认模型</option>{(models.reranking_models || []).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
            </details>
            <label className="visibility-picker">新上传文件默认权限
              <select value={visibility} onChange={event => setVisibility(event.target.value)}><option value="private">私有</option><option value="public">公开</option></select>
            </label>
            </div>
          </aside>
        </div>}

        {page === 'knowledge' && <div className="page-panel">
          <div className="page-heading"><div><h2>知识库</h2><p>管理文档和跨用户共享范围。</p></div><div className="knowledge-actions"><button className="secondary-button refresh-documents" onClick={() => refreshDocuments().then(() => notify('文档列表已更新。')).catch(reason => notify(reason.message))}><RefreshCw size={16} />刷新列表</button><label className="upload-button"><Plus size={17} />选择多个文件<input type="file" multiple accept={supportedTypes.join(',') || undefined} onChange={uploadDocument} /></label></div></div>
          <section className="upload-formats" aria-label="可选文件格式">
            <strong>可选文件格式</strong>
            {supportedTypes.length ? <ul>{supportedTypes.map(type => <li key={type}>{type}</li>)}</ul>
              : <p className="muted">暂未读取到格式列表。</p>}
            <p className="muted">列表表示上传接口允许的扩展名。解析和索引结果会逐个显示。</p>
            {supportedTypes.includes('.zip') && <p className="muted">ZIP 中受支持的文件会建立索引，检索来源显示为原 ZIP 文件。</p>}
          </section>
          {uploadProgress && <div className="upload-status"><div><strong>{uploadProgress.stage === 'uploading' ? '正在上传文件' : uploadProgress.stage === 'complete' ? '索引任务完成' : '正在建立索引'}</strong><span>{uploadProgress.stage === 'uploading' ? `${uploadProgress.percent}%` : uploadProgress.stage === 'complete' ? '100%' : `${uploadProgress.files.filter(file => file.status === 'complete').length}/${uploadProgress.files.length} 个文件完成`}</span><button aria-label="关闭上传进度" onClick={() => setUploadProgress(null)}>×</button></div><progress max="100" value={uploadProgress.stage === 'indexing' ? undefined : uploadProgress.percent} />{uploadProgress.files.map((file, index) => <p key={`${file.name}-${index}`}>{file.name}　{file.status === 'complete' ? '索引完成' : file.status === 'failed' ? `失败：${indexingError(file.error)}` : file.stage === 'indexing' ? '正在建立索引' : '等待处理'}</p>)}</div>}
          <label className="visibility-picker">新上传文档默认权限<select value={visibility} onChange={event => setVisibility(event.target.value)}><option value="private">私有，仅本人可检索</option><option value="public">公开共享，其他用户可检索</option></select></label>
          <div className="file-table"><div className="file-row file-head"><span>已上传文档</span><span>上传用户</span><span>权限</span><span>操作</span></div>
            {documents.map(file => <div className="file-row" key={file.id}><span className="file-name-cell"><a href={`/api/v1/indexes/${indexId}/files/${file.id}/download`}>{file.name}</a>{!file.file_available && <em className="file-warning">原文件副本丢失</em>}</span><span>{file.owner || (file.owned_by_me ? user.username : '未知用户')}</span><span>{file.owned_by_me ? <select value={file.visibility} onChange={event => changeVisibility(file, event.target.value)}><option value="private">私有，仅本人</option><option value="public">公开共享</option></select> : <em>公开共享</em>}</span><span className="file-actions">{file.owned_by_me && <><button className="file-action rename-action" title="重命名" aria-label={`重命名 ${file.name}`} onClick={() => renameFile(file)}><Pencil size={15} /><span>重命名</span></button><button className="file-action delete-action" title="删除" aria-label={`删除 ${file.name}`} onClick={() => deleteFile(file)}><Trash2 size={15} /><span>删除</span></button></>}</span></div>)}
            {!documents.length && <p className="muted">尚无文档。上传后可在此管理私有或公开范围。</p>}
          </div>
        </div>}

        {page === 'users' && user.admin && <div className="page-panel"><h2>用户管理</h2><p>管理员可以重置其他用户的密码。</p><div className="user-list">{users.map(item => <div className="user-row" key={item.id}><div><strong>{item.username}</strong><span>{item.admin ? '管理员' : '普通用户'}{item.id === user.id ? ' · 当前账号' : ''}</span></div>{item.id !== user.id && <button className="secondary-button" onClick={() => resetUserPassword(item)}>重置密码</button>}</div>)}</div></div>}
        {page === 'settings' && <div className="page-panel settings-panel">
          <div className="page-heading"><div><h2>设置</h2><p>账户、检索、推理和模型配置</p></div><button className="primary-button" onClick={savePreferences}>保存设置</button></div>
          <div className="settings-tabs">{[['user','用户设置'],['retrieval','检索设置'],['reasoning','推理设置'],['models','模型管理'],...(user.admin ? [['retention','数据保留']] : [])].map(([id,label]) => <button key={id} className={settingsTab === id ? 'active' : ''} onClick={() => setSettingsTab(id)}>{label}</button>)}</div>
          {settingsTab === 'user' && <section className="settings-section"><h3>账号信息</h3><div className="settings-row"><span>当前用户</span><strong>{user.username}</strong></div><div className="settings-row"><span>账号权限</span><strong>{user.admin ? '管理员' : '普通用户'}</strong></div>
            <h3>修改密码</h3><form className="settings-form" onSubmit={changePassword}><input required type="password" autoComplete="current-password" placeholder="当前密码" value={passwordForm.current_password} onChange={event => setPasswordForm(current => ({ ...current, current_password: event.target.value }))} /><input required minLength="8" type="password" autoComplete="new-password" placeholder="新密码，至少 8 位" value={passwordForm.password} onChange={event => setPasswordForm(current => ({ ...current, password: event.target.value }))} /><input required minLength="8" type="password" autoComplete="new-password" placeholder="确认新密码" value={passwordForm.password_confirm} onChange={event => setPasswordForm(current => ({ ...current, password_confirm: event.target.value }))} /><button>更新密码</button></form></section>}
          {settingsTab === 'retrieval' && <section className="settings-section"><h3>文件检索</h3>
            <label>默认检索模式<select value={preferences.retrieval_mode} onChange={event => setPreference('retrieval_mode', event.target.value)}><option value="hybrid">混合检索（语义相似度 + 关键词）</option><option value="vector">向量检索（语义相似度）</option><option value="text">全文检索（关键词）</option></select></label>
            <div className="settings-row"><span>当前索引向量模型</span><strong>{models.default_embedding_model_name || models.default_embedding_model || '未配置'}</strong></div>
            <label>每次检索片段数量<input type="number" min="1" max="50" value={preferences.num_retrieval} onChange={event => setPreference('num_retrieval', Number(event.target.value))} /></label>
            <label className="check-option"><input type="checkbox" checked={preferences.mmr} onChange={event => setPreference('mmr', event.target.checked)} />启用多样化检索</label>
            <label className="check-option"><input type="checkbox" checked={preferences.prioritize_table} onChange={event => setPreference('prioritize_table', event.target.checked)} />优先匹配表格</label>
            <label className="check-option"><input type="checkbox" checked={preferences.use_reranking} onChange={event => setPreference('use_reranking', event.target.checked)} />启用重排序</label>
            <label>重排模型<select value={preferences.reranking_model} onChange={event => setPreference('reranking_model', event.target.value)}><option value="">系统默认</option>{(models.reranking_models || []).map(item => <option key={item.id} value={item.id}>{item.name}{item.default ? '（默认）' : ''}</option>)}</select></label>
            <label className="check-option"><input type="checkbox" checked={preferences.use_llm_reranking} onChange={event => setPreference('use_llm_reranking', event.target.checked)} />使用聊天模型评估相关性</label>
            <label>相关性评分模型<select value={preferences.reranking_llm} onChange={event => setPreference('reranking_llm', event.target.value)}><option value="">使用聊天模型</option>{(models.chat_model_details || []).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
          </section>}
          {settingsTab === 'reasoning' && <section className="settings-section"><h3>推理与上下文</h3>
            <label>默认推理方式<select value={preferences.reasoning} onChange={event => { setPreference('reasoning', event.target.value); setReasoning(event.target.value) }}>{models.reasoning_modes.map(item => <option key={item} value={item}>{reasoningLabel(item)}</option>)}</select></label>
            <label>默认聊天模型<select value={preferences.chat_model} onChange={event => { setPreference('chat_model', event.target.value); setModel(event.target.value) }}><option value="">系统默认</option>{(models.chat_model_details || []).map(item => <option key={item.id} value={item.id}>{item.name}{item.default ? '（默认）' : ''}</option>)}</select></label>
            <label>回答语言<select value={preferences.language} onChange={event => setPreference('language', event.target.value)}><option value="zh">中文</option><option value="en">英文</option></select></label>
            <label>最大上下文长度<input type="number" min="256" max="128000" value={preferences.max_context_length} onChange={event => setPreference('max_context_length', Number(event.target.value))} /></label>
            <label>纳入历史对话轮数<input type="number" min="1" max="50" value={preferences.history_turns} onChange={event => setPreference('history_turns', Number(event.target.value))} /></label>
            <label>引用样式<select value={preferences.citation} onChange={event => setPreference('citation', event.target.value)}><option value="highlight">高亮引用</option><option value="inline">行内引用</option><option value="off">不显示引用</option></select></label>
            <label className="check-option"><input type="checkbox" checked={preferences.mindmap} onChange={event => setPreference('mindmap', event.target.checked)} />生成思维导图</label>
          </section>}
          {settingsTab === 'models' && <section className="settings-section"><h3>已配置模型</h3>
            <div className="model-columns">{[['聊天模型', models.chat_model_details || []], ['向量模型', models.embedding_model_details || []], ['重排模型', models.reranking_models || []]].map(([title, entries]) => <div className="model-list" key={title}><h4>{title}</h4>{entries.map(item => <div className="model-entry" key={item.id}><span>{item.name}</span>{item.default && <em>默认</em>}</div>)}{!entries.length && <p className="muted">尚未配置</p>}</div>)}</div>
            {user.admin ? <><h3>添加模型</h3><form className="settings-form model-form" onSubmit={addModel}>
              <label>模型用途<select value={modelKind} onChange={event => setModelKind(event.target.value)}><option value="chat">聊天模型（OpenAI 兼容接口）</option><option value="embedding">向量模型（OpenAI 兼容接口）</option><option value="reranking">重排模型（Cohere 接口）</option></select></label>
              <input required placeholder="配置名称，例如 qwen3.7-flash" value={modelForm.name} onChange={event => setModelForm(current => ({ ...current, name: event.target.value }))} />
              <input required placeholder={modelKind === 'reranking' ? '重排模型标识' : '模型标识'} value={modelForm.model} onChange={event => setModelForm(current => ({ ...current, model: event.target.value }))} />
              <input placeholder="接口基础地址" value={modelForm.base_url} onChange={event => setModelForm(current => ({ ...current, base_url: event.target.value }))} />
              <input required type="password" autoComplete="new-password" placeholder="接口密钥" value={modelForm.api_key} onChange={event => setModelForm(current => ({ ...current, api_key: event.target.value }))} />
              <label className="check-option"><input type="checkbox" checked={modelForm.is_default} onChange={event => setModelForm(current => ({ ...current, is_default: event.target.checked }))} />设为该类型的默认模型</label>
              <button>添加模型</button>
            </form></> : <p>模型添加仅管理员可用，请联系管理员配置。</p>}
          </section>}
          {settingsTab === 'retention' && user.admin && <section className="settings-section"><h3>数据保留期限</h3><p>系统会按文件上传时间和对话最后更新时间定期清理数据。保留期设为 0 表示永久保留。清理会删除过期文件的原文件副本、切片及向量记录，以及过期对话，请结合公司归档要求设置。</p><form className="settings-form" onSubmit={saveRetention}><label>数据保留天数<input type="number" min="0" max="36500" value={retentionDays} onChange={event => setRetentionDays(Number(event.target.value))} /></label><p className="muted">当前设置：{retentionDays ? `${retentionDays} 天` : '永久保留'}</p><button>保存保留设置</button></form></section>}
        </div>}
        {page === 'help' && <div className="page-panel help-panel">
          <h2>使用帮助与知识库说明</h2>
          <p>康尚知识问答助手采用 RAG（检索增强生成）流程。系统先从所选资料中找出相关片段，再把问题和片段交给聊天模型组织答案。若模型引用能与原文准确匹配，回答下方显示“引用资料”；若引用无法精确匹配，则显示最多 3 条本次实际检索并提供给模型的“检索来源”，并标明来源文件和页码（解析器提供时）。</p>

          <details open><summary>如何开始问答</summary><ol>
            <li>在左侧新建对话，或选择已有对话。</li>
            <li>点击输入框左侧的加号，可一次选择多个文件；知识库页面也可以批量上传。上传后等待索引完成。</li>
            <li>将文件设为“私有”或“公开”。私有文件仅所有者可查阅，公开文件可被其他登录用户查看和检索。</li>
            <li>在右侧选择“搜索全部可访问文件”或“搜索指定文件”，再选择检索模式。混合检索同时结合语义相似度和关键词。</li>
            <li>查看回答中的来源卡片。点击来源文件可下载原文件。若解析器提供页码，则同时显示页码。</li>
          </ol></details>

          <details open><summary>文档如何解析和建立索引</summary>
            <h3>支持的输入类型</h3>
            <p>请在知识库上传区查看当前服务器允许选择的文件扩展名。每种格式的索引结果会在上传进度区逐项显示。</p>
            <p>文本和 Markdown 会抽取文字；Office 文档由表格或通用文档解析器处理；网页文件会提取页面内容。PDF 默认走 PDF 解析流水线，并保留可用的页码等元数据。</p>
            <h3>图片和扫描件</h3>
            <p>图片可以进入索引流程。默认图片解析器会在 .env 配置 MINERU_TOKEN 时使用 MinerU Reader，否则使用项目配置的图像解析器。PDF 默认按页抽取文字并生成页面缩略图。扫描页是否能提取文字，取决于选用的 PDF 解析方式；需要 OCR 时可在解析设置中使用支持 OCR 的解析器，例如 PaddleOCR、Docling 或已配置的云端文档解析器。识别结果的质量取决于原图清晰度、版面和解析服务能力。</p>
            <p>图像解析通常把识别到的文字、说明或表格内容转成文本片段后参与检索。原始图片文件会保存在文件存储中。具体索引内容依所选解析器而异。</p>
            <h3>结构化与切片</h3>
            <p>解析阶段会尽量保留来源文件名、页码、表格类型等元数据。随后按 TokenSplitter 切片。当前文件索引流水线默认片段长度约 1024 个词元、重叠约 256 个词元，优先按段落分隔，再尝试换行、句点和零宽空格边界；开发者可通过文件索引解析配置覆写。重叠片段能保留相邻内容的上下文。文档结构或长表格可能影响切片边界。</p>
            <p>每个片段会保存为文档记录并生成向量。文件元数据、所有者、私有/公开范围和源文件路径保存在应用 SQLite 数据库的文件集合表中。</p>
          </details>

          <details open><summary>切片向量和检索数据保存在哪里</summary>
            <ul>
              <li>账号、对话、设置和文件元数据保存在新版数据目录下的 user_data/sql.db。</li>
              <li>原始上传文件保存在 user_data/files/index_*/ 目录。</li>
              <li>文本片段文档保存在 user_data/docstore/，当前默认后端为 LanceDB。</li>
              <li>向量保存在 user_data/vectorstore/，当前默认后端为持久化 ChromaDB。</li>
            </ul>
            <p>新版默认数据目录是 ktem_app_data/react。文件记录、文本片段与向量通过文件 ID 关联。私有/公开权限在检索前按文件所有者及共享范围过滤。</p>
          </details>

          <details open><summary>检索选项说明</summary>
            <dl>
              <dt>检索范围</dt><dd>“搜索全部”会搜索当前用户自己的私有文件和所有公开文件；“指定文件”只搜索勾选的可访问文件。</dd>
              <dt>混合检索</dt><dd>同时利用语义向量相似度和全文词项匹配，适合自然语言问题与型号、编号、参数混合的内容。</dd>
              <dt>向量检索</dt><dd>将问题转成向量，与片段向量比较语义相似度。即使措辞不同，也可能找到含义相近的内容。</dd>
              <dt>全文检索</dt><dd>根据词语匹配 LanceDB 文档库的全文索引，适合精确产品型号、名称、编号和短语。当前索引采用 en_stem 词干分析器，英文词形处理更合适，中文关键词的全文匹配可能受分词影响。</dd>
              <dt>重排序</dt><dd>在向量和全文初步召回后，再用专门的相关性模型对候选片段评分并重新排列。它用于改善结果顺序，不负责生成回答，也不等同于倒排索引。</dd>
              <dt>检索片段数量</dt><dd>首轮候选片段数量。调高可能增加上下文覆盖，也会增加送入模型的材料量。</dd>
              <dt>优先匹配表格</dt><dd>检索命中表格内容时，尝试补充同页或同文件的关联表格片段。</dd>
              <dt>多样化检索</dt><dd>使用 MMR 思路降低候选片段之间的重复，让结果覆盖不同内容。</dd>
            </dl>
          </details>

          <details open><summary>什么是重排序和倒排索引</summary>
            <p><b>重排序（Reranking）</b>在初次检索后，再用专门的相关性模型对候选片段与问题逐一评分并重新排序。它可以把更贴近问题的片段放到前面，但会增加计算或 API 调用成本。重排模型需要先由管理员配置。</p>
            <p><b>倒排索引</b>把词语映射到包含该词的文档或片段列表，是全文检索常见的数据结构。检索时系统先根据问题中的词找到候选文本，再结合相关性排序。它与向量检索使用的语义距离不同，混合检索会结合两类信号。</p>
          </details>

          <details open><summary>推理、引用和模型设置</summary>
            <p><b>简单问答</b>直接用检索片段组织答案；<b>多步推理</b>先拆分或改写问题，再汇总子问题结果；<b>边推理边执行（ReAct）</b>由模型在工具间迭代行动；<b>先规划再执行（ReWOO）</b>先规划步骤，再执行工具并汇总。</p>
            <p>回答语言指定输出语言；引用样式控制回答中的引用方式；最大上下文长度限制模型输入规模；历史对话轮数控制多少轮历史消息随当前问题一起传给模型；思维导图会在支持的推理流水线中尝试生成导图。</p>
            <p>设置页的默认聊天模型用于生成回答。向量模型用于建立索引和把检索问题转换为向量。重排模型用于初次检索之后的候选排序。添加或更换 向量模型后，已有向量不会自动重算，通常需要用同一模型重新建立对应文件的索引。</p>
            {user.admin ? <p>管理员可在“设置 → 模型管理”添加 OpenAI 兼容的聊天和向量接口，或添加 Cohere 格式的重排服务。按表单填写模型配置名、服务端模型标识、接口基础地址 和 接口密钥，并可设为默认。接口密钥 存在新版服务端模型配置数据库中，不会返回给浏览器。添加成功后刷新模型列表并保存个人默认选择。</p> : <p>模型由管理员在“设置 → 模型管理”配置。个人可以选择已配置的聊天模型并保存推理偏好。</p>}
          </details>

          <details><summary>参数说明</summary><p>上传大小和支持的文件扩展名由服务器的文件集合配置决定。切片长度与重叠当前使用代码默认值，可通过服务端的文件索引解析配置调整。向量数据库和文档数据库路径由 flowsettings.py 的 KH_VECTORSTORE、KH_DOCSTORE 配置决定。开发者修改这些配置后需重启服务；更换解析器或切片策略不会自动重建已有文件的索引。</p></details>
        </div>}

        <nav>{visibleSections.map(({ id, label, Icon }) => <button key={id} className={page === id ? 'active' : ''} aria-current={page === id ? 'page' : undefined} onClick={() => navigate(id)}><Icon size={19} />{label}</button>)}</nav>
      </section>
      {mobilePanel && <button className="mobile-panel-backdrop" aria-label="关闭侧栏" onClick={() => setMobilePanel(null)} />}
    </div>
  )
}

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
