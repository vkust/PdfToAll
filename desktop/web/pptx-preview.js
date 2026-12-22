/* Offline visual PPTX preview.
 *
 * Parses the OOXML package directly (JSZip is already bundled): reads slide
 * size/order, slide XML, relationships, media pictures and DrawingML tables.
 * Each slide is drawn as a positioned HTML canvas with the real text boxes,
 * pictures, fills, borders and table merges/vertical headers. Falls back to
 * the simple text-only list in app.js when the package cannot be parsed.
 */

const NS_P = 'http://schemas.openxmlformats.org/presentationml/2006/main';
const NS_A = 'http://schemas.openxmlformats.org/drawingml/2006/main';
const NS_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const EMU_PER_PX = 914400 / 96;
const MAX_RENDER_SLIDES = 120;
const MIME_BY_EXT = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  bmp: 'image/bmp',
  svg: 'image/svg+xml',
  webp: 'image/webp',
  emf: 'image/x-emf',
  wmf: 'image/x-wmf',
};

function local(node) {
  return node?.localName || node?.nodeName?.split(':').pop() || '';
}

function child(node, name) {
  if (!node) return null;
  for (const item of node.children || []) {
    if (local(item) === name) return item;
  }
  return null;
}

function childrenNamed(node, name) {
  const out = [];
  if (!node) return out;
  for (const item of node.children || []) {
    if (local(item) === name) out.push(item);
  }
  return out;
}

function attr(node, name) {
  if (!node) return null;
  const value = node.getAttribute(name);
  return value === null ? null : value;
}

function parseXml(text) {
  return new DOMParser().parseFromString(text, 'application/xml');
}

function relsFor(zip, partPath) {
  const slash = partPath.lastIndexOf('/');
  const dir = slash >= 0 ? partPath.slice(0, slash + 1) : '';
  const base = slash >= 0 ? partPath.slice(slash + 1) : partPath;
  return `${dir}_rels/${base}.rels`;
}

function resolveTarget(basePart, target) {
  const slash = basePart.lastIndexOf('/');
  const dirParts = (slash >= 0 ? basePart.slice(0, slash) : '').split('/').filter(Boolean);
  const parts = String(target || '').replace(/\\/g, '/').split('/');
  for (const part of parts) {
    if (!part || part === '.') continue;
    if (part === '..') dirParts.pop();
    else dirParts.push(part);
  }
  return dirParts.join('/');
}

async function readRels(zip, partPath) {
  const map = new Map();
  const file = zip.file(relsFor(zip, partPath));
  if (!file) return map;
  const xml = parseXml(await file.async('string'));
  for (const rel of xml.getElementsByTagNameNS('*', 'Relationship')) {
    const id = rel.getAttribute('Id');
    const target = rel.getAttribute('Target');
    const type = rel.getAttribute('Type') || '';
    if (!id || !target) continue;
    if (type.endsWith('/image')) {
      map.set(id, resolveTarget(partPath, target));
    } else if (type.endsWith('/slide') || type.endsWith('/slideLayout') || type.endsWith('/slideMaster')) {
      map.set(id, resolveTarget(partPath, target));
    } else {
      map.set(id, resolveTarget(partPath, target));
    }
  }
  return map;
}

function emuToPx(value) {
  return Number(value || 0) / EMU_PER_PX;
}

function ptToPx(value) {
  return Number(value || 0) * (96 / 72);
}

function colorFromNode(node, fallback = '#000000') {
  if (!node) return fallback;
  const srgb = node.getElementsByTagNameNS('*', 'srgbClr')[0];
  if (srgb && srgb.getAttribute('val')) {
    const val = srgb.getAttribute('val').trim().toUpperCase();
    if (/^[0-9A-F]{6}$/.test(val)) return `#${val}`;
  }
  return fallback;
}

function fillColor(parent) {
  if (!parent) return '';
  const solid = child(parent, 'solidFill');
  if (solid) return colorFromNode(solid, '') || '';
  const grad = child(parent, 'gradFill');
  if (grad) {
    const stop = grad.getElementsByTagNameNS('*', 'srgbClr')[0];
    if (stop && stop.getAttribute('val')) return `#${stop.getAttribute('val')}`;
  }
  return '';
}

function borderFromTcPr(tcPr, side) {
  const line = child(tcPr, `ln${side}`);
  if (!line) return null;
  const fill = child(line, 'solidFill');
  if (!fill) return null;
  const color = colorFromNode(fill, '#000000');
  const widthEmu = Number(attr(line, 'w') || 9525);
  return { color, width: Math.max(0.75, emuToPx(widthEmu)) };
}

