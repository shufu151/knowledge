import React, { useEffect, useId, useRef, useState } from 'react'

export function useOperationDialog() {
  const [queue, setQueue] = useState([])
  const nextId = useRef(0)
  const operation = queue[0]

  function ask(options) {
    return new Promise(resolve => {
      const entry = { ...options, id: nextId.current++, resolve }
      setQueue(current => [...current, entry])
    })
  }

  function finish(value) {
    setQueue(current => current.slice(1))
    operation?.resolve(value)
  }

  return [ask, operation && <OperationDialog key={operation.id} {...operation} onClose={finish} />]
}

export default function OperationDialog({
  title = '操作提示', message, onClose, initialValue, password = false, confirmLabel = '确定', cancelable = false,
}) {
  const dialog = useRef(null)
  const titleId = useId()
  const messageId = useId()
  const [value, setValue] = useState(initialValue ?? '')
  const hasInput = initialValue !== undefined || password

  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => element.close()
  }, [])

  return <dialog ref={dialog} className="operation-dialog" aria-labelledby={titleId} aria-describedby={message ? messageId : undefined}
    onCancel={event => { event.preventDefault(); onClose(null) }}>
    <form onSubmit={event => { event.preventDefault(); onClose(hasInput ? value : true) }}>
      <h2 id={titleId}>{title}</h2>
      {message && <p id={messageId}>{message}</p>}
      {hasInput && <input aria-label={password ? '新密码' : '新名称'} type={password ? 'password' : 'text'}
        autoComplete={password ? 'new-password' : 'off'} required minLength={password ? 8 : undefined}
        value={value} onChange={event => setValue(event.target.value)} autoFocus />}
      <div className="operation-actions">
        {(hasInput || cancelable) && <button type="button" className="secondary-button" autoFocus={!hasInput} onClick={() => onClose(null)}>取消</button>}
        <button className="primary-button" type="submit" autoFocus={!hasInput && !cancelable}>{confirmLabel}</button>
      </div>
    </form>
  </dialog>
}
