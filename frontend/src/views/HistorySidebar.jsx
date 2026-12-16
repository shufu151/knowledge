import React from 'react'
import { PanelLeft, Pencil, Plus, Trash2, X } from 'lucide-react'
import { displayConversationName } from '../appConfig.js'

export default function HistorySidebar({
  collapsed, setCollapsed, leftWidth, mobilePanel, setMobilePanel,
  conversations, activeId, sending, onNew, onOpen, renameConversation, deleteConversation,
}) {
  return (
    <aside id="chat-history" className={`sidebar ${collapsed ? 'collapsed' : ''} ${mobilePanel === 'history' ? 'mobile-open' : ''}`} style={{ width: collapsed ? 58 : leftWidth, flexBasis: collapsed ? 58 : leftWidth }}>
      <div className="brand"><img src="/kangshang-logo2.svg" alt="康尚" /><span>康尚知识问答</span>
        <button className="mobile-panel-close" onClick={() => setMobilePanel(null)} aria-label="关闭对话历史"><X size={20} /></button>
      </div>
      <button className="new" disabled={sending} onClick={onNew}><Plus size={17} /><span>新建对话</span></button>
      <div className="history">
        <h2 className="history-heading">对话历史</h2>
        {!conversations.length && <p className="history-empty">暂无对话</p>}
        {conversations.map(conversation => <div className={`history-item ${activeId === conversation.id ? 'selected' : ''}`} key={conversation.id}>
          <button aria-current={activeId === conversation.id ? true : undefined} title={displayConversationName(conversation.name)} disabled={sending} onClick={() => onOpen(conversation)}>{displayConversationName(conversation.name)}</button>
          <span><button title="重命名" onClick={() => renameConversation(conversation)}><Pencil size={14} /></button><button title="删除" disabled={sending} onClick={() => deleteConversation(conversation)}><Trash2 size={14} /></button></span>
        </div>)}
      </div>
      <button className="collapse" onClick={() => setCollapsed(!collapsed)} aria-expanded={!collapsed} aria-label={collapsed ? "展开对话栏" : "折叠对话栏"}><PanelLeft size={18} /></button>
    </aside>
  )
}