function parseRun(runEl) {
  const rPr = child(runEl, 'rPr');
  const style = {};
  let text = '';
  for (const t of childrenNamed(runEl, 't')) text += t.textContent || '';
  if (rPr) {
    const sz = parseFloat(attr(rPr, 'sz') || '');
    if (sz > 0) style.fontSize = `${ptToPx(sz / 100)}px`;
    const b = attr(rPr, 'b');
    if (b === '1' || b === 'true') style.fontWeight = '700';
    const i = attr(rPr, 'i');
    if (i === '1' || i === 'true') style.fontStyle = 'italic';
    const u = attr(rPr, 'u');
    if (u && u !== 'none') style.textDecoration = 'underline';
    const latin = child(rPr, 'latin') || child(rPr, 'cs');
    if (latin && attr(latin, 'typeface')) style.fontFamily = fontFamily(attr(latin, 'typeface'));
    const ea = child(rPr, 'ea');
    if (ea && attr(ea, 'typeface') && !style.fontFamily) style.fontFamily = fontFamily(attr(ea, 'typeface'));
    const fill = fillColor(rPr);
    if (fill) style.color = fill;
  }
  return { style, text };
}

function fontFamily(name) {
  const clean = String(name || '').replace(/"/g, '');
  const quoted = clean.includes(' ') ? `'${clean}'` : clean;
  return `${quoted}, 'Times New Roman', 'Liberation Serif', serif`;
}

function renderTextBody(txBody, defaults = {}) {
  const wrap = document.createElement('div');
  wrap.className = 'pp-textbody';
  const bodyPr = child(txBody, 'bodyPr');
  const paragraphs = childrenNamed(txBody, 'p');
  const fallbackSize = defaults.fontSize || ptToPx(18);
  const fallbackColor = defaults.color || '#000000';
  let hasContent = false;
  for (const pEl of paragraphs) {
    const pPr = child(pEl, 'pPr');
    const para = document.createElement('div');
    para.className = 'pp-p';
    let paraSize = 0;
    if (pPr) {
      const algn = attr(pPr, 'algn');
      if (algn === 'ctr') para.style.textAlign = 'center';
      else if (algn === 'r') para.style.textAlign = 'right';
      else if (algn === 'just' || algn === 'dist') para.style.textAlign = 'justify';
      else para.style.textAlign = 'left';
      const lnSpc = child(pPr, 'lnSpc');
      if (lnSpc) {
        const pct = child(lnSpc, 'spcPct');
        const pts = child(lnSpc, 'spcPts');
        if (pct && attr(pct, 'val')) para.style.lineHeight = String(Number(attr(pct, 'val')) / 100000);
        else if (pts && attr(pts, 'val')) para.style.lineHeight = `${ptToPx(Number(attr(pts, 'val')) / 100)}px`;
      }
      const spcBef = child(pPr, 'spcBef');
      if (spcBef) {
        const pts = child(spcBef, 'spcPts');
        if (pts && attr(pts, 'val')) para.style.marginTop = `${ptToPx(Number(attr(pts, 'val')) / 100)}px`;
        const pct = child(spcBef, 'spcPct');
        if (pct && attr(pct, 'val')) para.style.marginTop = `${(Number(attr(pct, 'val')) / 100000) * fallbackSize}px`;
      }
      const spcAft = child(pPr, 'spcAft');
      if (spcAft) {
        const pts = child(spcAft, 'spcPts');
        if (pts && attr(pts, 'val')) para.style.marginBottom = `${ptToPx(Number(attr(pts, 'val')) / 100)}px`;
      }
      const marL = parseFloat(attr(pPr, 'marL') || '');
      if (Number.isFinite(marL) && marL > 0) para.style.marginLeft = `${emuToPx(marL)}px`;
      const indent = parseFloat(attr(pPr, 'indent') || '');
      if (Number.isFinite(indent) && indent !== 0) para.style.textIndent = `${emuToPx(indent)}px`;
    }
    let pText = '';
    for (const node of pEl.children) {
      const name = local(node);
      if (name === 'r' || name === 'fld') {
        const { style, text } = parseRun(node);
        if (!text) continue;
        pText += text;
        hasContent = true;
        const span = document.createElement('span');
        Object.assign(span.style, style);
        if (!style.fontSize) span.style.fontSize = `${fallbackSize}px`;
        if (!style.color) span.style.color = fallbackColor;
        span.textContent = text;
        const runSize = parseFloat(span.style.fontSize) || 0;
        if (runSize > paraSize) paraSize = runSize;
        para.appendChild(span);
      } else if (name === 'br') {
        pText += '\n';
        hasContent = true;
        para.appendChild(document.createElement('br'));
      }
    }
    if (!pText && !para.childNodes.length) {
      // Keep explicit empty paragraphs only when they have a size.
      if (paragraphs.length > 1) para.style.minHeight = '0.6em';
    }
    // Match the paragraph strut to the largest run: the inherited 18pt
    // fallback otherwise makes the line box taller than the exact PPTX
    // line spacing when runs are smaller than 18pt.
    para.style.fontSize = `${paraSize || fallbackSize}px`;
    wrap.appendChild(para);
  }
  return { wrap, bodyPr, hasContent };
}

function applyBodyStyle(el, bodyPr, { defaultSize = 18 } = {}) {
  const lIns = bodyPr ? emuToPx(attr(bodyPr, 'lIns') || 91440) : 0.1 * 96;
  const rIns = bodyPr ? emuToPx(attr(bodyPr, 'rIns') || 91440) : 0.1 * 96;
  const tIns = bodyPr ? emuToPx(attr(bodyPr, 'tIns') || 45720) : 0.05 * 96;
  const bIns = bodyPr ? emuToPx(attr(bodyPr, 'bIns') || 45720) : 0.05 * 96;
  el.style.padding = `${tIns}px ${rIns}px ${bIns}px ${lIns}px`;
  el.style.fontSize = `${ptToPx(defaultSize)}px`;
  el.style.fontFamily = "'Times New Roman', 'Liberation Serif', serif";
  el.style.color = '#000000';
  el.style.lineHeight = '1.0';
  const anchor = attr(bodyPr, 'anchor') || 't';
  el.style.display = 'flex';
  el.style.flexDirection = 'column';
  el.style.justifyContent = anchor === 'ctr' ? 'center' : anchor === 'b' ? 'flex-end' : 'flex-start';
  const wrap = attr(bodyPr, 'wrap');
  el.style.whiteSpace = wrap === 'none' ? 'pre' : 'pre-wrap';
  el.style.overflow = 'visible';
}

function xfrmOf(el) {
  const xfrm = child(el, 'xfrm');
  if (!xfrm) return null;
  const off = child(xfrm, 'off');
  const ext = child(xfrm, 'ext');
  if (!off || !ext) return null;
  return {
    x: emuToPx(attr(off, 'x')),
    y: emuToPx(attr(off, 'y')),
    w: emuToPx(attr(ext, 'cx')),
    h: emuToPx(attr(ext, 'cy')),
    rot: Number(attr(xfrm, 'rot') || 0) / 60000,
  };
}

function defaultPlaceholderBox(ph, slideW, slideH) {
  const type = (attr(ph, 'type') || 'body').toLowerCase();
  if (type === 'title' || type === 'ctrtitle') {
    return { x: slideW * 0.07, y: slideH * 0.08, w: slideW * 0.86, h: slideH * 0.2 };
  }
  if (type === 'subtitle' || type === 'body') {
    return { x: slideW * 0.12, y: slideH * 0.34, w: slideW * 0.76, h: slideH * 0.3 };
  }
  return { x: slideW * 0.08, y: slideH * 0.08, w: slideW * 0.84, h: slideH * 0.5 };
}

function renderTextShape(spEl, slideW, slideH) {
  const spPr = child(spEl, 'spPr');
  const txBody = child(spEl, 'txBody');
  if (!txBody) return null;
  const ph = child(child(child(spEl, 'nvSpPr'), 'nvPr'), 'ph');
  let box = spPr ? xfrmOf(spPr) : null;
  if (!box || !box.w || !box.h) {
    if (!ph) return null;
    box = defaultPlaceholderBox(ph, slideW, slideH);
  }
  const { wrap, bodyPr, hasContent } = renderTextBody(txBody, {
    fontSize: ptToPx(ph && /title/i.test(attr(ph, 'type') || '') ? 36 : 18),
  });
  if (!hasContent && !wrap.textContent.trim()) return null;
  const boxEl = document.createElement('div');
  boxEl.className = 'pp-box pp-text';
  boxEl.style.left = `${box.x}px`;
  boxEl.style.top = `${box.y}px`;
  boxEl.style.width = `${Math.max(1, box.w)}px`;
  boxEl.style.height = `${Math.max(1, box.h)}px`;
  if (box.rot) {
    boxEl.style.transform = `rotate(${box.rot}deg)`;
    boxEl.style.transformOrigin = 'center center';
  }
  const fill = fillColor(spPr);
  if (fill) boxEl.style.background = fill;
  if (ph) {
    const type = (attr(ph, 'type') || '').toLowerCase();
    if (/title/.test(type)) boxEl.style.fontWeight = '700';
  }
  applyBodyStyle(boxEl, bodyPr, { defaultSize: 18 });
  if (boxEl.style.justifyContent === 'flex-start') boxEl.style.justifyContent = 'flex-start';
  if (ph && /title/i.test(attr(ph, 'type') || '')) {
    boxEl.style.fontSize = `${ptToPx(36)}px`;
    boxEl.style.fontWeight = '700';
  }
  boxEl.appendChild(wrap);
  return boxEl;
}

async function blobUrlFor(zip, path, cache) {
  if (cache.has(path)) return cache.get(path);
  const file = zip.file(path);
  if (!file) {
    cache.set(path, '');
    return '';
  }
  const bytes = await file.async('uint8array');
  const ext = (path.split('.').pop() || '').toLowerCase();
  const url = URL.createObjectURL(new Blob([bytes], { type: MIME_BY_EXT[ext] || 'application/octet-stream' }));
  cache.set(path, url);
  return url;
}

async function renderPicture(picEl, rels, zip, imageCache) {
  const spPr = child(picEl, 'spPr');
  const box = spPr ? xfrmOf(spPr) : null;
  if (!box || !box.w || !box.h) return null;
  const blip = picEl.getElementsByTagNameNS('*', 'blip')[0];
  const rid = blip ? (blip.getAttributeNS(NS_R, 'embed') || blip.getAttribute('r:embed')) : '';
  if (!rid) return null;
  const path = rels.get(rid);
  if (!path) return null;
  const url = await blobUrlFor(zip, path, imageCache);
  if (!url) return null;
  const img = document.createElement('img');
  img.src = url;
  img.className = 'pp-box pp-pic';
  img.style.left = `${box.x}px`;
  img.style.top = `${box.y}px`;
  img.style.width = `${Math.max(1, box.w)}px`;
  img.style.height = `${Math.max(1, box.h)}px`;
  if (box.rot) {
    img.style.transform = `rotate(${box.rot}deg)`;
    img.style.transformOrigin = 'center center';
  }
  img.draggable = false;
  return img;
}

function parseTableCell(tcEl, meta = {}) {
  const tcPr = child(tcEl, 'tcPr');
  const txBody = child(tcEl, 'txBody');
  const { wrap, bodyPr, hasContent } = renderTextBody(txBody || document.createElement('div'), {
    fontSize: ptToPx(11),
  });
  const cell = {
    colSpan: Math.max(1, parseInt(attr(tcEl, 'gridSpan') || '1', 10) || 1),
    rowSpan: Math.max(1, parseInt(attr(tcEl, 'rowSpan') || '1', 10) || 1),
    hMerge: attr(tcEl, 'hMerge') === '1' || attr(tcEl, 'hMerge') === 'true',
    vMerge: attr(tcEl, 'vMerge') === '1' || attr(tcEl, 'vMerge') === 'true',
    wrap,
    bodyPr,
    hasContent,
    fill: '',
    borders: {},
    vert: '',
    marL: 0,
    marR: 0,
    marT: 0,
    marB: 0,
    anchor: 'ctr',
  };
  if (tcPr) {
    cell.fill = fillColor(tcPr);
    cell.vert = attr(tcPr, 'vert') || '';
    cell.anchor = attr(tcPr, 'anchor') || 'ctr';
    cell.marL = emuToPx(attr(tcPr, 'marL') || 91440);
    cell.marR = emuToPx(attr(tcPr, 'marR') || 91440);
    cell.marT = emuToPx(attr(tcPr, 'marT') || 45720);
    cell.marB = emuToPx(attr(tcPr, 'marB') || 45720);
    for (const side of ['L', 'R', 'T', 'B']) {
      const border = borderFromTcPr(tcPr, side);
      if (border) cell.borders[side] = border;
    }
  }
  return cell;
}

function renderTableFrame(frameEl) {
  const xfrm = child(frameEl, 'xfrm');
  if (!xfrm) return null;
  const off = child(xfrm, 'off');
  const ext = child(xfrm, 'ext');
  if (!off || !ext) return null;
  const x = emuToPx(attr(off, 'x'));
  const y = emuToPx(attr(off, 'y'));
  const w = emuToPx(attr(ext, 'cx'));
  const h = emuToPx(attr(ext, 'cy'));
  const tbl = frameEl.getElementsByTagNameNS('*', 'tbl')[0];
  if (!tbl) return null;
  const gridEl = child(tbl, 'tblGrid');
  const gridCols = gridEl ? childrenNamed(gridEl, 'gridCol').map((c) => emuToPx(attr(c, 'w'))) : [];
  const gridTotal = gridCols.reduce((sum, value) => sum + value, 0) || 1;
  const trEls = childrenNamed(tbl, 'tr');
  if (!trEls.length) return null;
  const rowHeights = trEls.map((tr) => emuToPx(attr(tr, 'h') || 0));
  const rowTotal = rowHeights.reduce((sum, v) => sum + v, 0) || h;

  const table = document.createElement('table');
  table.className = 'pp-table';
  table.style.width = `${w}px`;
  table.style.height = `${h}px`;
  table.style.tableLayout = 'fixed';
  table.style.borderCollapse = 'collapse';
  table.style.borderSpacing = '0';
  const colgroup = document.createElement('colgroup');
  for (const colW of gridCols) {
    const col = document.createElement('col');
    col.style.width = `${(colW / gridTotal) * w}px`;
    colgroup.appendChild(col);
  }
  table.appendChild(colgroup);
  const tbody = document.createElement('tbody');
  trEls.forEach((trEl, rowIndex) => {
    const tr = document.createElement('tr');
    const rowH = rowHeights[rowIndex] > 0 ? rowHeights[rowIndex] : h / trEls.length;
    tr.style.height = `${(rowH / rowTotal) * h}px`;
    for (const tcEl of childrenNamed(trEl, 'tc')) {
      const cell = parseTableCell(tcEl);
      if (cell.hMerge || cell.vMerge) continue;
      const td = document.createElement('td');
      if (cell.colSpan > 1) td.colSpan = cell.colSpan;
      if (cell.rowSpan > 1) td.rowSpan = cell.rowSpan;
      td.style.verticalAlign = cell.anchor === 'b' ? 'bottom' : cell.anchor === 't' ? 'top' : 'middle';
      td.style.padding = `${cell.marT}px ${cell.marR}px ${cell.marB}px ${cell.marL}px`;
      td.style.boxSizing = 'border-box';
      td.style.overflow = 'hidden';
      if (cell.fill) td.style.background = cell.fill;
      for (const [side, cssSide] of [
        ['L', 'borderLeft'],
        ['R', 'borderRight'],
        ['T', 'borderTop'],
        ['B', 'borderBottom'],
      ]) {
        const b = cell.borders[side];
        if (b) td.style[cssSide] = `${Math.max(1, b.width)}px solid ${b.color}`;
        else td.style[cssSide] = 'none';
      }
      td.style.fontSize = `${ptToPx(11)}px`;
      td.style.color = '#000000';
      td.style.lineHeight = '1.12';
      if (cell.vert) {
        td.style.position = 'relative';
        const wrap = document.createElement('div');
        wrap.className = 'pp-vtext';
        wrap.style.position = 'absolute';
        wrap.style.inset = `${cell.marT}px ${cell.marR}px ${cell.marB}px ${cell.marL}px`;
        wrap.style.display = 'flex';
        wrap.style.alignItems = 'center';
        wrap.style.justifyContent = 'center';
        wrap.style.writingMode = 'vertical-rl';
        if (cell.vert === 'vert270') wrap.style.transform = 'rotate(180deg)';
        wrap.style.whiteSpace = 'pre-wrap';
        wrap.style.textAlign = 'center';
        wrap.appendChild(cell.wrap);
        td.appendChild(wrap);
        td.style.padding = '0';
      } else if (cell.hasContent || cell.wrap.textContent.trim()) {
        td.appendChild(cell.wrap);
      }
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  const frame = document.createElement('div');
  frame.className = 'pp-box pp-table-frame';
  frame.style.left = `${x}px`;
  frame.style.top = `${y}px`;
  frame.style.width = `${Math.max(1, w)}px`;
  frame.style.height = `${Math.max(1, h)}px`;
  frame.appendChild(table);
  return frame;
}

async function renderSlide(zip, slidePath, slideW, slideH, imageCache) {
  const slideFile = zip.file(slidePath);
  if (!slideFile) return null;
  const xml = parseXml(await slideFile.async('string'));
  if (xml.getElementsByTagName('parsererror').length) return null;
  const rels = await readRels(zip, slidePath);
  const spTree = xml.getElementsByTagNameNS('*', 'spTree')[0];
  const canvas = document.createElement('div');
  canvas.className = 'pptx-canvas';
  canvas.style.width = `${slideW}px`;
  canvas.style.height = `${slideH}px`;
  if (!spTree) return canvas;
  for (const node of spTree.children) {
    const name = local(node);
    if (name === 'sp') {
      const el = renderTextShape(node, slideW, slideH);
      if (el) canvas.appendChild(el);
    } else if (name === 'pic') {
      const el = await renderPicture(node, rels, zip, imageCache);
      if (el) canvas.appendChild(el);
    } else if (name === 'graphicFrame') {
      const el = renderTableFrame(node);
      if (el) canvas.appendChild(el);
    }
  }
  return canvas;
}

export async function tryRenderPptxPreview(bytes, container) {
  if (!window.JSZip) throw new Error('JSZip не загружен');
  const zip = await window.JSZip.loadAsync(bytes);
  const presentationFile = zip.file('ppt/presentation.xml');
  if (!presentationFile) return false;
  const presentation = parseXml(await presentationFile.async('string'));
  if (presentation.getElementsByTagName('parsererror').length) return false;
  const sldSz = presentation.getElementsByTagNameNS('*', 'sldSz')[0];
  const slideW = sldSz ? emuToPx(sldSz.getAttribute('cx')) : 1280;
  const slideH = sldSz ? emuToPx(sldSz.getAttribute('cy')) : 720;
  const presRels = await readRels(zip, 'ppt/presentation.xml');
  const slidePaths = [];
  const sldIdLst = presentation.getElementsByTagNameNS('*', 'sldIdLst')[0];
  if (sldIdLst) {
    for (const sldId of childrenNamed(sldIdLst, 'sldId')) {
      const rid = sldId.getAttributeNS(NS_R, 'id') || sldId.getAttribute('r:id');
      const target = rid ? presRels.get(rid) : '';
      if (target && zip.file(target)) slidePaths.push(target);
    }
  }
  if (!slidePaths.length) {
    const slideNames = Object.keys(zip.files)
      .filter((name) => /^ppt\/slides\/slide\d+\.xml$/.test(name))
      .sort((a, b) => Number(a.match(/(\d+)\.xml$/)[1]) - Number(b.match(/(\d+)\.xml$/)[1]));
    slidePaths.push(...slideNames);
  }
  if (!slidePaths.length) return false;

  const wrap = document.createElement('div');
  wrap.className = 'pptx-slides';
  if (slidePaths.length > MAX_RENDER_SLIDES) {
    const caption = document.createElement('p');
    caption.className = 'preview-caption';
    caption.textContent = `Показаны первые ${MAX_RENDER_SLIDES} из ${slidePaths.length} слайдов`;
    wrap.appendChild(caption);
  }
  const imageCache = new Map();
  const limited = slidePaths.slice(0, MAX_RENDER_SLIDES);
  const cards = [];
  for (let index = 0; index < limited.length; index += 1) {
    const slidePath = limited[index];
    const canvas = await renderSlide(zip, slidePath, slideW, slideH, imageCache);
    if (!canvas) continue;
    const card = document.createElement('div');
    card.className = 'pptx-slide';
    const head = document.createElement('div');
    head.className = 'pptx-slide-head';
    const label = document.createElement('span');
    label.textContent = `Слайд ${index + 1}`;
    const dims = document.createElement('span');
    dims.textContent = `${Math.round(slideW * 0.75)} × ${Math.round(slideH * 0.75)} pt`;
    head.appendChild(label);
    head.appendChild(dims);
    card.appendChild(head);
    card.appendChild(canvas);
    wrap.appendChild(card);
    cards.push({ card, canvas });
  }
  container.replaceChildren(wrap);
  const available = Math.max(200, wrap.clientWidth || container.clientWidth || 440);
  const cardStyle = cards[0] ? getComputedStyle(cards[0].card) : null;
  const horizontalPadding = cardStyle
    ? (parseFloat(cardStyle.paddingLeft) || 0) + (parseFloat(cardStyle.paddingRight) || 0)
    : 0;
  const target = Math.max(120, available - horizontalPadding);
  const zoom = Math.min(1, target / slideW);
  for (const { canvas } of cards) {
    canvas.style.zoom = String(zoom);
  }
  return true;
}
