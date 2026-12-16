import React, { Suspense, lazy } from 'react'
import { LoaderCircle, Plus, Send, X } from 'lucide-react'
import { reasoningLabel, followUpQuestions } from '../appConfig.js'
import { EvidenceCard, TemporaryFileItem, AttachmentThumbnail } from '../components/ChatArtifacts.jsx'

const Markdown = lazy(() => import('../Markdown.jsx'))

export default function ChatWorkspace({
  messages, messagesEndRef, user, visibleAttachment, attachmentReady,
  question, setQuestion, sendQuestion, sending, reviewing, reviewDocument,
  model, setModel, models, reasoning, setReasoning,
  rightWidth, setResizeSide, mobilePanel, setMobilePanel,
  conversationAttachments, indexId, removePendingAttachment,
  scope, setScope, documents, selectedIds, setSelectedIds,
  preferences, setPreference, visibility, setVisibility,
}) {
  return (
    <div className="workspace">
      <main className="conversation">
        <div className="messages">
          {!messages.length && !visibleAttachment && <div className="empty"><img src="/kangshang-logo2.svg" alt="" /><h2>你好，{user.username}</h2><p>选择知识范围，输入问题开始检索。</p></div>}
          {messages.map((message, index) => <div key={index} className={'bubble ' + message.role + (message.pending ? ' pending' : '')}>
            {message.role === 'user' && message.attachment && <AttachmentThumbnail attachment={message.attachment} compact />}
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
        {visibleAttachment && !attachmentReady && <div className="attachment-wait-inline"><LoaderCircle size={15} className="temporary-file-spinner" />附件正在右侧上传或识别，完成后即可发送。</div>}
        <div className="composer">
          {visibleAttachment?.previewUrl && <AttachmentThumbnail attachment={visibleAttachment} />}
          <textarea value={question} onChange={event => setQuestion(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); sendQuestion() } }} aria-label="输入问题" placeholder="输入你的问题…" />
          <div className="composer-tools">
            <label className={'attach' + (reviewing ? ' is-disabled' : '')} title="上传 PDF、DOCX 或图片进行临时核验，不加入知识库">
              <Plus size={21} /><input type="file" accept=".pdf,.docx,.png,.jpg,.jpeg,.webp" disabled={reviewing} onChange={reviewDocument} aria-label="上传报告或图片进行临时核验" />
            </label>
            <select value={model} onChange={event => setModel(event.target.value)} aria-label="聊天模型">{models.chat_models.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
            <select value={reasoning} onChange={event => setReasoning(event.target.value)} aria-label="推理方式">{models.reasoning_modes.map(item => <option key={item} value={item}>{reasoningLabel(item)}</option>)}</select>
            <button className="send" disabled={sending || !question.trim() || !attachmentReady} onClick={() => sendQuestion()} aria-label="发送"><Send size={18} /></button>
          </div>
        </div>
      </main>
      <div className="column-resizer right-resizer" role="separator" aria-label="调整检索面板宽度" onPointerDown={event => { event.preventDefault(); setResizeSide('right') }} />
      <aside id="retrieval-panel" className={`context ${mobilePanel === 'retrieval' ? 'mobile-open' : ''}`} style={{ width: rightWidth, flexBasis: rightWidth }}>
        <div className="context-scroll">
        <div className="context-title">检索与回答
          <button className="mobile-panel-close" onClick={() => setMobilePanel(null)} aria-label="关闭检索设置"><X size={20} /></button>
        </div>
        <details open className="context-section temporary-files-section">
          <summary>临时文件</summary>
          <p className="muted temporary-files-note">仅用于当前会话核验，不会加入知识库。文件及结果将在 2 小时后清理。</p>
          <div className="temporary-file-list">
            {conversationAttachments.map(item => <TemporaryFileItem
              key={item.id}
              attachment={item}
              indexId={indexId}
              onRemove={!item.sent && !['uploading', 'receiving', 'reviewing'].includes(item.phase)
                ? () => removePendingAttachment(item.id)
                : undefined}
            />)}
            {!conversationAttachments.length && <p className="muted">本次会话还没有临时文件。</p>}
          </div>
        </details>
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
        <label className="visibility-picker">新上传文件默认权限
          <select value={visibility} onChange={event => setVisibility(event.target.value)}><option value="private">私有</option><option value="public">公开</option></select>
        </label>
        </div>
      </aside>
    </div>
  )
}
