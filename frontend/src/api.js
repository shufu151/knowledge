const connectionMessage = '无法连接知识问答服务。请确认使用管理员提供的局域网地址，并检查服务是否已启动。'
const unexpectedResponse = '服务返回了非预期内容，请检查访问地址和接口代理。'
export function indexingError(detail) {
  if (typeof detail === 'string' && /libmagic/i.test(detail)) return '当前服务器缺少该格式解析所需的 libmagic。'
  return localizedError(detail, '索引建立失败，请联系管理员查看服务日志。')
}

export function localizedError(detail, fallback) {
  if (typeof detail !== 'string') return fallback
  if (/rate limit|\b429\b/i.test(detail)) return '模型服务请求过多，请稍后重试。'
  return /^[\u3400-\u9fff]/.test(detail.trim()) ? detail : fallback
}

export function responseError(status, detail) {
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

export const request = async (path, options = {}) => {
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

export const uploadRequest = (path, body, onProgress, headers = {}) => new Promise((resolve, reject) => {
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

export async function streamRequest(path, options, onEvent) {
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

