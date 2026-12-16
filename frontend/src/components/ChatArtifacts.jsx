import React, { Suspense, lazy, useState } from 'react'
import { FileImage, LoaderCircle, X } from 'lucide-react'

const Markdown = lazy(() => import('../Markdown.jsx'))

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
    <blockquote className="evidence-markdown"><Suspense fallback={mathExcerpt}><Markdown highlightTerm={highlightTerm}>{mathExcerpt}</Markdown></Suspense></blockquote>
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

function TemporaryFileItem({ attachment, indexId, onRemove }) {
  const active = ['uploading', 'receiving', 'reviewing'].includes(attachment.phase)
  const originalUrl = attachment.originalUrl || (attachment.jobId
    ? '/api/v1/reviews/' + attachment.jobId + '/original'
    : null)
  const progress = ['uploading', 'receiving'].includes(attachment.phase)
    ? attachment.percent
    : attachment.progress
  return <article className="temporary-file-item">
    <div className="temporary-file-heading">
      <strong title={attachment.name}>{attachment.name}</strong>
      {onRemove && <button type="button" onClick={onRemove} aria-label="移除临时文件"><X size={14} /></button>}
    </div>
    <div className={'temporary-file-status' + (active ? ' is-active' : '')}>
      {active && <LoaderCircle size={13} className="temporary-file-spinner" />}
      <span>
        {attachment.phase === 'uploading' && (progress == null ? '正在上传' : '正在上传 · ' + progress + '%')}
        {attachment.phase === 'receiving' && '上传完成 · 等待服务器确认'}
        {attachment.phase === 'reviewing' && (attachment.detail || '正在识别和核对')}
        {attachment.phase === 'complete' && '核验完成'}
        {attachment.phase === 'review-failed' && '核验失败'}
        {attachment.phase === 'upload-failed' && '上传失败'}
        {attachment.phase === 'status-unavailable' && '暂时无法读取状态'}
        {attachment.phase === 'expired' && '文件已过期或服务已重启'}
      </span>
    </div>
    {active && <progress max="100" value={progress ?? undefined} aria-label="临时文件处理进度" />}
    {attachment.sourceReady && <p className="temporary-file-ready">文件内容已识别，可用于本轮提问</p>}
    {attachment.knowledgeFiles?.length > 0 && <p className="temporary-file-sources">核对标准：{attachment.knowledgeFiles.join('、')}</p>}
    {attachment.error && <p className="temporary-file-error">{attachment.error}</p>}
    {attachment.result && <details className="temporary-file-result">
      <summary>查看核验结果</summary>
      {attachment.result.summary && <p>{attachment.result.summary}</p>}
      <div className="temporary-file-counts">
        {Object.entries(attachment.result.counts || {}).filter(([, count]) => count > 0).map(([status, count]) =>
          <span key={status}>{reviewStatusLabels[status] || status} {count}</span>
        )}
      </div>
      {(attachment.result.findings || []).slice(0, 8).map(finding => <div className="temporary-file-finding" key={finding.id}>
        <strong>{finding.name}</strong>
        <span className={finding.status === '不一致' ? 'is-mismatch' : ''}>{reviewStatusLabels[finding.status] || finding.status}</span>
        <p>{finding.reported_value}{finding.references?.[0]?.value ? ' → 知识库：' + finding.references[0].value : ''}</p>
        {finding.references?.[0] && <small>{finding.references[0].quote}</small>}
        {indexId && finding.references?.[0]?.file_id && <a href={'/api/v1/indexes/' + indexId + '/files/' + finding.references[0].file_id + '/download' + (finding.references[0].page ? '#page=' + finding.references[0].page : '')}>
          {finding.references[0].source}{finding.references[0].page ? ' · 第 ' + finding.references[0].page + ' 页' : ''}
        </a>}
      </div>)}
    </details>}
    {originalUrl && <div className="temporary-file-links">
      <a href={originalUrl}>原文件</a>
      {attachment.result?.annotated_available && <a href={'/api/v1/reviews/' + attachment.jobId + '/annotated'}>批注副本</a>}
    </div>}
  </article>
}

function AttachmentThumbnail({ attachment, compact = false }) {
  const [failedUrl, setFailedUrl] = useState(null)
  const url = attachment?.previewUrl
  if (!url) return null
  const isUploading = ['uploading', 'receiving'].includes(attachment.phase)
  return <div className={'attachment-thumbnail' + (compact ? ' compact' : '') + (isUploading ? ' is-uploading' : '')}>
    {failedUrl === url
      ? <span className="attachment-thumbnail-unavailable" title="图片无法预览"><FileImage size={20} aria-hidden="true" /></span>
      : <img src={url} alt={attachment.name} onError={() => setFailedUrl(url)} />}
    {isUploading && <span className="attachment-thumbnail-progress" role="status" aria-label="正在上传图片"><LoaderCircle size={18} className="temporary-file-spinner" /></span>}
    {(!compact || failedUrl === url) && <span className="attachment-thumbnail-name" title={attachment.name}>{attachment.name}</span>}
  </div>
}

function restoreMessageAttachment(attachment) {
  if (!attachment?.review_id || !(attachment.is_image ?? /\.(png|jpe?g|webp)$/i.test(attachment.name))) return undefined
  return {
    name: attachment.name,
    previewUrl: '/api/v1/reviews/' + encodeURIComponent(attachment.review_id) + '/thumbnail',
  }
}

export { EvidenceCard, TemporaryFileItem, AttachmentThumbnail, restoreMessageAttachment }
