import React from 'react'

const workflows = [
  {
    number: '01',
    title: '维护权威知识库',
    text: '在“知识库”页上传已确认的资料。建立索引的文档会成为参数核验依据，并按私有或公开权限参与检索。',
    note: '只有这里上传的文件会进入长期知识库。',
  },
  {
    number: '02',
    title: '临时核验新报告',
    text: '在问答输入框旁点加号，选择 PDF、DOCX 或报告截图。系统提取参数，只搜索你有权限访问的知识库资料。',
    note: '临时报告不会加入知识库或生成向量索引。',
  },
  {
    number: '03',
    title: '查看依据并下载批注',
    text: '核验结果会显示报告值、知识库值和来源。确认有明确差异时，下载只高亮参数值并附来源批注的副本。',
    note: '无法精确定位的值会显示原因，不会扩大高亮范围。',
  },
]

const statuses = [
  ['匹配', '报告值落在知识库明确给出的值或允许范围内。'],
  ['不一致', '报告值超出知识库依据。查看来源后再决定是否修改报告。'],
  ['知识库依据冲突', '可访问资料里出现了不同值。请先确认哪份资料有效。'],
  ['未找到依据', '当前检索范围内没有找到能核对该参数的内容。'],
  ['无法确认', '单位、范围或原文位置不足以安全比较。'],
]

export default function HelpPage({ supportedTypes = [] }) {
  return <div className="page-panel help-panel">
    <div className="help-hero">
      <span className="help-eyebrow">康尚知识问答助手</span>
      <h1>帮助中心</h1>
      <p>知识库保存经过确认的资料。聊天上传用于临时总结和参数核验，两类文件用途不同。</p>
    </div>

    <section className="help-section">
      <div className="help-section-heading"><span>使用流程</span><h2>从知识库到报告核验</h2></div>
      <div className="help-workflows">
        {workflows.map(item => <article className="help-workflow" key={item.number}>
          <span className="help-number">{item.number}</span>
          <h3>{item.title}</h3>
          <p>{item.text}</p>
          <small>{item.note}</small>
        </article>)}
      </div>
    </section>

    <section className="help-section">
      <div className="help-section-heading"><span>临时核验</span><h2>怎样核对一份新报告</h2></div>
      <ol className="help-steps">
        <li>先在知识库中选择正确的检索范围。选择“全部可访问文件”会搜索自己的私有资料和公开资料；也可以只勾选指定文件。</li>
        <li>点问答输入框旁的加号，选择 PDF、DOCX 或 PNG、JPEG、WebP 图片。图片会交给已配置的 MinerU 识别文字，核验结果显示识别出的原文片段和差异。</li>
        <li>等待摘要、参数比较和来源显示。单位可安全换算时会先统一单位；知识库明确提供公差或范围时按范围判断。</li>
        <li>点击知识库来源检查原文。PDF 和 DOCX 中可精确定位的差异会生成带批注副本。图片以文字显示差异。</li>
      </ol>
      <div className="help-notice"><strong>保护原文</strong><span>核验生成新的批注副本，不覆盖上传文件。临时文件和结果保留 2 小时，之后自动清理。结果只显示在当前页面，不写入对话历史。扫描 PDF 如果没有可搜索文本层，当前无法精确定位批注。</span></div>
    </section>

    <section className="help-section">
      <div className="help-section-heading"><span>结果说明</span><h2>每种判定代表什么</h2></div>
      <div className="help-status-list">
        {statuses.map(([title, text]) => <div className="help-status" key={title}>
          <strong className={title === '不一致' ? 'is-mismatch' : ''}>{title}</strong><span>{text}</span>
        </div>)}
      </div>
      <p className="help-footnote">系统只在提取到准确报告原文、找到可访问的知识库引句并成功定位数值时添加批注。证据不足时会要求人工确认。</p>
    </section>

    <details className="help-details">
      <summary>支持格式和问答设置</summary>
      <div className="help-detail-content">
        <h3>知识库上传格式</h3>
        <p>以下扩展名来自当前服务端知识库配置。格式被允许上传不代表每个文件都一定能解析，上传进度会显示实际索引结果。</p>
        {supportedTypes.length
          ? <ul className="help-format-list">{supportedTypes.map(type => <li key={type}>{type}</li>)}</ul>
          : <p className="muted">正在读取服务器支持的文件格式。</p>}
        <h3>聊天模型与回答</h3>
        <p>输入问题后，系统按检索范围取回相关片段，并把片段和问题交给所选聊天模型。回答下方的来源卡片可以展开查看引用内容。</p>
        <h3>检索设置</h3>
        <p>向量检索按语义相似度召回内容，全文检索按词语查找，混合检索结合两种结果。重排序模型会在初次召回后重新排列候选片段。推理方式决定回答所用的处理流程。</p>
        <h3>数据保存</h3>
        <p>账号、对话和个人偏好保存在应用数据库。知识库原文件、文本片段和向量保存在新版数据目录。聊天临时核验文件使用独立临时目录，不进入文档集合。</p>
      </div>
    </details>
  </div>
}
