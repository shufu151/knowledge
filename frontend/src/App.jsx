import React, { useEffect, useRef, useState } from 'react'
import { LogOut, PanelLeft, SlidersHorizontal } from 'lucide-react'
import HelpPage from './HelpPage.jsx'
import { request, uploadRequest, streamRequest, indexingError, localizedError } from './api.js'
import { displayConversationName, defaultPreferences, sections, pageFromLocation } from './appConfig.js'
import { restoreMessageAttachment } from './components/ChatArtifacts.jsx'
import ChatWorkspace from './views/ChatWorkspace.jsx'
import HistorySidebar from './views/HistorySidebar.jsx'
import KnowledgePage from './views/KnowledgePage.jsx'
import SettingsPage from './views/SettingsPage.jsx'

export default function App({ user, onLogout, ask, notify }) {
  const [page, setPage] = useState(() => pageFromLocation(user.admin))
  const [supportedTypes, setSupportedTypes] = useState([])
  const [sending, setSending] = useState(false)
  const [attachments, setAttachments] = useState([])
  const attachmentPreviewUrls = useRef(new Set())
  const [mobilePanel, setMobilePanel] = useState(null)
  const [collapsed, setCollapsed] = useState(false)
  const [leftWidth, setLeftWidth] = useState(250)
  const [rightWidth, setRightWidth] = useState(300)
  const [resizeSide, setResizeSide] = useState(null)
  const [conversations, setConversations] = useState([])
  const [activeId, setActiveId] = useState(null)
  const conversationAttachments = attachments.filter(item => item.conversationId === activeId)
  const pendingAttachment = conversationAttachments.filter(item => !item.sent).at(-1)
  const visibleAttachment = pendingAttachment
  const reviewing = conversationAttachments.some(item => ['uploading', 'receiving', 'reviewing'].includes(item.phase))
  const attachmentReady = !pendingAttachment || Boolean(pendingAttachment.sourceReady)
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

  useEffect(() => () => {
    attachmentPreviewUrls.current.forEach(url => URL.revokeObjectURL(url))
    attachmentPreviewUrls.current.clear()
  }, [])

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
      return Promise.all([
        refreshDocuments(primary.id),
        request(`/indexes/${primary.id}/jobs`).then(jobs => {
          const pending = jobs.find(job => ['queued', 'running', 'indexing', 'interrupted', 'failed'].includes(job.state))
          if (!pending) return
          setUploadProgress({
            stage: pending.state === 'complete' ? 'complete' : 'indexing',
            percent: pending.progress || 0,
            files: pending.files || [],
            jobId: pending.id,
            state: pending.state,
          })
        }),
      ])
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

  async function restoreTemporaryFiles(conversationId, savedAttachments) {
    const entries = Object.entries(savedAttachments || {}).slice(-10)
    const restored = entries.map(([, item]) => ({
      id: item.review_id,
      jobId: item.review_id,
      name: item.name,
      conversationId,
      sent: true,
      phase: 'reviewing',
      sourceReady: false,
      originalUrl: '/api/v1/reviews/' + item.review_id + '/original',
    }))
    setAttachments(current => [
      ...current.filter(item => item.conversationId !== conversationId || !item.sent),
      ...restored,
    ])
    await Promise.all(restored.map(async attachment => {
      try {
        const result = await request('/reviews/' + attachment.jobId)
        setAttachments(current => current.map(item => item.id !== attachment.id ? item : {
          ...item,
          phase: result.status === '完成' ? 'complete' : result.status === '失败' ? 'review-failed' : 'reviewing',
          detail: result.status,
          progress: result.progress,
          sourceReady: result.source_ready,
          knowledgeFiles: result.knowledge_files || [],
          error: result.error,
          result: result.status === '完成' ? {
            ...result,
            original_url: attachment.originalUrl,
            annotated_url: '/api/v1/reviews/' + attachment.jobId + '/annotated',
            index_id: indexId,
          } : undefined,
        }))
      } catch {
        setAttachments(current => current.map(item => item.id === attachment.id ? {
          ...item,
          phase: 'expired',
          detail: '文件已过期或服务已重启',
          error: '临时文件和核验结果最长保留 2 小时。',
        } : item))
      }
    }))
  }

  async function openConversation(conversation) {
    setActiveId(conversation.id)
    try {
      const full = await request(`/conversations/${conversation.id}`)
      const evidenceHistory = full.retrieval_messages || []
      setMessages((full.messages || []).flatMap(([userText, assistantText], index) => [
        { role: 'user', text: userText, attachment: restoreMessageAttachment(full.message_attachments?.[index]) },
        {
          role: 'assistant',
          text: assistantText,
          evidence: Array.isArray(evidenceHistory[index]) ? evidenceHistory[index] : [],
        },
      ]))
      await restoreTemporaryFiles(conversation.id, full.message_attachments)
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

  function removePendingAttachment(id) {
    setAttachments(current => {
      const removed = current.find(item => item.id === id)
      if (removed?.previewUrl) {
        URL.revokeObjectURL(removed.previewUrl)
        attachmentPreviewUrls.current.delete(removed.previewUrl)
      }
      return current.filter(item => item.id !== id)
    })
  }

  async function sendQuestion(text = question) {
    const submitted = text.trim()
    if (!submitted || sending) return
    if (!attachmentReady) return
    const messageAttachment = pendingAttachment || null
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
    setMessages(current => [...current,
      { role: 'user', text: submitted, attachment: messageAttachment ? {
        name: messageAttachment.name,
        previewUrl: messageAttachment.previewUrl,
      } : undefined },
      { role: 'assistant', text: '', pending: true },
    ])
    if (messageAttachment) {
      setAttachments(current => current.map(item => item.id === messageAttachment.id ? { ...item, sent: true } : item))
    }
    try {
      await streamRequest(`/conversations/${conversationId}/chat/advanced`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: submitted, model, reasoning,
          ...(messageAttachment?.sourceReady && messageAttachment.jobId ? { review_id: messageAttachment.jobId } : {}),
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

  async function reviewDocument(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || reviewing) return
    const id = crypto.randomUUID?.() || String(Date.now())
    const hasImagePreview = file.type.startsWith('image/') || /\.(png|jpe?g|webp)$/i.test(file.name)
    const previewUrl = hasImagePreview ? URL.createObjectURL(file) : null
    if (previewUrl) attachmentPreviewUrls.current.add(previewUrl)
    const selectedFile = { id, name: file.name, conversationId: activeId, previewUrl, phase: 'uploading' }
    if (window.matchMedia('(max-width: 720px)').matches) setMobilePanel('retrieval')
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
      updateAttachment({ phase: 'reviewing', detail: job.status || '等待核验', progress: job.progress || 0, originalUrl, jobId: job.id })
      let result
      do {
        await new Promise(resolve => setTimeout(resolve, 1000))
        result = await request('/reviews/' + job.id)
        updateAttachment({
          detail: result.status,
          progress: result.progress,
          sourceReady: result.source_ready,
          knowledgeFiles: result.knowledge_files || [],
        })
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
        updateAttachment({
          phase: 'review-failed',
          detail: result.error || '服务器未能完成此次核验。',
          sourceReady: result.source_ready,
          knowledgeFiles: result.knowledge_files || [],
        })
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
          stage: result.state === 'complete' ? 'complete' : 'indexing',
          percent: result.state === 'complete' ? 100 : result.progress || 60,
          files: result.files,
          state: result.state,
        } : current)
      } while (!['complete', 'failed', 'interrupted'].includes(result.state))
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

  async function retryUploadJob() {
    if (!uploadProgress?.jobId || indexId == null) return
    try {
      await request(`/indexes/${indexId}/jobs/${uploadProgress.jobId}/retry`, { method: 'POST' })
      let result
      do {
        await new Promise(resolve => setTimeout(resolve, 1000))
        result = await request(`/indexes/${indexId}/jobs/${uploadProgress.jobId}`)
        setUploadProgress(current => current ? {
          ...current, state: result.state,
          stage: result.state === 'complete' ? 'complete' : 'indexing',
          percent: result.progress || 0, files: result.files,
        } : current)
      } while (!['complete', 'failed', 'interrupted'].includes(result.state))
      await refreshDocuments()
    } catch (reason) { notify(reason.message) }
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
      <HistorySidebar
        collapsed={collapsed} setCollapsed={setCollapsed} leftWidth={leftWidth}
        mobilePanel={mobilePanel} setMobilePanel={setMobilePanel}
        conversations={conversations} activeId={activeId} sending={sending}
        onNew={() => createConversation().then(() => navigate('chat')).catch(reason => notify(reason.message))}
        onOpen={conversation => {
          navigate('chat')
          openConversation(conversation)
        }}
        renameConversation={renameConversation} deleteConversation={deleteConversation}
      />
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
          }} aria-label="退出登录"><LogOut size={16} /></button>
        </header>

        {page === 'chat' && <ChatWorkspace
          messages={messages} messagesEndRef={messagesEndRef} user={user}
          visibleAttachment={visibleAttachment} attachmentReady={attachmentReady} question={question}
          setQuestion={setQuestion} sendQuestion={sendQuestion} sending={sending}
          reviewing={reviewing} reviewDocument={reviewDocument} model={model}
          setModel={setModel} models={models} reasoning={reasoning}
          setReasoning={setReasoning} rightWidth={rightWidth} setResizeSide={setResizeSide}
          mobilePanel={mobilePanel} setMobilePanel={setMobilePanel} conversationAttachments={conversationAttachments}
          indexId={indexId} removePendingAttachment={removePendingAttachment} scope={scope}
          setScope={setScope} documents={documents} selectedIds={selectedIds}
          setSelectedIds={setSelectedIds} preferences={preferences} setPreference={setPreference}
          visibility={visibility} setVisibility={setVisibility}
        />}

        {page === 'knowledge' && <KnowledgePage
          documents={documents} supportedTypes={supportedTypes} indexId={indexId}
          user={user} refreshDocuments={refreshDocuments} notify={notify}
          uploadKnowledgeDocuments={uploadKnowledgeDocuments} uploadProgress={uploadProgress} setUploadProgress={setUploadProgress}
          retryUploadJob={retryUploadJob} visibility={visibility} setVisibility={setVisibility}
          changeVisibility={changeVisibility} renameFile={renameFile} deleteFile={deleteFile}
        />}

        {page === 'users' && user.admin && <div className="page-panel"><h2>用户管理</h2><p>管理员可以重置其他用户的密码。</p><div className="user-list">{users.map(item => <div className="user-row" key={item.id}><div><strong>{item.username}</strong><span>{item.admin ? '管理员' : '普通用户'}{item.id === user.id ? ' · 当前账号' : ''}</span></div>{item.id !== user.id && <button className="secondary-button" onClick={() => resetUserPassword(item)}>重置密码</button>}</div>)}</div></div>}
        {page === 'settings' && <SettingsPage
          user={user} settingsTab={settingsTab} setSettingsTab={setSettingsTab}
          savePreferences={savePreferences} preferences={preferences} setPreference={setPreference}
          models={models} setReasoning={setReasoning} setModel={setModel}
          passwordForm={passwordForm} setPasswordForm={setPasswordForm} changePassword={changePassword}
          modelKind={modelKind} setModelKind={setModelKind} modelForm={modelForm}
          setModelForm={setModelForm} addModel={addModel} retentionDays={retentionDays}
          setRetentionDays={setRetentionDays} saveRetention={saveRetention}
        />}
        {page === 'help' && <HelpPage supportedTypes={supportedTypes} />}

        <nav className="app-nav" aria-label="主导航">{visibleSections.map(({ id, label, Icon }) => <button key={id} className={page === id ? 'active' : ''} aria-current={page === id ? 'page' : undefined} onClick={() => navigate(id)}><Icon size={19} />{label}</button>)}</nav>
      </section>
      {mobilePanel && <button className="mobile-panel-backdrop" aria-label="关闭侧栏" onClick={() => setMobilePanel(null)} />}
    </div>
  )
}

