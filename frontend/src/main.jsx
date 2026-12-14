import React, { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Database, HelpCircle, LogOut, MessageSquare, PanelLeft, Pencil, Plus,
  RefreshCw, Send, Settings, SlidersHorizontal, Trash2, Users, X,
} from 'lucide-react'
import OperationDialog, { useOperationDialog } from './OperationDialog.jsx'
import HelpPage from './HelpPage.jsx'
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

const uploadRequest = (path, body, onProgress, headers = {}) => new Promise((resolve, reject) => {
  const xhr = new XMLHttpRequest()
  xhr.open('POST', `/api/v1${path}`)
  for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value)
  xhr.upload.onprogress = event => {
    if (event.lengthComputable && event.total > 0) onProgress(Math.min(99, Math.floor(event.loaded * 100 / event.total)))
  }
  xhr.upload.onload = () => onProgress(100)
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
    {typeof evidence.url === 'string' && /^https?:\/\//i.test(evidence.url) && <a href={evidence.url} target="_blank" rel="noreferrer">打开网页来源</a>}
  </details>
}

const reviewStatusLabels = {
  '不一致': '需要核对',
  '匹配': '符合知识库',
  '知识库依据冲突': '知识库资料冲突',
  '未找到依据': '未找到依据',
  '无法确认': '无法确认',
}

function ReviewAttachment({ attachment }) {
  const { name, phase, percent, detail, originalUrl } = attachment
  return <div className="review-attachment">
    <div className="review-attachment-heading">
      <span className="review-attachment-name"><strong title={name}>{name}</strong><small>仅供本次核验，不加入知识库</small></span>
      {originalUrl && <a href={originalUrl}>下载原文件</a>}
    </div>
    <div role="status" className="review-attachment-status">
      {phase === 'uploading' && (percent == null ? '正在上传…' : '正在上传 · ' + percent + '%')}
      {phase === 'receiving' && '上传 100% · 等待服务器确认'}
      {phase === 'upload-failed' && '上传失败'}
      {phase === 'reviewing' && ('已上传 · ' + detail)}
      {phase === 'complete' && '已上传 · 核验完成'}
      {phase === 'review-failed' && '已上传 · 核验失败'}
      {phase === 'status-unavailable' && '已上传 · 暂时无法读取核验状态'}
    </div>
    {['uploading', 'receiving'].includes(phase) && <progress max="100" value={percent ?? undefined} aria-label="文件上传进度" />}
    {['upload-failed', 'review-failed', 'status-unavailable'].includes(phase) && <p className="review-attachment-error">{detail}</p>}
  </div>
}

function ReviewCard({ review }) {
  return <section className="review-card">
    <div className="review-card-heading">
      <div><span className="review-kicker">临时文档核验</span><h3>{review.name}</h3></div>
      <span className="review-expiry">文件和结果将在 2 小时后清理</span>
    </div>
    <div className="review-summary"><h4>文档摘要</h4><div className="markdown-content"><Suspense fallback={<p>正在整理摘要…</p>}><Markdown>{review.summary}</Markdown></Suspense></div></div>
    <div className="review-counts">
      {Object.entries(review.counts || {}).filter(([, count]) => count > 0).map(([status, count]) =>
        <span className={'review-count ' + (status === '不一致' ? 'mismatch' : 'neutral')} key={status}>
          {reviewStatusLabels[status] || status} {count}
        </span>
      )}
    </div>
    {review.findings?.length
      ? <div className="review-findings">{review.findings.map(finding => <article className="review-finding" key={finding.id}>
        <div className="review-finding-heading">
          <strong>{finding.name}</strong>
          <span className={'review-badge ' + (finding.status === '不一致' ? 'mismatch' : 'neutral')}>{reviewStatusLabels[finding.status] || finding.status}</span>
        </div>
        <p className="review-reported">{finding.location?.kind === 'image_ocr' ? '图片识别值' : '报告值'} <mark>{finding.reported_value}</mark>{finding.model_context && <span> · {finding.model_context}</span>}</p>
        {finding.location?.kind === 'image_ocr' && <p className="review-reason">图片识别文本第 {finding.location.line_start} 行附近：{finding.quote}</p>}
        <p className="review-reason">{finding.reason}</p>
        {finding.references?.map((reference, index) => <div className="review-reference" key={(reference.file_id || reference.source) + '-' + index}>
          <strong>知识库值 {reference.value}</strong>
          <blockquote>{reference.quote}</blockquote>
          {reference.file_id
            ? <a href={'/api/v1/indexes/' + review.index_id + '/files/' + reference.file_id + '/download' + (reference.page ? '#page=' + reference.page : '')} target="_blank" rel="noreferrer">
              知识库依据：{reference.source}{reference.page ? ' · 第 ' + reference.page + ' 页' : ''}
            </a>
            : <span>知识库依据：{reference.source}{reference.page ? ' · 第 ' + reference.page + ' 页' : ''}</span>}
        </div>)}
        {finding.status === '不一致' && !finding.annotation_applied && finding.location?.kind !== 'image_ocr' && <p className="review-unannotated">找到了差异，但未能精确定位原文，因此没有添加批注。</p>}
      </article>)}</div>
      : <p className="muted">报告中没有发现可核验的技术参数。</p>}
    <div className="review-downloads">
      <a href={review.original_url}>下载原文件</a>
      {review.annotated_available && <a className="review-download-primary" href={review.annotated_url}>下载高亮和批注副本（{review.annotation_count} 处）</a>}
    </div>
  </section>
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
  const [attachments, setAttachments] = useState([])
  const [mobilePanel, setMobilePanel] = useState(null)
  const [collapsed, setCollapsed] = useState(false)
  const [leftWidth, setLeftWidth] = useState(250)
  const [rightWidth, setRightWidth] = useState(300)
  const [resizeSide, setResizeSide] = useState(null)
  const [conversations, setConversations] = useState([])
  const [activeId, setActiveId] = useState(null)
  const conversationAttachments = attachments.filter(item => item.conversationId === activeId)
  const visibleAttachment = conversationAttachments.at(-1)
  const reviewing = attachments.some(item => ['uploading', 'receiving', 'reviewing'].includes(item.phase))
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
  const [webSearch, setWebSearch] = useState(false)
  const [webUrls, setWebUrls] = useState('')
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
      setAttachments(current => current.map(item => item.conversationId === null ? { ...item, conversationId } : item))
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
            web_search: webSearch,
            web_urls: webUrls.split(/[\s,，]+/).map(value => value.trim()).filter(Boolean).slice(0, 5),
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

  async function reviewDocument(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || reviewing) return
    const id = crypto.randomUUID?.() || String(Date.now())
    const selectedFile = { id, name: file.name, conversationId: activeId }
    const addAttachment = updates => setAttachments(current => [...current, { ...selectedFile, ...updates }])
    const updateAttachment = updates => setAttachments(current => current.map(item => item.id === id ? { ...item, ...updates } : item))
    if (scope === 'select' && selectedIds.length === 0) {
      const detail = '请先在右侧选择检索范围和知识库文档，再添加此文件。'
      addAttachment({ phase: 'upload-failed', detail })
      notify(detail)
      return
    }

    addAttachment({ phase: 'uploading' })
    const body = new FormData()
    body.append('upload', file)
    body.append('model', model)
    body.append('scope', scope)
    if (scope === 'select') selectedIds.forEach(id => body.append('file_ids', id))

    let job
    try {
      job = await uploadRequest('/reviews', body, percent => {
        updateAttachment({ phase: percent === 100 ? 'receiving' : 'uploading', percent })
      })
      const originalUrl = '/api/v1/reviews/' + job.id + '/original'
      updateAttachment({ phase: 'reviewing', detail: job.status || '等待核验', originalUrl })
      let result
      do {
        await new Promise(resolve => setTimeout(resolve, 1000))
        result = await request('/reviews/' + job.id)
        updateAttachment({ detail: result.status })
      } while (!['完成', '失败'].includes(result.status))
      if (result.status === '完成') {
        updateAttachment({
          phase: 'complete',
          result: {
            ...result,
            original_url: originalUrl,
            annotated_url: '/api/v1/reviews/' + job.id + '/annotated',
            index_id: indexId,
          },
        })
      } else {
        updateAttachment({ phase: 'review-failed', detail: result.error || '服务器未能完成此次核验。' })
      }
    } catch (reason) {
      const message = localizedError(reason.message, job ? '暂时无法读取核验状态。' : '文件上传失败，请稍后重试。')
      updateAttachment({ phase: job ? 'status-unavailable' : 'upload-failed', detail: message })
      notify(message)
    }
  }

  async function uploadKnowledgeDocuments(event) {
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
      }, { 'X-Upload-Intent': 'knowledge-library' })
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
  }, [messages, visibleAttachment?.result])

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
              {!messages.length && !visibleAttachment && <div className="empty"><h2>你好，{user.username}</h2><p>选择知识范围，输入问题开始检索。</p></div>}
              {messages.map((message, index) => <div key={index} className={'bubble ' + message.role + (message.pending ? ' pending' : '')}>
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
              {conversationAttachments.map(item => item.result && <div key={item.id} className="bubble assistant review-message"><ReviewCard review={item.result} /></div>)}
              <div ref={messagesEndRef} />
            </div>
            {visibleAttachment && <ReviewAttachment attachment={visibleAttachment} />}
            <div className="composer">
              <label className={'attach' + (reviewing ? ' is-disabled' : '')} title="上传 PDF、DOCX 或图片进行临时核验，不加入知识库">
                <Plus size={21} /><input type="file" accept=".pdf,.docx,.png,.jpg,.jpeg,.webp" disabled={reviewing} onChange={reviewDocument} aria-label="上传报告或图片进行临时核验" />
              </label>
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
              {scope === 'select' && documents.length > 0 && <div className="document-selection-actions">
                <button type="button" className="secondary-button" disabled={documents.every(file => selectedIds.includes(file.id))}
                  onClick={() => setSelectedIds(documents.map(file => file.id))}>全选</button>
                <button type="button" className="secondary-button" disabled={selectedIds.length === 0}
                  onClick={() => setSelectedIds([])}>全不选</button>
              </div>}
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
            <details className="context-section"><summary>外部工具</summary>
              <label className="check-option"><input type="checkbox" checked={webSearch} disabled={!models.features?.web_search} onChange={event => setWebSearch(event.target.checked)} />本次联网搜索</label>
              <p className="muted">开启后仅将当前问题发送给公共网页搜索服务，不会发送知识库片段或上传文件内容。需要管理员配置联网搜索密钥。</p>
              <label>读取公开网页<textarea rows="2" value={webUrls} onChange={event => setWebUrls(event.target.value)} placeholder="粘贴网页地址，每行一个，最多 5 个" /></label>
              <p className="muted">读取网页只发送你粘贴的公开网址。内网地址和本机地址会被拒绝。</p>
              <p className="muted">时间日期、计算换算和规格参数查询由本地工具处理或结合当前检索范围，无需联网。</p>
            </details>
            <label className="visibility-picker">新上传文件默认权限
              <select value={visibility} onChange={event => setVisibility(event.target.value)}><option value="private">私有</option><option value="public">公开</option></select>
            </label>
            </div>
          </aside>
        </div>}

        {page === 'knowledge' && <div className="page-panel">
          <div className="page-heading"><div><h2>知识库</h2><p>管理文档和跨用户共享范围。</p></div><div className="knowledge-actions"><button className="secondary-button refresh-documents" onClick={() => refreshDocuments().then(() => notify('文档列表已更新。')).catch(reason => notify(reason.message))}><RefreshCw size={16} />刷新列表</button><label className="upload-button"><Plus size={17} />选择多个文件<input type="file" multiple accept={supportedTypes.join(',') || undefined} onChange={uploadKnowledgeDocuments} /></label></div></div>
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
        {page === 'help' && <HelpPage supportedTypes={supportedTypes} />}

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
