import React from 'react'
import { reasoningLabel } from '../appConfig.js'

export default function SettingsPage({
  user, settingsTab, setSettingsTab, savePreferences,
  preferences, setPreference, models, setReasoning, setModel,
  passwordForm, setPasswordForm, changePassword,
  modelKind, setModelKind, modelForm, setModelForm, addModel,
  retentionDays, setRetentionDays, saveRetention,
}) {
  return (
    <div className="page-panel settings-panel">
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
    </div>
  )
}
