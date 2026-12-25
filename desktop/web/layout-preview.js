/* Offline layout preview for PdfToAll's layout-faithful DOCX output.
 *
 * docx-preview ignores absolute VML text boxes and floating table positions,
 * so layout-mode DOCX files would collapse to a linear stack. This module reads
 * the known subset we generate (VML text boxes with w:txbxContent, floating
 * w:tbl with w:tblpPr, anchored wp:anchor pictures) and renders positioned
 * HTML pages. Anything else returns false and falls back to docx-preview.
 */

const NS = {
  w: 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
  wp: 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
  a: 'http://schemas.openxmlformats.org/drawingml/2006/main',
  r: 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
  v: 'urn:schemas-microsoft-com:vml',
  rel: 'http://schemas.openxmlformats.org/package/2006/relationships',
};
const PX_PER_PT = 96 / 72;

function local(node) {
  return node?.localName || node?.nodeName?.split(':').pop() || '';
}

function kids(node, name) {
  const out = [];
  if (!node) return out;
  for (const child of node.children) {
    if (!name || local(child) === name) out.push(child);
  }
  return out;
}

function first(node, name) {
  if (!node) return null;
  for (const child of node.children) {
    if (local(child) === name) return child;
  }
  return null;
}

function wAttr(node, name) {
  if (!node) return null;
  const value = node.getAttribute(`w:${name}`);
  if (value !== null) return value;
  const nsValue = node.getAttributeNS(NS.w, name);
  if (nsValue !== null && nsValue !== undefined) return nsValue;
  const plain = node.getAttribute(name);
  return plain === '' ? null : plain;
}

function rAttr(node, name) {
  if (!node) return null;
  return (
    node.getAttribute(`r:${name}`) ??
    node.getAttributeNS(NS.r, name) ??
    node.getAttribute(name)
  );
}

