import { Database, HelpCircle, MessageSquare, Settings, Users } from 'lucide-react'

const displayConversationName = name => name.replace(/^Untitled(?= - |$)/, '未命名对话')
const reasoningLabels = { simple: '简单问答', complex: '多步推理', react: '边推理边执行', rewoo: '先规划再执行' }
const reasoningLabel = id => reasoningLabels[id.toLowerCase()] || '其他推理方式'
const defaultPreferences = {
  retrieval_mode: 'hybrid', num_retrieval: 10, mmr: false, prioritize_table: false,
  use_reranking: false, use_llm_reranking: false, reranking_llm: '',
  language: 'zh', reasoning: 'simple', max_context_length: 32000,
  history_turns: 5, citation: 'highlight', mindmap: false,
  chat_model: '', embedding_model: '', reranking_model: '',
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

export { displayConversationName, reasoningLabel, defaultPreferences, sections, pageFromLocation, followUpQuestions }
