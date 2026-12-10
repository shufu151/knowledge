import React from 'react'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import 'katex/dist/katex.min.css'

function highlightPlugin(term) {
  // Unified calls a plugin factory with the options, then expects the returned
  // function to transform the syntax tree. Returning another function here
  // makes Unified treat that function as a tree node and crashes ReactMarkdown.
  return tree => {
    let highlighted = false
    const visit = node => {
      if (!node || highlighted) return
      if (node.type === 'text' && typeof node.value === 'string') {
        const position = node.value.toLocaleLowerCase().indexOf(term.toLocaleLowerCase())
        if (position < 0) return
        const before = node.value.slice(0, position)
        const match = node.value.slice(position, position + term.length)
        const after = node.value.slice(position + term.length)
        const replacement = []
        if (before) replacement.push({ type: 'text', value: before })
        replacement.push({
          type: 'element',
          tagName: 'mark',
          properties: {},
          children: [{ type: 'text', value: match }],
        })
        if (after) replacement.push({ type: 'text', value: after })
        if (node.parent) {
          const siblings = node.parent.children
          const index = siblings.indexOf(node)
          siblings.splice(index, 1, ...replacement)
        }
        highlighted = true
        return
      }
      for (const child of node.children || []) {
        child.parent = node
        visit(child)
        if (highlighted) return
      }
    }
    visit(tree)
  }
}

export default function Markdown({ children, highlightTerm }) {
  const rehypePlugins = [[rehypeKatex, { throwOnError: false, strict: 'ignore' }]]
  if (highlightTerm) rehypePlugins.push([highlightPlugin, highlightTerm])
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm, remarkMath]}
      rehypePlugins={rehypePlugins}
    >
      {children || ''}
    </ReactMarkdown>
  )
}