function num(value, fallback = 0) {
  const parsed = parseFloat(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function twipsPx(value) {
  return num(value) / 20 * PX_PER_PT;
}

function emuPx(value) {
  return num(value) / 12700 * PX_PER_PT;
}

function ptPx(value) {
  return num(value) * PX_PER_PT;
}

function hexColor(value, fallback = '') {
  if (!value) return fallback;
  let clean = String(value).trim().replace(/^#/, '').toUpperCase();
  if (clean === 'AUTO') return fallback || '#000000';
  if (/^[0-9A-F]{3}$/.test(clean)) clean = clean.split('').map((c) => c + c).join('');
  return /^[0-9A-F]{6}$/.test(clean) ? `#${clean}` : fallback;
}

function fontStack(name) {
  const value = (name || '').trim();
  const quoted = value ? `'${value.replace(/'/g, '')}'` : "'Arial'";
  const lower = value.toLowerCase();
  if (lower.includes('times')) return `${quoted}, 'Liberation Serif', 'Times New Roman', serif`;
  if (lower.includes('courier') || lower.includes('mono')) return `${quoted}, 'Courier New', monospace`;
  if (lower.includes('cambria') || lower.includes('georgia')) return `${quoted}, 'Liberation Serif', serif`;
  return `${quoted}, 'Liberation Sans', Arial, sans-serif`;
}

function parseStyleAttr(text) {
  const props = {};
  for (const part of String(text || '').split(';')) {
    const idx = part.indexOf(':');
    if (idx < 0) continue;
    const key = part.slice(0, idx).trim().toLowerCase();
    const value = part.slice(idx + 1).trim();
    if (key) props[key] = value;
  }
  return props;
}

function boolProp(node) {
  if (!node) return false;
  const val = wAttr(node, 'val');
  return val === null || !['0', 'false', 'off'].includes(String(val).toLowerCase());
}

function maybeRevoke(urls) {
  // Object URLs live for the lifetime of the preview; clear old ones on re-render.
  window.__pdftoallPreviewUrls?.forEach((url) => URL.revokeObjectURL(url));
  window.__pdftoallPreviewUrls = urls;
}

async function relationshipMap(zip) {
  const map = new Map();
  const relFile = zip.file('word/_rels/document.xml.rels');
  if (!relFile) return map;
  const xml = new DOMParser().parseFromString(await relFile.async('string'), 'application/xml');
  for (const rel of xml.getElementsByTagName('Relationship')) {
    const id = rel.getAttribute('Id');
    const target = rel.getAttribute('Target');
    if (id && target) map.set(id, target.replace(/^\/+/, ''));
  }
  return map;
}

function makeImageLoader(zip, rels, urls) {
  const cache = new Map();
  return async (relId) => {
    const target = rels.get(relId);
    if (!target) return null;
    if (cache.has(target)) return cache.get(target);
    const file = zip.file(`word/${target}`) || zip.file(target);
    if (!file) return null;
    const blob = await file.async('blob');
    const url = URL.createObjectURL(blob);
    urls.push(url);
    cache.set(target, url);
    return url;
  };
}

function parseRun(runEl) {
  const rPr = first(runEl, 'rPr');
  const style = {};
  let font = 'Arial';
  if (rPr) {
    const fonts = first(rPr, 'rFonts');
    if (fonts) font = wAttr(fonts, 'ascii') || wAttr(fonts, 'hAnsi') || font;
    if (boolProp(first(rPr, 'b'))) style.fontWeight = '700';
    if (boolProp(first(rPr, 'i'))) style.fontStyle = 'italic';
    if (boolProp(first(rPr, 'u'))) style.textDecoration = 'underline';
    const color = first(rPr, 'color');
    if (color) {
      const val = wAttr(color, 'val');
      if (val && val.toLowerCase() !== 'auto') style.color = hexColor(val, '#000000');
    }
    const charSpacing = first(rPr, 'spacing');
    if (charSpacing) {
      const val = wAttr(charSpacing, 'val');
      if (val && Math.abs(num(val)) > 0.01) style.letterSpacing = `${twipsPx(val)}px`;
    }
    const size = first(rPr, 'sz');
    if (size && wAttr(size, 'val')) style.fontSize = `${num(wAttr(size, 'val')) / 2 * PX_PER_PT}px`;
  }
  style.fontFamily = fontStack(font);
  const text = kids(runEl, 't').map((t) => t.textContent || '').join('');
  return { style, text };
}

function renderParagraph(pEl, css = {}) {
  const pPr = first(pEl, 'pPr');
  const el = document.createElement('div');
  el.className = 'lp-p';
  Object.assign(el.style, css);
  el.style.margin = '0';
  el.style.whiteSpace = 'pre-wrap';
  el.style.boxSizing = 'border-box';
  let align = 'left';
  if (pPr) {
    const spacing = first(pPr, 'spacing');
    if (spacing) {
      const before = wAttr(spacing, 'before');
      const after = wAttr(spacing, 'after');
      if (before) el.style.marginTop = `${twipsPx(before)}px`;
      if (after) el.style.marginBottom = `${twipsPx(after)}px`;
      const line = wAttr(spacing, 'line');
      const rule = wAttr(spacing, 'lineRule') || 'auto';
      if (line) {
        el.style.lineHeight = rule === 'auto'
          ? String(num(line) / 240)
          : `${twipsPx(line)}px`;
      }
    }
    const ind = first(pPr, 'ind');
    if (ind) {
      const left = wAttr(ind, 'left') ?? wAttr(ind, 'start');
      const right = wAttr(ind, 'right') ?? wAttr(ind, 'end');
      if (left) el.style.paddingLeft = `${twipsPx(left)}px`;
      if (right) el.style.paddingRight = `${twipsPx(right)}px`;
      const firstLine = wAttr(ind, 'firstLine');
      if (firstLine) el.style.textIndent = `${twipsPx(firstLine)}px`;
    }
    const jc = first(pPr, 'jc');
    align = wAttr(jc, 'val') || 'left';
  }
  el.style.textAlign = align === 'both' ? 'justify' : align;
  const parts = [];
  for (const child of pEl.children) {
    const name = local(child);
    if (name === 'r') {
      const { style, text } = parseRun(child);
      if (!text) {
        if (first(child, 'br')) parts.push(document.createElement('br'));
        continue;
      }
      const span = document.createElement('span');
      Object.assign(span.style, style);
      span.textContent = text;
      parts.push(span);
    } else if (name === 'hyperlink') {
      for (const run of kids(child, 'r')) {
        const { style, text } = parseRun(run);
        if (!text) continue;
        const span = document.createElement('span');
        Object.assign(span.style, style);
        span.textContent = text;
        parts.push(span);
      }
    } else if (name === 'br') {
      parts.push(document.createElement('br'));
    }
  }
  for (const part of parts) el.appendChild(part);
  if (!el.childNodes.length) el.appendChild(document.createTextNode(''));
  return el;
}

async function addDrawings(pEl, pageEl, loader) {
  for (const drawing of pEl.getElementsByTagNameNS(NS.w, 'drawing')) {
    const wrapper = first(drawing, 'anchor') || first(drawing, 'inline');
    if (!wrapper) continue;
    const isAnchor = local(wrapper) === 'anchor';
    const extent = first(wrapper, 'extent');
    if (!extent) continue;
    const width = emuPx(extent.getAttribute('cx'));
    const heightPx = emuPx(extent.getAttribute('cy'));
    let left = 0;
    let top = 0;
    if (isAnchor) {
      const posH = first(wrapper, 'positionH');
      const posV = first(wrapper, 'positionV');
      const offH = first(posH, 'posOffset') || first(posH, 'pctPosHOffset');
      const offV = first(posV, 'posOffset') || first(posV, 'pctPosVOffset');
      left = emuPx(offH?.textContent);
      top = emuPx(offV?.textContent);
    }
    const blip = wrapper.getElementsByTagNameNS(NS.a, 'blip')[0] || wrapper.getElementsByTagName('a:blip')[0];
    const relId = blip ? rAttr(blip, 'embed') : null;
    const url = relId ? await loader(relId) : null;
    if (!url) continue;
    const img = document.createElement('img');
    img.src = url;
    img.alt = '';
    img.className = 'lp-shape lp-image';
    img.style.left = `${left}px`;
    img.style.top = `${top}px`;
    img.style.width = `${Math.max(width, 1)}px`;
    img.style.height = `${Math.max(heightPx, 1)}px`;
    img.style.zIndex = wrapper.getAttribute('behindDoc') === '1' ? '1' : '4';
    img.style.pointerEvents = 'none';
    img.style.userSelect = 'none';
    pageEl.appendChild(img);
  }
}

function addBulletOvals(pEl, pageEl) {
  const ovals = pEl.getElementsByTagNameNS(NS.v, 'oval');
  for (const oval of ovals) {
    const style = parseStyleAttr(oval.getAttribute('style'));
    const x = num(style['margin-left']);
    const y = num(style['margin-top']);
    const width = num(style.width, 1);
    const height = num(style.height, 1);
    if (oval.getAttribute('filled') !== 't') continue;
    const fill = hexColor(oval.getAttribute('fillcolor'), '#000000');
    if (!fill) continue;
    const dot = document.createElement('div');
    dot.className = 'lp-shape lp-bullet';
    dot.style.left = `${x * PX_PER_PT}px`;
    dot.style.top = `${y * PX_PER_PT}px`;
    dot.style.width = `${Math.max(width, 0.5) * PX_PER_PT}px`;
    dot.style.height = `${Math.max(height, 0.5) * PX_PER_PT}px`;
    dot.style.borderRadius = '50%';
    dot.style.background = fill;
    const zIndex = parseInt(style['z-index'] || '50', 10);
    dot.style.zIndex = String(Number.isFinite(zIndex) ? zIndex : 50);
    dot.style.pointerEvents = 'none';
    dot.style.userSelect = 'none';
    pageEl.appendChild(dot);
  }
}

function addTextboxes(pEl, pageEl) {
  const shapes = pEl.getElementsByTagNameNS(NS.v, 'shape');
  for (const shape of shapes) {
    const style = parseStyleAttr(shape.getAttribute('style'));
    const x = num(style['margin-left']);
    const y = num(style['margin-top']);
    const width = num(style.width, 1);
    const height = num(style.height, 1);
    const textbox = first(shape, 'textbox');
    const content = first(textbox, 'txbxContent');
    if (!content) continue;
    const box = document.createElement('div');
    box.className = 'lp-shape lp-textbox';
    box.style.left = `${x * PX_PER_PT}px`;
    box.style.top = `${y * PX_PER_PT}px`;
    box.style.width = `${Math.max(width, 1) * PX_PER_PT}px`;
    box.style.height = `${Math.max(height, 1) * PX_PER_PT}px`;
    const zIndex = parseInt(style['z-index'] || '10', 10);
    box.style.zIndex = String(Number.isFinite(zIndex) ? Math.max(10, Math.min(10000, zIndex)) : 10);
    if (shape.getAttribute('filled') === 't' && shape.getAttribute('fillcolor')) {
      box.style.background = hexColor(shape.getAttribute('fillcolor'), '');
    }
    for (const child of content.children) {
      const name = local(child);
      if (name === 'p') box.appendChild(renderParagraph(child));
    }
    pageEl.appendChild(box);
  }
}

function borderSpec(tblPr) {
  const borders = first(tblPr, 'tblBorders');
  if (!borders) return '';
  for (const edge of kids(borders)) {
    if (wAttr(edge, 'val') === 'nil' || wAttr(edge, 'val') === 'none') return '';
    const color = hexColor(wAttr(edge, 'color'), '#808080');
    const sz = Math.max(1, num(wAttr(edge, 'sz'), 4) / 8 * PX_PER_PT);
    return `${sz.toFixed(2)}px solid ${color}`;
  }
  return '';
}

function parseTableCell(tcEl) {
  const tcPr = first(tcEl, 'tcPr');
  const data = {
    colspan: 1,
    vMerge: null,
    fill: '',
    padLeft: 0,
    padRight: 0,
    vAlign: 'middle',
    textDirection: '',
    paragraphs: [],
  };
  if (tcPr) {
    const span = first(tcPr, 'gridSpan');
    if (span) data.colspan = Math.max(1, parseInt(wAttr(span, 'val') || '1', 10));
    const vMerge = first(tcPr, 'vMerge');
    if (vMerge) data.vMerge = wAttr(vMerge, 'val') || 'continue';
    const shd = first(tcPr, 'shd');
    if (shd) data.fill = hexColor(wAttr(shd, 'fill'), '');
    const mar = first(tcPr, 'tcMar');
    if (mar) {
      const left = first(mar, 'left');
      const right = first(mar, 'right');
      if (left) data.padLeft = twipsPx(wAttr(left, 'w'));
      if (right) data.padRight = twipsPx(wAttr(right, 'w'));
    }
    const valign = first(tcPr, 'vAlign');
    if (valign) data.vAlign = wAttr(valign, 'val') || 'middle';
    const textDirection = first(tcPr, 'textDirection');
    if (textDirection) data.textDirection = wAttr(textDirection, 'val') || '';
  }
  data.paragraphs = kids(tcEl, 'p');
  return data;
}

function renderTable(tblEl) {
  const tblPr = first(tblEl, 'tblPr');
  if (!tblPr) return null;
  const pos = first(tblPr, 'tblpPr');
  if (!pos) return null;
  const left = twipsPx(wAttr(pos, 'tblpX'));
  const top = twipsPx(wAttr(pos, 'tblpY'));
  const table = document.createElement('table');
  table.className = 'lp-shape lp-table';
  table.style.left = `${left}px`;
  table.style.top = `${top}px`;
  table.style.zIndex = '3';
  const border = borderSpec(tblPr);
  const grid = first(tblEl, 'tblGrid');
  const colWidths = grid
    ? kids(grid, 'gridCol').map((col) => twipsPx(wAttr(col, 'w')))
    : [];
  const totalW = colWidths.reduce((sum, value) => sum + value, 0);
  if (totalW > 0) {
    table.style.width = `${totalW}px`;
    const colgroup = document.createElement('colgroup');
    for (const width of colWidths) {
      const col = document.createElement('col');
      col.style.width = `${width}px`;
      colgroup.appendChild(col);
    }
    table.appendChild(colgroup);
  }

  const rawRows = [];
  for (const trEl of kids(tblEl, 'tr')) {
    const cells = [];
    let col = 0;
    for (const tcEl of kids(trEl, 'tc')) {
      const cell = parseTableCell(tcEl);
      cell.col = col;
      col += cell.colspan;
      cells.push(cell);
    }
    const trPr = first(trEl, 'trPr');
    let rowHeight = 0;
    if (trPr) {
      const trHeight = first(trPr, 'trHeight');
      if (trHeight) rowHeight = twipsPx(wAttr(trHeight, 'val'));
    }
    rawRows.push({ cells, height: rowHeight });
  }
  const cellAt = (r, c) => rawRows[r]?.cells.find((cell) => cell.col === c) || null;
  for (const rawRow of rawRows) {
    for (const cell of rawRow.cells) {
      cell.rowspan = 1;
      cell.skip = false;
    }
  }
  for (let r = 0; r < rawRows.length; r += 1) {
    for (const cell of rawRows[r].cells) {
      if (cell.vMerge === 'restart') {
        let rr = r + 1;
        while (rr < rawRows.length) {
          const below = cellAt(rr, cell.col);
          if (!below || below.vMerge !== 'continue') break;
          below.skip = true;
          cell.rowspan += 1;
          rr += 1;
        }
      }
    }
  }
  for (const rawRow of rawRows) {
    const tr = document.createElement('tr');
    if (rawRow.height > 0) tr.style.height = `${rawRow.height}px`;
    for (const cell of rawRow.cells) {
      if (cell.skip) continue;
      const td = document.createElement('td');
      if (cell.colspan > 1) td.colSpan = cell.colspan;
      if (cell.rowspan > 1) td.rowSpan = cell.rowspan;
      if (cell.fill) td.style.background = cell.fill;
      if (cell.padLeft) td.style.paddingLeft = `${cell.padLeft}px`;
      if (cell.padRight) td.style.paddingRight = `${cell.padRight}px`;
      td.style.verticalAlign = cell.vAlign === 'center' ? 'middle' : (cell.vAlign || 'middle');
      if (border) td.style.border = border;
      if (cell.textDirection === 'btLr' || cell.textDirection === 'tbRl') {
        td.style.position = 'relative';
        const wrap = document.createElement('div');
        wrap.style.position = 'absolute';
        wrap.style.inset = '0';
        wrap.style.display = 'flex';
        wrap.style.alignItems = 'center';
        wrap.style.justifyContent = 'center';
        wrap.style.pointerEvents = 'none';
        const inner = document.createElement('div');
        inner.style.whiteSpace = 'nowrap';
        inner.style.transformOrigin = 'center center';
        inner.style.transform = cell.textDirection === 'btLr' ? 'rotate(-90deg)' : 'rotate(90deg)';
        for (const pEl of cell.paragraphs) {
          inner.appendChild(renderParagraph(pEl, { lineHeight: 'normal' }));
        }
        wrap.appendChild(inner);
        td.appendChild(wrap);
      } else {
        for (const pEl of cell.paragraphs) {
          td.appendChild(renderParagraph(pEl, { lineHeight: 'normal' }));
        }
      }
      tr.appendChild(td);
    }
    table.appendChild(tr);
  }
  return table;
}

function parsePages(xmlDoc) {
  const root = xmlDoc.documentElement;
  const body = first(root, 'body');
  const pages = [];
  if (!body) return pages;
  let items = [];
  for (const child of body.children) {
    const name = local(child);
    if (name === 'sectPr') {
      pages.push({ items, sectPr: child });
      items = [];
      continue;
    }
    if (name === 'p') {
      const pPr = first(child, 'pPr');
      const sectPr = first(pPr, 'sectPr');
      if (sectPr) {
        pages.push({ items, sectPr });
        items = [];
        continue;
      }
    }
    items.push(child);
  }
  if (items.length) pages.push({ items, sectPr: null });
  return pages;
}

function pageSize(sectPr) {
  const pgSz = first(sectPr, 'pgSz');
  if (!pgSz) return { width: 595.28 * PX_PER_PT, height: 841.89 * PX_PER_PT };
  return {
    width: Math.max(72, twipsPx(wAttr(pgSz, 'w') || 11906)),
    height: Math.max(72, twipsPx(wAttr(pgSz, 'h') || 16838)),
  };
}

async function renderLayoutDocument(xmlDoc, zip, container) {
  const urls = [];
  const rels = await relationshipMap(zip);
  const loader = makeImageLoader(zip, rels, urls);
  const pages = parsePages(xmlDoc);
  const host = document.createElement('div');
  host.className = 'lp-pages';
  for (const page of pages) {
    const size = pageSize(page.sectPr);
    const pageEl = document.createElement('section');
    pageEl.className = 'lp-page';
    pageEl.style.width = `${size.width}px`;
    pageEl.style.height = `${size.height}px`;
    for (const item of page.items) {
      const name = local(item);
      if (name === 'p') {
        await addDrawings(item, pageEl, loader);
        addTextboxes(item, pageEl);
        addBulletOvals(item, pageEl);
      } else if (name === 'tbl') {
        const table = renderTable(item);
        if (table) pageEl.appendChild(table);
      }
    }
    host.appendChild(pageEl);
  }
  maybeRevoke(urls);
  container.replaceChildren(host);
  return host;
}

function docxCoreMode(coreXml) {
  if (!coreXml) return null;
  const match = /<cp:category>([^<]*)<\/cp:category>/i.exec(coreXml);
  const value = (match?.[1] || '').trim().toLowerCase();
  if (value.includes('pdftoall docx flow')) return 'flow';
  if (value.includes('pdftoall docx layout')) return 'layout';
  return null;
}

function hasBodyTextOutsideLayoutContainers(xmlDoc) {
  const texts = xmlDoc.getElementsByTagNameNS(NS.w, 't');
  for (const node of texts) {
    if (!(node.textContent || '').trim()) continue;
    let parent = node.parentNode;
    let inLayoutContainer = false;
    while (parent && parent.nodeType === 1) {
      const name = local(parent);
      if (name === 'txbxContent' || name === 'tbl') {
        inLayoutContainer = true;
        break;
      }
      if (name === 'body') break;
      parent = parent.parentNode;
    }
    if (!inLayoutContainer) return true;
  }
  return false;
}

export async function tryRenderLayoutDocx(data, container) {
  if (!window.JSZip) return false;
  const zip = await window.JSZip.loadAsync(data);
  const docFile = zip.file('word/document.xml');
  if (!docFile) return false;
  const documentXml = await docFile.async('string');
  const coreFile = zip.file('docProps/core.xml');
  const explicitMode = docxCoreMode(coreFile ? await coreFile.async('string') : '');
  if (explicitMode === 'flow') return false;
  // A flow DOCX may contain VML furniture (w:pict) or an anchored page
  // background while its body remains ordinary editable paragraphs. Only
  // layout DOX has all body text inside VML textboxes or floating tables.
  const hasText = /<w:t[\s>]/.test(documentXml);
  const hasLayoutConstruct = /w:txbxContent|w:pict|w:tblpPr/.test(documentXml);
  if (explicitMode !== 'layout') {
    if (!hasLayoutConstruct && !(hasText === false && /wp:anchor/.test(documentXml))) return false;
  }
  const xmlDoc = new DOMParser().parseFromString(documentXml, 'application/xml');
  if (xmlDoc.getElementsByTagName('parsererror').length) return false;
  if (explicitMode !== 'layout' && hasBodyTextOutsideLayoutContainers(xmlDoc)) return false;
  await renderLayoutDocument(xmlDoc, zip, container);
  return true;
}
