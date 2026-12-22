/* Offline Markdown preview for the desktop shell.
 *
 * Renders the Markdown emitted by render/markdown.py (CommonMark/GFM subset
 * plus inline HTML alignment/colours and HTML tables with merged cells).
 * No external library is needed; the parser is intentionally small and safe:
 * text is escaped, raw HTML is filtered to a small whitelist, only data/http
 * images and http/https/mailto links are allowed.
 */

const INLINE_HTML_TAGS = new Set(['u', 'span', 'strong', 'em', 'code', 'br']);
const RAW_HTML_TAGS = new Set([
  'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'colgroup', 'col',
  'strong', 'em', 'u', 'span', 'code', 'br', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'div',
]);
const SAFE_STYLE = /^(?:(?:color|background-color)\s*:\s*#[0-9a-fA-F]{6}\s*;?|border-collapse\s*:\s*collapse\s*;?|width\s*:\s*\d+(?:\.\d+)?%\s*;?)$/;
const ESCAPABLE = new Set('\\`*_{}[]()#+-.!|<>~');

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function escapeAttr(value) {
  return escapeHtml(value).replace(/'/g, '&#39;');
}

function findClosing(text, start, delimiter) {
  let index = start;
  while (index < text.length) {
    if (text[index] === '\\') {
      index += 2;
      continue;
    }
    if (text[index] === '`') {
      const ticks = /^`+/.exec(text.slice(index))[0];
      const closeTicks = text.indexOf(ticks, index + ticks.length);
      if (closeTicks >= 0) {
        index = closeTicks + ticks.length;
        continue;
      }
    }
    if (text.startsWith(delimiter, index)) return index;
    index += 1;
  }
  return -1;
}

function parseInlineMarkdown(text) {
  let out = '';
  let index = 0;
  while (index < text.length) {
    const ch = text[index];
    if (ch === '\\' && index + 1 < text.length && ESCAPABLE.has(text[index + 1])) {
      out += escapeHtml(text[index + 1]);
      index += 2;
      continue;
    }
    if (ch === '`') {
      const ticks = /^`+/.exec(text.slice(index))[0];
      const close = text.indexOf(ticks, index + ticks.length);
      if (close >= 0) {
        out += `<code>${escapeHtml(text.slice(index + ticks.length, close))}</code>`;
        index = close + ticks.length;
        continue;
      }
    }
    if (ch === '!' && text[index + 1] === '[') {
      const match = /^!\[([^\]]*)\]\(([^)]+)\)/.exec(text.slice(index));
      if (match) {
        const url = match[2].trim();
        if (/^(?:data:image\/[a-z0-9.+-]+;base64,|https?:\/\/|\/|\.\.?\/)/i.test(url)) {
          out += `<img src="${escapeAttr(url)}" alt="${escapeAttr(match[1])}">`;
          index += match[0].length;
          continue;
        }
      }
    }
    if (ch === '[') {
      const match = /^\[([^\]]+)\]\(([^)\s]+)\)/.exec(text.slice(index));
      if (match) {
        const url = match[2].trim();
        if (/^(?:https?:\/\/|mailto:|#|\/|\.\.?\/)/i.test(url)) {
          out += `<a href="${escapeAttr(url)}" target="_blank" rel="noopener noreferrer">${parseInlineMarkdown(match[1])}</a>`;
          index += match[0].length;
          continue;
        }
      }
    }
    if (ch === '<') {
      const tagMatch = /^<(\/?)([a-zA-Z][a-zA-Z0-9]*)([^>]*)>/.exec(text.slice(index));
      if (tagMatch) {
        const closing = tagMatch[1] === '/';
        const name = tagMatch[2].toLowerCase();
        const attrs = tagMatch[3] || '';
        if (INLINE_HTML_TAGS.has(name)) {
          if (closing) {
            if (name !== 'br') {
              out += `</${name}>`;
              index += tagMatch[0].length;
              continue;
            }
          } else if (name === 'br') {
            out += '<br>';
            index += tagMatch[0].length;
            continue;
          } else if (name === 'u' || name === 'strong' || name === 'em' || name === 'code') {
            if (!/\S/.test(attrs)) {
              out += `<${name}>`;
              index += tagMatch[0].length;
              continue;
            }
          } else if (name === 'span') {
            const styleMatch = /style\s*=\s*"([^"]*)"/.exec(attrs);
            if (styleMatch && /^color:\s*#[0-9a-fA-F]{6};?$/.test(styleMatch[1].trim())) {
              out += `<span style="color:${styleMatch[1].split(':')[1].trim().replace(/;$/, '')}">`;
              index += tagMatch[0].length;
              continue;
            }
          }
        }
      }
    }
    if (ch === '*') {
      const runLength = /^\*{1,3}/.exec(text.slice(index))[0].length;
      const delimiter = '*'.repeat(runLength);
      const close = findClosing(text, index + runLength, delimiter);
      if (close > index + runLength) {
        const inner = parseInlineMarkdown(text.slice(index + runLength, close));
        if (runLength === 3) out += `<strong><em>${inner}</em></strong>`;
        else if (runLength === 2) out += `<strong>${inner}</strong>`;
        else out += `<em>${inner}</em>`;
        index = close + runLength;
        continue;
      }
    }
    if (ch === '\n') {
      out += ' ';
      index += 1;
      continue;
    }
    out += escapeHtml(ch);
    index += 1;
  }
  return out;
}

function sanitizeStyle(value) {
  const clean = String(value || '').trim();
  if (!clean) return '';
  const parts = clean.split(';').map((part) => part.trim()).filter(Boolean);
  const kept = parts.filter((part) => SAFE_STYLE.test(part));
  return kept.length ? `${kept.join('; ')};` : '';
}

function sanitizeFragment(root) {
  for (const node of [...root.childNodes]) {
    if (node.nodeType === Node.TEXT_NODE) continue;
    if (node.nodeType !== Node.ELEMENT_NODE) {
      node.remove();
      continue;
    }
    const tag = node.tagName.toLowerCase();
    if (!RAW_HTML_TAGS.has(tag)) {
      node.remove();
      continue;
    }
    sanitizeFragment(node);
    for (const attr of [...node.attributes]) {
      const name = attr.name.toLowerCase();
      let keep = false;
      if (name === 'align') keep = ['left', 'center', 'right', 'justify'].includes(attr.value);
      else if (name === 'colspan' || name === 'rowspan') keep = /^\d+$/.test(attr.value);
      else if (name === 'border' || name === 'cellspacing' || name === 'cellpadding') keep = /^\d+$/.test(attr.value);
      else if (name === 'style') {
        const style = sanitizeStyle(attr.value);
        if (style) node.setAttribute('style', style);
        else node.removeAttribute(attr.name);
        continue;
      } else if (name === 'class') keep = attr.value === 'md-page-break';
      if (!keep) node.removeAttribute(attr.name);
    }
  }
}

function rawHtmlFragment(html) {
  const template = document.createElement('template');
  template.innerHTML = html;
  sanitizeFragment(template.content);
  return template.content;
}

function splitPipeRow(line) {
  let value = String(line).trim();
  if (value.startsWith('|')) value = value.slice(1);
  if (value.endsWith('|') && !value.endsWith('\\|')) value = value.slice(0, -1);
  const cells = [];
  let current = '';
  let mode = '';
  for (let i = 0; i < value.length; i += 1) {
    const ch = value[i];
    if (ch === '\\' && i + 1 < value.length) {
      current += ch + value[i + 1];
      i += 1;
      continue;
    }
    if (ch === '`') {
      const ticks = /^`+/.exec(value.slice(i))[0];
      mode = mode === ticks ? '' : (mode || ticks);
      current += ticks;
      i += ticks.length - 1;
      continue;
    }
    if (ch === '|' && !mode) {
      cells.push(current.trim());
      current = '';
      continue;
    }
    current += ch;
  }
  cells.push(current.trim());
  return cells;
}

function isSeparatorRow(line) {
  if (!line || !line.includes('-')) return false;
  const cells = splitPipeRow(line);
  return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell.trim()));
}

function renderPipeTable(lines, start) {
  const header = splitPipeRow(lines[start]);
  const separator = splitPipeRow(lines[start + 1]);
  const aligns = separator.map((cell) => {
    const value = cell.trim();
    if (value.startsWith(':') && value.endsWith(':')) return 'center';
    if (value.endsWith(':')) return 'right';
    if (value.startsWith(':')) return 'left';
    return '';
  });
  const table = document.createElement('table');
  table.className = 'md-table';
  const thead = document.createElement('thead');
  const headRow = document.createElement('tr');
  header.forEach((cell, index) => {
    const th = document.createElement('th');
    if (aligns[index]) th.style.textAlign = aligns[index];
    th.innerHTML = parseInlineMarkdown(cell);
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement('tbody');
  let index = start + 2;
  while (index < lines.length && lines[index].trim().startsWith('|')) {
    const cells = splitPipeRow(lines[index]);
    const tr = document.createElement('tr');
    for (let c = 0; c < header.length; c += 1) {
      const td = document.createElement('td');
      if (aligns[c]) td.style.textAlign = aligns[c];
      td.innerHTML = parseInlineMarkdown(cells[c] || '');
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
    index += 1;
  }
  table.appendChild(tbody);
  return { table, nextIndex: index };
}

function renderInlineLines(lines) {
  const parts = [];
  for (const line of lines) {
    parts.push(parseInlineMarkdown(line.text));
    if (line.hard) parts.push('<br>');
  }
  return parts.join('');
}

function isBlockStart(lines, index) {
  const line = lines[index];
  const trimmed = line.trim();
  if (!trimmed) return true;
  if (/^#{1,6}\s+/.test(trimmed)) return true;
  if (/^```/.test(trimmed)) return true;
  if (/^[-*+]\s+/.test(trimmed)) return true;
  if (/^\d+[.)]\s+/.test(trimmed)) return true;
  if (trimmed.startsWith('|')) return true;
  if (trimmed.startsWith('<table') || trimmed.startsWith('<div class="md-page-break"')) return true;
  if (/^<h[1-6]\s+align="/.test(trimmed) || /^<p\s+align="/.test(trimmed)) return true;
  return false;
}

function parseMarkdown(markdown) {
  const lines = String(markdown || '').replace(/\r\n?/g, '\n').split('\n');
  const fragment = document.createDocumentFragment();
  let index = 0;
  while (index < lines.length) {
    const raw = lines[index];
    const trimmed = raw.trim();
    if (!trimmed) {
      index += 1;
      continue;
    }
    if (trimmed.startsWith('```')) {
      const codeLines = [];
      index += 1;
      while (index < lines.length && !lines[index].trim().startsWith('```')) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      const pre = document.createElement('pre');
      const code = document.createElement('code');
      code.textContent = codeLines.join('\n');
      pre.appendChild(code);
      fragment.appendChild(pre);
      continue;
    }
    if (trimmed.startsWith('<table')) {
      const htmlLines = [];
      while (index < lines.length) {
        htmlLines.push(lines[index]);
        if (lines[index].includes('</table>')) {
          index += 1;
          break;
        }
        index += 1;
      }
      fragment.appendChild(rawHtmlFragment(htmlLines.join('\n')));
      continue;
    }
    if (trimmed.startsWith('<div class="md-page-break"')) {
      const div = document.createElement('div');
      div.className = 'md-page-break';
      fragment.appendChild(div);
      index += 1;
      continue;
    }
    if (/^<(?:h[1-6]|p)\s+align="/.test(trimmed)) {
      fragment.appendChild(rawHtmlFragment(trimmed));
      index += 1;
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(trimmed);
    if (heading) {
      const level = Math.min(6, heading[1].length);
      const el = document.createElement(`h${level}`);
      el.innerHTML = parseInlineMarkdown(heading[2].replace(/\s+#+\s*$/, ''));
      fragment.appendChild(el);
      index += 1;
      continue;
    }
    if (trimmed.startsWith('|') && index + 1 < lines.length && isSeparatorRow(lines[index + 1].trim())) {
      const { table, nextIndex } = renderPipeTable(lines, index);
      fragment.appendChild(table);
      index = nextIndex;
      continue;
    }
    if (/^[-*+]\s+/.test(trimmed)) {
      const list = document.createElement('ul');
      while (index < lines.length) {
        const item = /^[-*+]\s+(.*)$/.exec(lines[index].trim());
        if (!item) break;
        const li = document.createElement('li');
        li.innerHTML = parseInlineMarkdown(item[1]);
        list.appendChild(li);
        index += 1;
      }
      fragment.appendChild(list);
      continue;
    }
    const ordered = /^(\d+)[.)]\s+(.*)$/.exec(trimmed);
    if (ordered) {
      const list = document.createElement('ol');
      const start = parseInt(ordered[1], 10);
      if (Number.isFinite(start) && start !== 1) list.start = start;
      while (index < lines.length) {
        const item = /^(\d+)[.)]\s+(.*)$/.exec(lines[index].trim());
        if (!item) break;
        const li = document.createElement('li');
        li.value = parseInt(item[1], 10);
        li.innerHTML = parseInlineMarkdown(item[2]);
        list.appendChild(li);
        index += 1;
      }
      fragment.appendChild(list);
      continue;
    }
    const paragraphLines = [];
    while (index < lines.length && lines[index].trim() && !isBlockStart(lines, index)) {
      const lineRaw = lines[index];
      const hard = / {2,}$/.test(lineRaw);
      paragraphLines.push({ text: lineRaw.trim().replace(/ {2,}$/, ''), hard });
      index += 1;
    }
    if (!paragraphLines.length) {
      // Block-start character that was not matched above: consume as paragraph.
      paragraphLines.push({ text: lines[index].trim(), hard: false });
      index += 1;
    }
    const p = document.createElement('p');
    p.innerHTML = renderInlineLines(paragraphLines);
    fragment.appendChild(p);
  }
  return fragment;
}

export function renderMarkdownPreview(markdown, container) {
  const host = document.createElement('article');
  host.className = 'md-preview';
  host.appendChild(parseMarkdown(markdown));
  container.replaceChildren(host);
}
