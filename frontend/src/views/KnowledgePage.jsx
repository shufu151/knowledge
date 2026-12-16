import React from 'react'
import { Pencil, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { indexingError } from '../api.js'

export default function KnowledgePage({
  documents, supportedTypes, indexId, user,
  refreshDocuments, notify, uploadKnowledgeDocuments, uploadProgress, setUploadProgress, retryUploadJob,
  visibility, setVisibility, changeVisibility, renameFile, deleteFile,
}) {
  return (
    <div className="page-panel">
      <div className="page-heading">
        <div>
          <h2>知识库</h2>
          <p>管理文档和共享权限。</p>
        </div>
        <div className="knowledge-actions">
          <button className="secondary-button" onClick={() => refreshDocuments()
            .then(() => notify('文档列表已更新。'))
            .catch(reason => notify(reason.message))}>
            <RefreshCw size={16} />刷新列表
          </button>
          <label className="upload-button">
            <Plus size={17} />选择多个文件
            <input type="file" multiple accept={supportedTypes.join(',') || undefined} onChange={uploadKnowledgeDocuments} />
          </label>
        </div>
      </div>
      <section className="upload-formats" aria-label="可选文件格式">
        <strong>可选文件格式</strong>
        {supportedTypes.length ? <ul>{supportedTypes.map(type => <li key={type}>{type}</li>)}</ul>
          : <p className="muted">暂未读取到格式列表。</p>}
        <p className="muted">列表表示上传接口允许的扩展名。解析和索引结果会逐个显示。</p>
        {supportedTypes.includes('.zip') && <p className="muted">ZIP 中受支持的文件会建立索引，检索来源显示为原 ZIP 文件。</p>}
      </section>
      {uploadProgress && <UploadStatus progress={uploadProgress} onClose={() => setUploadProgress(null)} onRetry={retryUploadJob} />}
      <label className="visibility-picker">新上传文档默认权限<select value={visibility} onChange={event => setVisibility(event.target.value)}><option value="private">私有，仅本人可检索</option><option value="public">公开共享，其他用户可检索</option></select></label>
      <div className="file-table"><div className="file-row file-head"><span>已上传文档</span><span>上传用户</span><span>权限</span><span>操作</span></div>
        {documents.map(file => <div className="file-row" key={file.id}><span className="file-name-cell"><a href={`/api/v1/indexes/${indexId}/files/${file.id}/download`}>{file.name}</a>{!file.file_available && <em className="file-warning">原文件副本丢失</em>}</span><span>{file.owner || (file.owned_by_me ? user.username : '未知用户')}</span><span>{file.owned_by_me ? <select value={file.visibility} onChange={event => changeVisibility(file, event.target.value)}><option value="private">私有，仅本人</option><option value="public">公开共享</option></select> : <em>公开共享</em>}</span><span className="file-actions">{file.owned_by_me && <><button className="file-action rename-action" title="重命名" aria-label={`重命名 ${file.name}`} onClick={() => renameFile(file)}><Pencil size={15} /><span>重命名</span></button><button className="file-action delete-action" title="删除" aria-label={`删除 ${file.name}`} onClick={() => deleteFile(file)}><Trash2 size={15} /><span>删除</span></button></>}</span></div>)}
        {!documents.length && <p className="muted">尚无文档。上传后可在此管理私有或公开范围。</p>}
      </div>
    </div>
  )
}

const jobLabels = {
  complete: '索引任务完成',
  interrupted: '任务已中断',
  failed: '任务失败',
}

function UploadStatus({ progress, onClose, onRetry }) {
  const { stage, state, percent, files } = progress
  const uploading = stage === 'uploading'
  const completed = files.filter(file => file.status === 'complete').length
  const label = uploading ? '正在上传文件' : jobLabels[state] || '正在建立索引'
  const value = uploading ? percent + '%' : state === 'complete' ? '100%' : `${completed}/${files.length} 个文件完成`
  return (
    <div className="upload-status">
      <div>
        <strong>{label}</strong>
        <span>{value}</span>
        <button aria-label="关闭上传进度" onClick={onClose}>{'×'}</button>
      </div>
      <progress aria-label={label} max="100" value={['queued', 'running', 'indexing'].includes(state) ? undefined : percent} />
      {files.map((file, index) => <p key={file.name + '-' + index}>
        {file.name}{' · '}{fileStatus(file)}
      </p>)}
      {['interrupted', 'failed'].includes(state) && <button type="button" onClick={onRetry}>重新处理</button>}
    </div>
  )
}

function fileStatus(file) {
  if (file.status === 'complete') return '索引完成'
  if (file.status === 'failed') return '失败：' + indexingError(file.error)
  return file.stage === 'indexing' ? '正在建立索引' : '等待处理'
}
