/* Styled XLSX preview without the SheetJS Pro style module.
 *
 * Reads the workbook XML straight from the ZIP (JSZip is already bundled) and
 * renders each worksheet as an HTML table with the real column widths, row
 * heights, merged cells, fonts, alignment, fills and borders found in the
 * workbook's styles.xml. Falls back to the simple SheetJS table in app.js if
 * the file cannot be parsed here.
 */

const NS_MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main';
const NS_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const PX_PER_PT = 96 / 72;

const BUILTIN_FORMATS = {
  0: 'General',
  1: '0',
  2: '0.00',
  9: '0%',
  10: '0.00%',
  11: '0.00E+00',
  14: 'mm-dd-yy',
  49: '@',
};

function local(node) {
  return node?.localName || node?.nodeName?.split(':').pop() || '';
}

function child(node, name) {
  if (!node) return null;
  for (const item of node.children) {
    if (local(item) === name) return item;
  }
  return null;
}

function childrenNamed(node, name) {
  const out = [];
  if (!node) return out;
  for (const item of node.children) {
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

function columnIndexFromLetters(letters) {
  let value = 0;
  for (const ch of letters.toUpperCase()) {
    value = value * 26 + (ch.charCodeAt(0) - 64);
  }
  return value;
}

function parseRef(ref) {
  const match = /^([A-Za-z]+)(\d+)$/.exec(String(ref || '').trim());
  if (!match) return null;
  return { col: columnIndexFromLetters(match[1]), row: parseInt(match[2], 10) };
}

function normalizeTarget(target) {
  const value = String(target || '');
  if (value.startsWith('/')) return value.slice(1);
  if (value.startsWith('xl/')) return value;
  return `xl/${value.replace(/^\.\//, '')}`;
}

function resolveTarget(basePath, target) {
  const value = String(target || '').replace(/\\/g, '/');
  if (!value) return '';
  if (value.startsWith('/')) return value.slice(1);
  const dir = basePath.includes('/') ? basePath.slice(0, basePath.lastIndexOf('/')) : '';
  const parts = (dir ? dir.split('/') : []).concat(value.split('/'));
  const out = [];
  for (const part of parts) {
    if (!part || part === '.') continue;
    if (part === '..') out.pop();
    else out.push(part);
  }
  return out.join('/');
}

const IMAGE_MIME_BY_EXT = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  bmp: 'image/bmp',
  webp: 'image/webp',
  tif: 'image/tiff',
  tiff: 'image/tiff',
};

async function readRelationships(zip, partPath) {
  const slash = partPath.lastIndexOf('/');
  const relPath = slash >= 0
    ? `${partPath.slice(0, slash)}/_rels/${partPath.slice(slash + 1)}.rels`
    : `_rels/${partPath}.rels`;
  const file = zip.file(relPath);
  const map = new Map();
  if (!file) return map;
  const xml = parseXml(await file.async('string'));
  for (const rel of xml.getElementsByTagNameNS('*', 'Relationship')) {
    const id = rel.getAttribute('Id');
    const target = rel.getAttribute('Target');
    if (id && target) {
      map.set(id, {
        target: resolveTarget(partPath, target),
        type: rel.getAttribute('Type') || '',
      });
    }
  }
  return map;
}

async function parseSheetImages(zip, sheetPath, sheetRoot) {
  const drawingEl = child(sheetRoot, 'drawing');
  if (!drawingEl) return [];
  const rid = drawingEl.getAttributeNS(NS_REL, 'id') || drawingEl.getAttribute('r:id');
  if (!rid) return [];
  const sheetRels = await readRelationships(zip, sheetPath);
  const drawingPath = sheetRels.get(rid)?.target;
  const drawingFile = drawingPath ? zip.file(drawingPath) : null;
  if (!drawingFile) return [];
  const drawingXml = parseXml(await drawingFile.async('string'));
  if (drawingXml.getElementsByTagName('parsererror').length) return [];
  const drawingRels = await readRelationships(zip, drawingPath);
  const images = [];
  for (const anchor of Array.from(drawingXml.documentElement.children)) {
    const kind = local(anchor);
    if (kind !== 'oneCellAnchor' && kind !== 'twoCellAnchor') continue;
    const from = child(anchor, 'from');
    const extEl = child(anchor, 'ext');
    const blip = anchor.getElementsByTagNameNS('*', 'blip')[0];
    const embed = blip ? (blip.getAttributeNS(NS_REL, 'embed') || blip.getAttribute('r:embed')) : '';
    const rel = embed ? drawingRels.get(embed) : null;
    if (!from || !extEl || !rel?.target) continue;
    const mediaFile = zip.file(rel.target);
    if (!mediaFile) continue;
    const bytes = await mediaFile.async('uint8array');
    const ext = (rel.target.split('.').pop() || 'png').toLowerCase();
    const url = URL.createObjectURL(new Blob([bytes], { type: IMAGE_MIME_BY_EXT[ext] || 'application/octet-stream' }));
    images.push({
      col: parseInt(child(from, 'col')?.textContent || '0', 10) || 0,
      colOff: parseInt(child(from, 'colOff')?.textContent || '0', 10) || 0,
      row: parseInt(child(from, 'row')?.textContent || '0', 10) || 0,
      rowOff: parseInt(child(from, 'rowOff')?.textContent || '0', 10) || 0,
      width: parseInt(attr(extEl, 'cx') || '0', 10) || 0,
      height: parseInt(attr(extEl, 'cy') || '0', 10) || 0,
      url,
    });
  }
  return images;
}

function colorCss(node, fallback = '') {
  if (!node) return fallback;
  const rgb = attr(node, 'rgb');
  if (rgb) {
    let clean = rgb.trim().replace(/^#/, '').toUpperCase();
    if (/^[0-9A-F]{8}$/.test(clean)) clean = clean.slice(2);
    if (/^[0-9A-F]{6}$/.test(clean)) return `#${clean}`;
    if (/^[0-9A-F]{3}$/.test(clean)) return `#${clean.split('').map((c) => c + c).join('')}`;
  }
  const theme = attr(node, 'theme');
  if (theme !== null) {
    // Our converter never emits themed cell fonts/fills; approximate theme 1 as black.
    return fallback || '#000000';
  }
  return fallback;
}

function parseStyles(xmlText) {
  const styles = {
    numFmts: { ...BUILTIN_FORMATS },
    fonts: [],
    fills: [],
    borders: [],
    cellXfs: [],
  };
  if (!xmlText) return styles;
  const doc = parseXml(xmlText);
  const root = doc.documentElement;
  const numFmts = child(root, 'numFmts');
  if (numFmts) {
    for (const fmt of childrenNamed(numFmts, 'numFmt')) {
      const id = parseInt(attr(fmt, 'numFmtId') || '0', 10);
      styles.numFmts[id] = attr(fmt, 'formatCode') || 'General';
    }
  }
  const fontsEl = child(root, 'fonts');
  for (const fontEl of childrenNamed(fontsEl, 'font')) {
    const name = attr(child(fontEl, 'name'), 'val') || 'Calibri';
    const size = parseFloat(attr(child(fontEl, 'sz'), 'val') || '11') || 11;
    const boldEl = child(fontEl, 'b');
    const italicEl = child(fontEl, 'i');
    const underlineEl = child(fontEl, 'u');
    styles.fonts.push({
      name,
      size,
      bold: Boolean(boldEl) && !['0', 'false'].includes(String(attr(boldEl, 'val') || '').toLowerCase()),
      italic: Boolean(italicEl) && !['0', 'false'].includes(String(attr(italicEl, 'val') || '').toLowerCase()),
      underline: Boolean(underlineEl) && attr(underlineEl, 'val') !== 'none',
      color: colorCss(child(fontEl, 'color'), '#000000'),
    });
  }
  const fillsEl = child(root, 'fills');
  for (const fillEl of childrenNamed(fillsEl, 'fill')) {
    const pattern = child(fillEl, 'patternFill');
    const type = attr(pattern, 'patternType') || 'none';
    let color = '';
    if (type === 'solid') {
      color = colorCss(child(pattern, 'fgColor'), '') || colorCss(child(pattern, 'bgColor'), '');
    }
    styles.fills.push({ type, color });
  }
  const bordersEl = child(root, 'borders');
  for (const borderEl of childrenNamed(bordersEl, 'border')) {
    const border = {};
    for (const sideName of ['left', 'right', 'top', 'bottom']) {
      const sideEl = child(borderEl, sideName);
      const style = attr(sideEl, 'style');
      if (!sideEl || !style) {
        border[sideName] = null;
        continue;
      }
      let width = 1;
      if (style === 'medium') width = 2;
      else if (style === 'thick') width = 3;
      else if (style === 'double') width = 3;
      border[sideName] = { style, width, color: colorCss(child(sideEl, 'color'), '#000000') };
    }
    styles.borders.push(border);
  }
  const xfsEl = child(root, 'cellXfs');
  for (const xf of childrenNamed(xfsEl, 'xf')) {
    const alignmentEl = child(xf, 'alignment');
    styles.cellXfs.push({
      numFmtId: parseInt(attr(xf, 'numFmtId') || '0', 10),
      fontId: parseInt(attr(xf, 'fontId') || '0', 10),
      fillId: parseInt(attr(xf, 'fillId') || '0', 10),
      borderId: parseInt(attr(xf, 'borderId') || '0', 10),
      horizontal: attr(alignmentEl, 'horizontal') || '',
      vertical: attr(alignmentEl, 'vertical') || '',
      wrapText: ['1', 'true'].includes(String(attr(alignmentEl, 'wrapText') || '').toLowerCase()),
      indent: parseInt(attr(alignmentEl, 'indent') || '0', 10) || 0,
      textRotation: parseInt(attr(alignmentEl, 'textRotation') || '0', 10) || 0,
    });
  }
  if (!styles.fonts.length) styles.fonts.push({ name: 'Calibri', size: 11, bold: false, italic: false, underline: false, color: '#000000' });
  if (!styles.cellXfs.length) styles.cellXfs.push({ numFmtId: 0, fontId: 0, fillId: 0, borderId: 0, horizontal: '', vertical: '', wrapText: false, indent: 0, textRotation: 0 });
  return styles;
}

function parseSharedStrings(xmlText) {
  if (!xmlText) return [];
  const doc = parseXml(xmlText);
  const out = [];
  for (const si of childrenNamed(doc.documentElement, 'si')) {
    const pieces = [];
    for (const node of si.getElementsByTagNameNS('*', 't')) {
      if (local(node) === 't') pieces.push(node.textContent || '');
    }
    out.push(pieces.join(''));
  }
  return out;
}

function parseSheet(xmlText, styles, sharedStrings) {
  const doc = parseXml(xmlText);
  const root = doc.documentElement;
  const sheet = {
    colWidths: new Map(),
    defaultColWidth: 8.43,
    defaultRowHeight: 15,
    rows: new Map(),
    merges: new Map(),
    covered: new Set(),
    maxRow: 1,
    maxCol: 1,
    images: [],
  };
  const colsEl = child(root, 'cols');
  for (const colEl of childrenNamed(colsEl, 'col')) {
    const min = parseInt(attr(colEl, 'min') || '0', 10);
    const max = parseInt(attr(colEl, 'max') || '0', 10);
    const width = parseFloat(attr(colEl, 'width') || '0');
    if (max > 0) sheet.maxCol = Math.max(sheet.maxCol, Math.min(max, 128));
    if (width > 0 && min > 0 && max >= min) {
      for (let c = min; c <= max && c - min < 200; c += 1) sheet.colWidths.set(c, width);
    }
  }
  const formatPr = child(root, 'sheetFormatPr');
  if (formatPr) {
    const defCol = parseFloat(attr(formatPr, 'defaultColWidth') || '0');
    if (defCol > 0) sheet.defaultColWidth = defCol;
    const defRow = parseFloat(attr(formatPr, 'defaultRowHeight') || '0');
    if (defRow > 0) sheet.defaultRowHeight = defRow;
  }
  const dataEl = child(root, 'sheetData');
  for (const rowEl of childrenNamed(dataEl, 'row')) {
    const rowNumber = parseInt(attr(rowEl, 'r') || '0', 10);
    if (!rowNumber) continue;
    sheet.maxRow = Math.max(sheet.maxRow, rowNumber);
    const height = parseFloat(attr(rowEl, 'ht') || '0');
    const row = { height: height > 0 ? height : 0, cells: new Map() };
    for (const cellEl of childrenNamed(rowEl, 'c')) {
      const ref = parseRef(attr(cellEl, 'r'));
      if (!ref) continue;
      const type = attr(cellEl, 't') || '';
      const styleIndex = parseInt(attr(cellEl, 's') || '0', 10) || 0;
      let value = '';
      let runs = null;
      if (type === 'inlineStr') {
        const isEl = child(cellEl, 'is');
        if (isEl) {
          const richEls = childrenNamed(isEl, 'r');
          if (richEls.length) {
            runs = [];
            for (const runEl of richEls) {
              const runStyle = {};
              const rPr = child(runEl, 'rPr');
              if (rPr) {
                const rFont = child(rPr, 'rFont');
                if (rFont && attr(rFont, 'val')) runStyle.font = attr(rFont, 'val');
                const sz = child(rPr, 'sz');
                const size = parseFloat(attr(sz, 'val') || '0');
                if (size > 0) runStyle.size = size;
                const bold = child(rPr, 'b');
                if (bold && !['0', 'false'].includes(String(attr(bold, 'val') || '').toLowerCase())) runStyle.bold = true;
                const italic = child(rPr, 'i');
                if (italic && !['0', 'false'].includes(String(attr(italic, 'val') || '').toLowerCase())) runStyle.italic = true;
                const color = child(rPr, 'color');
                if (color) {
                  let rgb = (attr(color, 'rgb') || '').trim().replace(/^#/, '').toUpperCase();
                  if (/^[0-9A-F]{8}$/.test(rgb)) rgb = rgb.slice(2);
                  if (/^[0-9A-F]{6}$/.test(rgb)) runStyle.color = `#${rgb}`;
                }
              }
              const pieces = [];
              for (const node of runEl.getElementsByTagNameNS('*', 't')) {
                if (local(node) === 't') pieces.push(node.textContent || '');
              }
              runs.push({ text: pieces.join(''), style: runStyle });
            }
            value = runs.map((run) => run.text).join('');
          } else {
            const pieces = [];
            for (const node of isEl.getElementsByTagNameNS('*', 't')) {
              if (local(node) === 't') pieces.push(node.textContent || '');
            }
            value = pieces.join('');
          }
        }
      } else {
        const v = child(cellEl, 'v');
        const raw = v ? v.textContent || '' : '';
        if (type === 's') value = sharedStrings[parseInt(raw, 10)] ?? '';
        else if (type === 'b') value = raw === '1' ? 'ИСТИНА' : 'ЛОЖЬ';
        else value = raw;
      }
      if (value !== '' && type !== 's' && type !== 'inlineStr' && type !== 'str' && type !== 'b' && type !== 'e') {
        // Keep numeric cell values as display text; formatted on render.
      }
      row.cells.set(ref.col, { value, type: type || 'n', styleIndex, runs });
      sheet.maxRow = Math.max(sheet.maxRow, rowNumber);
      sheet.maxCol = Math.max(sheet.maxCol, ref.col);
    }
    sheet.rows.set(rowNumber, row);
  }
  const mergeEls = child(root, 'mergeCells');
  for (const mergeEl of childrenNamed(mergeEls, 'mergeCell')) {
    const ref = attr(mergeEl, 'ref') || '';
    const [startText, endText] = ref.split(':');
    const start = parseRef(startText);
    const end = parseRef(endText || startText);
    if (!start || !end) continue;
    const rowspan = end.row - start.row + 1;
    const colspan = end.col - start.col + 1;
    if (rowspan <= 1 && colspan <= 1) continue;
    sheet.merges.set(`${start.row},${start.col}`, { rowspan, colspan });
    for (let r = start.row; r <= end.row; r += 1) {
      for (let c = start.col; c <= end.col; c += 1) {
        if (r === start.row && c === start.col) continue;
        sheet.covered.add(`${r},${c}`);
      }
    }
    sheet.maxRow = Math.max(sheet.maxRow, end.row);
    sheet.maxCol = Math.max(sheet.maxCol, end.col);
  }
  return sheet;
}

function formatCellValue(cell, styleDef, styles) {
  if (!cell) return '';
  let value = cell.value;
  if (value === null || value === undefined) return '';
  if (cell.type !== 'n' || value === '') return String(value);
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  const fmt = styles.numFmts[styleDef?.numFmtId ?? 0] || 'General';
  if (fmt === 'General' || fmt === '@') {
    return Number.isInteger(num) ? String(num) : String(num);
  }
  const percent = fmt.includes('%');
  const source = percent ? num * 100 : num;
  const decimalPart = fmt.includes('.') ? fmt.slice(fmt.indexOf('.') + 1).replace(/[^0#]/g, '') : '';
  const maxDecimals = decimalPart.length;
  const grouped = fmt.includes(',');
  let text;
  if (grouped) {
    text = source.toLocaleString('en-US', { minimumFractionDigits: 0, maximumFractionDigits: maxDecimals });
  } else if (maxDecimals > 0) {
    text = source.toFixed(maxDecimals);
  } else {
    text = String(Math.round(source * 1e9) / 1e9);
  }
  if (percent) text += '%';
  return text;
}

function fontCss(font) {
  const name = (font?.name || 'Calibri').replace(/'/g, '');
  let family = `'${name}', sans-serif`;
  const lower = name.toLowerCase();
  if (lower.includes('times') || lower.includes('serif')) family = `'${name}', 'Liberation Serif', serif`;
  else if (lower.includes('courier') || lower.includes('mono')) family = `'${name}', monospace`;
  return family;
}

function renderSheetTable(sheet, styles) {
  const tableWrap = document.createElement('div');
  tableWrap.className = 'xlsx-table-wrap xlsx-styled-wrap';
  const canvas = document.createElement('div');
  canvas.className = 'xlsx-sheet-canvas';
  const table = document.createElement('table');
  table.className = 'xlsx-table xlsx-styled';
  const defaultRowPx = Math.round(sheet.defaultRowHeight * PX_PER_PT);
  const defaultColPx = Math.max(12, Math.round(sheet.defaultColWidth * 7 + 5));
  const colWidths = [];
  const rowHeights = [];
  let totalWidth = 0;
  const colgroup = document.createElement('colgroup');
  for (let c = 1; c <= sheet.maxCol; c += 1) {
    const chars = sheet.colWidths.has(c) ? sheet.colWidths.get(c) : sheet.defaultColWidth;
    const px = Math.max(8, Math.round(chars * 7.2));
    colWidths[c] = px;
    totalWidth += px;
    const col = document.createElement('col');
    col.style.width = `${px}px`;
    colgroup.appendChild(col);
  }
  table.style.width = `${totalWidth}px`;
  canvas.style.width = `${totalWidth}px`;
  table.appendChild(colgroup);
  const tbody = document.createElement('tbody');
  for (let r = 1; r <= sheet.maxRow; r += 1) {
    const row = sheet.rows.get(r);
    const tr = document.createElement('tr');
    const rowPx = row && row.height > 0 ? Math.round(row.height * PX_PER_PT) : defaultRowPx;
    rowHeights[r] = rowPx;
    tr.style.height = `${rowPx}px`;
    for (let c = 1; c <= sheet.maxCol; c += 1) {
      if (sheet.covered.has(`${r},${c}`)) continue;
      const cell = row?.cells.get(c) || null;
      const styleDef = styles.cellXfs[cell?.styleIndex ?? 0] || styles.cellXfs[0];
      const td = document.createElement('td');
      const merge = sheet.merges.get(`${r},${c}`);
      if (merge) {
        if (merge.rowspan > 1) td.rowSpan = merge.rowspan;
        if (merge.colspan > 1) td.colSpan = merge.colspan;
      }
      const font = styles.fonts[styleDef.fontId] || styles.fonts[0];
      const fontPx = Math.max(1, font.size * PX_PER_PT);
      td.style.fontFamily = fontCss(font);
      td.style.fontSize = `${fontPx.toFixed(2)}px`;
      td.style.fontWeight = font.bold ? '700' : '400';
      td.style.fontStyle = font.italic ? 'italic' : 'normal';
      td.style.textDecoration = font.underline ? 'underline' : 'none';
      td.style.color = font.color || '#000000';
      td.style.lineHeight = '1.25';
      const fill = styles.fills[styleDef.fillId];
      td.style.backgroundColor = fill?.type === 'solid' && fill.color ? fill.color : '#FFFFFF';
      if (styleDef.borderId && styles.borders[styleDef.borderId]) {
        const border = styles.borders[styleDef.borderId];
        for (const [side, cssSide] of [
          ['top', 'borderTop'],
          ['right', 'borderRight'],
          ['bottom', 'borderBottom'],
          ['left', 'borderLeft'],
        ]) {
          const b = border[side];
          td.style[cssSide] = b ? `${b.width}px solid ${b.color}` : 'none';
        }
      } else {
        td.style.border = 'none';
      }
      const numeric = cell && cell.type === 'n' && cell.value !== '';
      const horizontal = styleDef.horizontal || (numeric ? 'right' : 'left');
      td.style.textAlign = horizontal === 'centerContinuous' ? 'center' : horizontal;
      td.style.verticalAlign = styleDef.vertical === 'center' ? 'middle' : (styleDef.vertical || 'middle');
      td.style.whiteSpace = styleDef.wrapText || String(cell?.value ?? '').includes('\n') ? 'pre-wrap' : 'pre';
      if (styleDef.wrapText) td.style.wordBreak = 'break-word';
      if (styleDef.indent > 0) td.style.paddingLeft = `${2 + styleDef.indent * 7}px`;
      const text = formatCellValue(cell, styleDef, styles);
      if (cell?.type === 'inlineStr' && cell.runs?.length) {
        td.textContent = '';
        for (const run of cell.runs) {
          const span = document.createElement('span');
          if (run.style.font) span.style.fontFamily = fontCss({ name: run.style.font });
          if (run.style.size) span.style.fontSize = `${(run.style.size * PX_PER_PT).toFixed(2)}px`;
          if (run.style.bold) span.style.fontWeight = '700';
          if (run.style.italic) span.style.fontStyle = 'italic';
          if (run.style.color) span.style.color = run.style.color;
          span.textContent = run.text;
          td.appendChild(span);
        }
      } else {
        td.textContent = text;
      }
      if (styleDef.textRotation) {
        const spanRows = merge?.rowspan || 1;
        let spanHeight = 0;
        for (let rr = r; rr < r + spanRows; rr += 1) {
          const rw = sheet.rows.get(rr);
          spanHeight += rw && rw.height > 0 ? Math.round(rw.height * PX_PER_PT) : defaultRowPx;
        }
        const wrap = document.createElement('div');
        wrap.className = 'xlsx-rotated-text';
        wrap.style.writingMode = 'vertical-rl';
        wrap.style.textOrientation = 'mixed';
        wrap.style.whiteSpace = 'pre-wrap';
        wrap.style.lineHeight = '1.25';
        wrap.style.height = `${Math.max(8, spanHeight - 2)}px`;
        wrap.style.width = '100%';
        wrap.style.display = 'flex';
        wrap.style.alignItems = 'center';
        wrap.style.justifyContent = 'center';
        if (styleDef.textRotation === 90) wrap.style.transform = 'rotate(180deg)';
        while (td.firstChild) wrap.appendChild(td.firstChild);
        td.appendChild(wrap);
        td.style.whiteSpace = 'normal';
      }
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  canvas.appendChild(table);
  let canvasHeight = totalHeight(sheet);
  for (const image of sheet.images || []) {
    if (!image.url) continue;
    let x = 0;
    for (let c = 1; c <= image.col; c += 1) x += colWidths[c] || defaultColPx;
    let y = 0;
    for (let r = 1; r <= image.row; r += 1) y += rowHeights[r] || defaultRowPx;
    x += image.colOff / 9525;
    y += image.rowOff / 9525;
    const widthPx = Math.max(1, image.width / 9525);
    const heightPx = Math.max(1, image.height / 9525);
    canvasHeight = Math.max(canvasHeight, y + heightPx);
    const img = document.createElement('img');
    img.className = 'xlsx-sheet-image';
    img.src = image.url;
    img.alt = '';
    img.draggable = false;
    img.style.left = `${x}px`;
    img.style.top = `${y}px`;
    img.style.width = `${widthPx}px`;
    img.style.height = `${heightPx}px`;
    canvas.appendChild(img);
  }
  canvas.style.minHeight = `${canvasHeight}px`;
  tableWrap.appendChild(canvas);
  return { tableWrap, table, canvas, totalWidth };
}

function totalHeight(sheet) {
  let total = 0;
  for (let r = 1; r <= sheet.maxRow; r += 1) {
    const row = sheet.rows.get(r);
    total += row && row.height > 0
      ? Math.round(row.height * PX_PER_PT)
      : Math.round(sheet.defaultRowHeight * PX_PER_PT);
  }
  return total;
}

export async function parseXlsxWorkbook(bytes) {
  if (!window.JSZip) throw new Error('JSZip не загружен');
  const zip = await window.JSZip.loadAsync(bytes);
  const workbookFile = zip.file('xl/workbook.xml');
  if (!workbookFile) throw new Error('в книге нет workbook.xml');
  const workbookXml = parseXml(await workbookFile.async('string'));
  if (workbookXml.getElementsByTagName('parsererror').length) throw new Error('битый workbook.xml');
  const relFile = zip.file('xl/_rels/workbook.xml.rels');
  const rels = new Map();
  if (relFile) {
    const relXml = parseXml(await relFile.async('string'));
    for (const rel of relXml.getElementsByTagNameNS('*', 'Relationship')) {
      rels.set(rel.getAttribute('Id'), rel.getAttribute('Target'));
    }
  }
  const stylesFile = zip.file('xl/styles.xml');
  const styles = parseStyles(stylesFile ? await stylesFile.async('string') : '');
  const sharedFile = zip.file('xl/sharedStrings.xml');
  const sharedStrings = parseSharedStrings(sharedFile ? await sharedFile.async('string') : '');
  const sheetEntries = [];
  const sheetsEl = child(workbookXml.documentElement, 'sheets');
  for (const sheetEl of childrenNamed(sheetsEl, 'sheet')) {
    const name = attr(sheetEl, 'name') || 'Sheet';
    const rid = sheetEl.getAttributeNS(NS_REL, 'id') || sheetEl.getAttribute('r:id');
    const target = rels.get(rid);
    const path = target ? normalizeTarget(target) : '';
    const file = path ? zip.file(path) : null;
    if (!file) continue;
    const xml = parseXml(await file.async('string'));
    if (xml.getElementsByTagName('parsererror').length) continue;
    const sheet = parseSheet(xml.documentElement.outerHTML, styles, sharedStrings);
    sheet.images = await parseSheetImages(zip, path, xml.documentElement);
    if (sheet.images.length) {
      for (const image of sheet.images) {
        sheet.maxCol = Math.max(sheet.maxCol, image.col + 1);
        sheet.maxRow = Math.max(sheet.maxRow, image.row + 1);
      }
    }
    sheetEntries.push({ name, sheet });
  }
  if (!sheetEntries.length) throw new Error('в книге нет листов');
  return {
    sheetNames: sheetEntries.map((entry) => entry.name),
    styles,
    sheets: new Map(sheetEntries.map((entry) => [entry.name, entry.sheet])),
  };
}

export function renderXlsxSheet(workbook, name, host) {
  const sheet = workbook.sheets.get(name);
  if (!sheet) return;
  const { tableWrap, table, canvas } = renderSheetTable(sheet, workbook.styles);
  host.replaceChildren(tableWrap);
  const available = Math.max(200, host.clientWidth || 0);
  const width = table.scrollWidth || table.getBoundingClientRect().width || 0;
  if (width > available && width > 0) {
    // Zoom the canvas (not just the table) so embedded drawing images stay aligned.
    canvas.style.zoom = String((available / width) * 0.98);
  }
}
