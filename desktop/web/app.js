import * as pdfjsLib from './vendor/pdf.min.mjs';
import { tryRenderLayoutDocx } from './layout-preview.js';
import { parseXlsxWorkbook, renderXlsxSheet } from './xlsx-preview.js';
import { tryRenderPptxPreview } from './pptx-preview.js';
import { renderMarkdownPreview } from './markdown-preview.js';

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL('./vendor/pdf.worker.min.mjs', import.meta.url).href;
const STANDARD_FONTS_URL = new URL('./vendor/standard_fonts/', import.meta.url).href;

const $ = (id) => document.getElementById(id);
const FORMATS = ['docx', 'xlsx', 'pptx', 'md'];
const IMAGE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'webp', 'bmp', 'tif', 'tiff', 'gif']);
const MIME = {
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  pptx: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  md: 'text/markdown;charset=utf-8',
  zip: 'application/zip',
};
const ENGINE_HINTS = {
  native: 'native работает без OCR: цифровой текст — редактируемые абзацы и таблицы; скан/изображение вставляется картинкой.',
  auto: 'auto запускает detect(): простой цифровой PDF → UniDoc (если установлен) или native; формы с большой объединённой таблицей → native; многоколоночные PDF → docling → marker → UniDoc → native; скан/изображение → marker → UniDoc → docling (auto ничего не скачивает; нужен установленный engine pack или UniDoc-пакет).',
  docling: 'docling нужен для колонок, сложных таблиц и OCR; входит в engine pack.',
  marker: 'marker — максимальная точность на сканах; входит в engine pack.',
  unidoc: 'UniDoc (Rust) — экспериментальный локальный движок: цифровые PDF, сканы и изображения. Устанавливается кнопкой в панели (~41 МБ) или задаётся UNIDOC_ENGINE_BIN / PATH.',
};

const state = {
  items: [],
  selectedId: null,
  resultTab: null,
  resultRenderToken: 0,
  pdfRenderToken: 0,
  pdfLoadingTask: null,
  pdfObjectUrl: null,
  previewedItemId: null,
  pollTimer: null,
  polling: false,
  healthTimer: null,
  healthChecking: false,
  apiOnline: false,
  engines: { native: true },
  enginePack: null,
  enginePackInstalling: false,
  unidocPack: null,
  unidocPackLoaded: false,
  unidocPackBusy: null,
  dragDepth: 0,
  idSeq: 0,
  bootedAt: Date.now(),
  apiEverOnline: false,
  apiLastOnlineAt: 0,
  apiCustom: false,
  autoApiUrl: 'http://127.0.0.1:8765',
  activeApiPort: 8765,
};

const stored = readSettings();
const apiInput = $('api-url');
const storedApiUrl = String(stored.apiUrl || '').trim().replace(/\/+$/, '');
state.apiCustom = stored.apiCustom === true
  || (stored.apiCustom === undefined && Boolean(storedApiUrl) && storedApiUrl !== 'http://127.0.0.1:8765');
state.autoApiUrl = 'http://127.0.0.1:8765';
apiInput.value = state.apiCustom && storedApiUrl ? storedApiUrl : state.autoApiUrl;
$('engine-select').value = stored.engine || 'auto';
$('docx-mode-select').value = stored.docxMode === 'layout' ? 'layout' : 'flow';
for (const fmt of FORMATS) {
  const box = $(`fmt-${fmt}`);
  if (box && typeof stored.formats?.[fmt] === 'boolean') box.checked = stored.formats[fmt];
}
updateEngineHint();

/* ------------------------------------------------------------------ helpers */

function readSettings() {
  try {
    return JSON.parse(localStorage.getItem('pdftoall.settings') || '{}');
  } catch {
    return {};
  }
}

function saveSettings() {
  const formats = Object.fromEntries(FORMATS.map((fmt) => [fmt, $(`fmt-${fmt}`).checked]));
  const value = apiInput.value.trim().replace(/\/+$/, '');
  const custom = Boolean(value) && value !== state.autoApiUrl;
  state.apiCustom = custom;
  const settings = {
    apiUrl: value,
    apiCustom: custom,
    engine: $('engine-select').value,
    docxMode: $('docx-mode-select').value,
    formats,
  };
  try { localStorage.setItem('pdftoall.settings', JSON.stringify(settings)); } catch { /* ignore */ }
}

async function refreshAutoApiUrl() {
  const invoke = tauriInvoke();
  if (!invoke) return;
  try {
    const port = await invoke('api_port');
    if (!Number.isInteger(port) || port <= 0) return;
    const previous = state.autoApiUrl;
    state.activeApiPort = port;
    state.autoApiUrl = `http://127.0.0.1:${port}`;
    const current = apiInput.value.trim().replace(/\/+$/, '');
    if (!state.apiCustom && (!current || current === previous || current === 'http://127.0.0.1:8765')) {
      apiInput.value = state.autoApiUrl;
    }
  } catch { /* browser mode without Tauri */ }
}

function apiUrl() {
  return (apiInput.value.trim() || 'http://127.0.0.1:8765').replace(/\/+$/, '');
}

function selectedFormats() {
  return FORMATS.filter((fmt) => $(`fmt-${fmt}`).checked);
}

function updateEngineHint() {
  const engine = $('engine-select').value;
  let hint = ENGINE_HINTS[engine] || '';
  if ((engine === 'docling' || engine === 'marker') && !state.engines?.[engine]) {
    hint += ' Сейчас движок недоступен — установите engine pack.';
  } else if (engine === 'auto' && !state.engines?.docling && !state.engines?.marker) {
    hint += ' Сейчас доступен только native: сканы и изображения не распознаются — установите движки OCR или выберите native (вставит картинкой).';
  } else if (engine === 'unidoc' && !state.engines?.unidoc) {
    hint += ' Движок недоступен — установите UniDoc-пакет кнопкой в панели или задайте UNIDOC_ENGINE_BIN.';
  }
  $('engine-hint').textContent = hint;
}

function updateEngineAvailability(engines) {
  state.engines = { native: true, ...(engines || {}) };
  const select = $('engine-select');
  for (const option of select.options) {
    if (option.value === 'native' || option.value === 'auto') {
      option.disabled = false;
    } else {
      option.disabled = !state.engines[option.value];
    }
  }
  if (!['native', 'auto'].includes(select.value) && !state.engines[select.value]) {
    select.value = 'auto';
    saveSettings();
  }
  updateEngineHint();
}

function updateEnginePackStatus(status) {
  state.enginePack = status;
  const statusEl = $('engine-pack-status');
  const button = $('engine-pack-install');
  if (!status) {
    statusEl.textContent = 'Проверяем пакет движков…';
    button.hidden = true;
    return;
  }
  if (status.installed) {
    const outdated = status.version && status.expected_version && status.version !== status.expected_version;
    if (outdated) {
      statusEl.textContent = `Установлены движки OCR v${status.version}, доступна версия ${status.expected_version}.`;
      button.textContent = `Обновить движки OCR до v${status.expected_version}`;
    } else {
      statusEl.textContent = `Установлены движки OCR (engine pack v${status.version || status.expected_version}).`;
      button.textContent = 'Удалить движки OCR (освободить ~2 ГБ)';
    }
    button.hidden = false;
    button.disabled = state.enginePackInstalling;
  } else {
    statusEl.textContent = 'Сейчас доступен только native (без OCR). Сканы и изображения будут вставлены картинками; для редактируемого текста установите движки OCR.';
    button.hidden = false;
    button.disabled = state.enginePackInstalling;
    button.textContent = 'Установить движки OCR (docling + marker)';
  }
}

async function initEnginePack() {
  const statusEl = $('engine-pack-status');
  const tauri = window.__TAURI__;
  if (!tauri?.core?.invoke) {
    statusEl.textContent = 'Пакет OCR-движков устанавливается в десктоп-приложении.';
    return;
  }
  try {
    if (tauri.event?.listen) {
      await tauri.event.listen('engine-pack-progress', (event) => {
        const payload = event.payload || {};
        if (payload.stage === 'download') {
          const mb = payload.bytes ? (payload.bytes / 1024 / 1024).toFixed(1) : '0';
          statusEl.textContent = `Скачиваем движки OCR… ${mb} МБ`;
        } else if (payload.stage === 'extract') {
          statusEl.textContent = 'Распаковываем движки OCR…';
        } else if (payload.stage === 'install') {
          statusEl.textContent = 'Устанавливаем движки OCR…';
        } else if (payload.stage === 'restart') {
          statusEl.textContent = 'Перезапускаем локальный API…';
        } else if (payload.stage === 'done') {
          tauri.core.invoke('engine_pack_status').then(updateEnginePackStatus).catch(() => {});
        }
      });
    }
    const status = await tauri.core.invoke('engine_pack_status');
    updateEnginePackStatus(status);
  } catch (error) {
    statusEl.textContent = `Не удалось проверить пакет движков: ${String(error)}`;
  }
}

async function removeEnginePack() {
  const tauri = window.__TAURI__;
  if (!tauri?.core?.invoke || state.enginePackInstalling) return;
  if (!window.confirm('Удалить OCR-движки? Пакет ~1,2 ГБ придётся скачать заново.')) return;
  state.enginePackInstalling = true;
  const button = $('engine-pack-install');
  const statusEl = $('engine-pack-status');
  button.disabled = true;
  button.textContent = 'Удаление…';
  try {
    const status = await tauri.core.invoke('remove_engine_pack');
    updateEnginePackStatus(status);
    toast('Движки OCR удалены', 'ok');
    const deadline = Date.now() + 60000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
      await refreshAutoApiUrl();
      await checkHealth(true);
      if (state.apiOnline && !state.engines?.docling && !state.engines?.marker) break;
    }
    updateEnginePackStatus(status);
  } catch (error) {
    statusEl.textContent = `Ошибка удаления движков OCR: ${String(error)}`;
    toast(`Не удалось удалить движки OCR: ${String(error)}`, 'error');
    button.disabled = false;
    button.textContent = 'Удалить движки OCR (освободить ~2 ГБ)';
  } finally {
    state.enginePackInstalling = false;
    if (state.enginePack) updateEnginePackStatus(state.enginePack);
  }
}

async function onEnginePackClick() {
  const status = state.enginePack;
  const needsUpdate = Boolean(
    status?.installed && status.version && status.expected_version && status.version !== status.expected_version,
  );
  if (status?.installed && !needsUpdate) {
    await removeEnginePack();
  } else {
    await installEnginePack();
  }
}

async function installEnginePack() {
  const tauri = window.__TAURI__;
  if (!tauri?.core?.invoke || state.enginePackInstalling) return;
  state.enginePackInstalling = true;
  const button = $('engine-pack-install');
  const statusEl = $('engine-pack-status');
  button.disabled = true;
  button.textContent = 'Установка…';
  try {
    const status = await tauri.core.invoke('install_engine_pack');
    updateEnginePackStatus(status);
    toast('Движки OCR установлены, API перезапускается', 'ok');
    const deadline = Date.now() + 90000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => window.setTimeout(resolve, 1500));
      await refreshAutoApiUrl();
      await checkHealth(true);
      if (state.apiOnline && (state.engines?.docling || state.engines?.marker)) break;
    }
    updateEnginePackStatus(status);
  } catch (error) {
    statusEl.textContent = `Ошибка установки движков OCR: ${String(error)}`;
    toast(`Не удалось установить движки OCR: ${String(error)}`, 'error');
    button.disabled = false;
    button.textContent = 'Повторить установку OCR-движков';
  } finally {
    state.enginePackInstalling = false;
    if (state.enginePack) updateEnginePackStatus(state.enginePack);
  }
}

/* ------------------------------------------------------------------ UniDoc pack */

const UNIDOC_PACK_SHA_PENDING_MESSAGE =
  'Установка из приложения станет доступна после публикации релиза v0.2.0 (SHA-256 ещё не закреплён); локально задайте PDFTOALL_UNIDOC_PACK_URL и PDFTOALL_UNIDOC_PACK_SHA256.';
const UNIDOC_PACK_OUTDATED_API_MESSAGE =
  'Обновите OCR-движки (engine pack), чтобы управлять UniDoc из приложения: установленный API ещё не содержит /unidoc-pack.';

function humanizeUnidocPackError(message) {
  const text = String(message || '');
  if (/SHA-256 is not pinned/i.test(text)) return UNIDOC_PACK_SHA_PENDING_MESSAGE;
  if (/supported on Windows only/i.test(text)) {
    return 'Управление пакетом UniDoc поддерживается только в Windows.';
  }
  return text;
}

function updateUnidocPackStatus(status) {
  state.unidocPack = status || null;
  const statusEl = $('unidoc-pack-status');
  const installBtn = $('unidoc-pack-install');
  const removeBtn = $('unidoc-pack-remove');
  const busy = state.unidocPackBusy;
  if (!status) {
    statusEl.textContent = 'Проверяем движок UniDoc…';
    installBtn.hidden = true;
    removeBtn.hidden = true;
    return;
  }
  const supported = status.supported !== false;
  const installAvailable = status.install_available !== false;
  if (!supported) {
    statusEl.textContent = 'Управление пакетом UniDoc поддерживается только в Windows.';
    installBtn.hidden = true;
    removeBtn.hidden = true;
    return;
  }
  const expected = status.expected_version || '0.2.0';
  const outdated = Boolean(
    status.installed && (status.update_available || (status.version && status.version !== expected)),
  );
  if (status.installed) {
    if (outdated) {
      statusEl.textContent = `Установлен UniDoc v${status.version || '?'}, доступна версия ${expected}.`
        + (installAvailable ? '' : ` ${UNIDOC_PACK_SHA_PENDING_MESSAGE}`);
      installBtn.textContent = busy === 'install' ? 'Обновление…' : `Обновить UniDoc до v${expected}`;
      installBtn.hidden = !installAvailable;
      installBtn.disabled = Boolean(busy) || !installAvailable;
    } else {
      statusEl.textContent = `Установлен движок UniDoc v${status.version || expected}.`;
      installBtn.hidden = true;
    }
    removeBtn.hidden = false;
    removeBtn.textContent = busy === 'remove' ? 'Удаление…' : 'Удалить движок UniDoc';
    removeBtn.disabled = Boolean(busy);
  } else {
    if (!installAvailable) {
      statusEl.textContent = `Движок UniDoc не установлен. ${UNIDOC_PACK_SHA_PENDING_MESSAGE}`;
      installBtn.hidden = true;
      removeBtn.hidden = true;
      return;
    }
    const detail = status.error ? ` (${status.error})` : '';
    statusEl.textContent = `Движок UniDoc не установлен${detail}. Отдельный пакет ~41 МБ, не входит в engine pack.`;
    installBtn.hidden = false;
    installBtn.textContent = busy === 'install' ? 'Установка…' : 'Установить движок UniDoc';
    installBtn.disabled = Boolean(busy);
    removeBtn.hidden = true;
  }
}

async function refreshUnidocPack() {
  if (!state.apiOnline) return;
  try {
    const response = await fetch(`${apiUrl()}/unidoc-pack`, { cache: 'no-store' });
    if (response.status === 404) {
      state.unidocPackLoaded = false;
      state.unidocPack = null;
      $('unidoc-pack-status').textContent = UNIDOC_PACK_OUTDATED_API_MESSAGE;
      $('unidoc-pack-install').hidden = true;
      $('unidoc-pack-remove').hidden = true;
      return;
    }
    if (!response.ok) throw new Error(await errorDetail(response));
    const status = await response.json();
    state.unidocPackLoaded = true;
    if (status?.engines) updateEngineAvailability(status.engines);
    updateUnidocPackStatus(status);
  } catch (error) {
    state.unidocPackLoaded = false;
    $('unidoc-pack-status').textContent = `Не удалось проверить движок UniDoc: ${humanizeUnidocPackError(error?.message || error)}`;
    $('unidoc-pack-install').hidden = true;
    $('unidoc-pack-remove').hidden = true;
  }
}

async function refreshAfterUnidocChange(status) {
  state.unidocPackBusy = null;
  state.unidocPackLoaded = true;
  if (status?.engines) updateEngineAvailability(status.engines);
  updateUnidocPackStatus(status);
  await refreshAutoApiUrl();
  await checkHealth(true);
  await refreshUnidocPack();
}

async function onUnidocInstallClick() {
  if (state.unidocPackBusy) return;
  if (!state.apiOnline) {
    toast('Локальный API недоступен — установка UniDoc невозможна', 'error');
    return;
  }
  state.unidocPackBusy = 'install';
  updateUnidocPackStatus(state.unidocPack || { installed: false, expected_version: '0.2.0' });
  $('unidoc-pack-status').textContent = 'Скачиваем и устанавливаем движок UniDoc (~41 МБ)…';
  try {
    const response = await fetch(`${apiUrl()}/unidoc-pack/install`, { method: 'POST' });
    if (!response.ok) throw new Error(await errorDetail(response));
    const status = await response.json();
    updateUnidocPackStatus(status);
    $('unidoc-pack-status').textContent = 'Движок UniDoc установлен — обновляем список движков…';
    state.unidocPackLoaded = false;
    await refreshAfterUnidocChange(status);
    toast(`Движок UniDoc v${status?.version || status?.expected_version || ''} установлен`, 'ok');
  } catch (error) {
    state.unidocPackBusy = null;
    const message = humanizeUnidocPackError(error?.message || error);
    updateUnidocPackStatus(state.unidocPack || { installed: false, expected_version: '0.2.0' });
    $('unidoc-pack-status').textContent = `Ошибка установки UniDoc: ${message}`;
    toast(`Не удалось установить движок UniDoc: ${message}`, 'error');
  } finally {
    state.unidocPackBusy = null;
  }
}

async function onUnidocRemoveClick() {
  if (state.unidocPackBusy) return;
  if (!state.apiOnline) {
    toast('Локальный API недоступен — удаление UniDoc невозможно', 'error');
    return;
  }
  if (!window.confirm('Удалить движок UniDoc? Пакет ~41 МБ придётся скачать заново.')) return;
  state.unidocPackBusy = 'remove';
  updateUnidocPackStatus(state.unidocPack || { installed: false, expected_version: '0.2.0' });
  try {
    const response = await fetch(`${apiUrl()}/unidoc-pack`, { method: 'DELETE' });
    if (!response.ok) throw new Error(await errorDetail(response));
    const status = await response.json();
    updateUnidocPackStatus(status);
    state.unidocPackLoaded = false;
    await refreshAfterUnidocChange(status);
    toast('Движок UniDoc удалён', 'ok');
  } catch (error) {
    state.unidocPackBusy = null;
    const message = humanizeUnidocPackError(error?.message || error);
    updateUnidocPackStatus(state.unidocPack || { installed: false, expected_version: '0.2.0' });
    $('unidoc-pack-status').textContent = `Ошибка удаления UniDoc: ${message}`;
    toast(`Не удалось удалить движок UniDoc: ${message}`, 'error');
  } finally {
    state.unidocPackBusy = null;
  }
}

function fileExt(name) {
  const match = /\.([^.\\/]+)$/.exec(String(name || ''));
  return match ? match[1].toLowerCase() : '';
}

function isImageFile(file) {
  if (!file) return false;
  const ext = fileExt(file.name);
  return IMAGE_EXTENSIONS.has(ext) || String(file.type || '').startsWith('image/');
}

function isPdfFile(file) {
  if (!file) return false;
  return fileExt(file.name) === 'pdf' || file.type === 'application/pdf';
}

function isSupportedFile(file) {
  return isPdfFile(file) || isImageFile(file);
}

function fileBadge(name) {
  const ext = fileExt(name);
  if (!ext) return 'PDF';
  if (ext === 'jpeg') return 'JPG';
  return ext.toUpperCase().slice(0, 4);
}

function baseName(name) {
  return String(name || '').replace(/\.[^./\\]+$/, '') || String(name || '');
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return '';
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10240 ? 1 : 0)} КБ`;
  return `${(bytes / 1024 / 1024).toFixed(1)} МБ`;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function toast(message, kind = 'ok') {
  const node = el('div', `toast toast-${kind}`, message);
  $('toasts').appendChild(node);
  window.setTimeout(() => {
    node.style.opacity = '0';
    node.style.transition = 'opacity .25s';
    window.setTimeout(() => node.remove(), 280);
  }, 4200);
}

function currentItem() {
  return state.items.find((item) => item.id === state.selectedId) || null;
}

async function errorDetail(response) {
  try {
    const data = await response.json();
    if (typeof data?.detail === 'string') return data.detail;
    if (Array.isArray(data?.detail)) return data.detail.map((d) => d.msg || JSON.stringify(d)).join('; ');
    return JSON.stringify(data);
  } catch {
    return `${response.status} ${response.statusText}`;
  }
}

/* ------------------------------------------------------------------ API health */

async function checkHealth(silent = false) {
  if (state.healthChecking) return state.apiOnline;
  state.healthChecking = true;
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 2400);
  try {
    const response = await fetch(`${apiUrl()}/health`, { signal: controller.signal, cache: 'no-store' });
    if (!response.ok) throw new Error(`${response.status}`);
    const data = await response.json();
    const wasOnline = state.apiOnline;
    state.apiOnline = true;
    state.apiEverOnline = true;
    state.apiLastOnlineAt = Date.now();
    $('api-status').className = 'api-pill api-online';
    const engines = Object.entries(data.engines || {}).filter(([, ok]) => ok).map(([name]) => name).join(', ');
    $('api-status-text').textContent = `API на связи · ${data.version || ''}`;
    $('api-status').title = `Доступные движки: ${engines || 'native'}`;
    updateEngineAvailability(data.engines || {});
    if ((!wasOnline || !state.unidocPackLoaded) && !state.unidocPackBusy) {
      refreshUnidocPack();
    }
    $('api-hint').textContent = 'Локальный сервис отвечает; документы обрабатываются на этом компьютере.';
    if (!silent) toast('Локальный API доступен', 'ok');
    return true;
  } catch (error) {
    state.apiOnline = false;
    // Cold start: PyInstaller unpacks the sidecar and Windows/AV may scan it;
    // keep showing "starting" instead of a scary offline error for a while.
    const recentlyOnline = state.apiEverOnline && Date.now() - state.apiLastOnlineAt < 15000;
    const starting = (!state.apiEverOnline && Date.now() - state.bootedAt < 25000) || recentlyOnline;
    if (starting) {
      $('api-status').className = 'api-pill api-checking';
      $('api-status-text').textContent = state.apiEverOnline ? 'Перезапускаем локальный API…' : 'Запускаем локальный API…';
      $('api-status').title = String(error);
      $('api-hint').textContent = 'Первый запуск локального сервиса может занять несколько секунд, подождите…';
      window.setTimeout(() => {
        if (!state.apiOnline) checkHealth(true);
      }, 500);
      return false;
    }
    $('api-status').className = 'api-pill api-offline';
    $('api-status-text').textContent = 'API недоступен';
    $('api-status').title = String(error);
    const portForHint = state.activeApiPort || 8765;
    let hint = `Запустите сервис: pdftoall serve --port ${portForHint} (или uvicorn pdftoall.api:app --port ${portForHint})`;
    try {
      const invoke = tauriInvoke();
      if (invoke) {
        const info = await invoke('backend_status');
        const details = [];
        if (info?.error) details.push(`Ошибка запуска: ${info.error}`);
        else if (info && !info.sidecar) details.push('Рядом с приложением не найден pdftoall-api.exe');
        if (info?.log_path) details.push(`Лог: ${info.log_path}`);
        if (details.length) hint += ` ${details.join(' · ')}`;
      }
    } catch { /* diagnostics are best-effort */ }
    $('api-hint').textContent = hint;
    if (!silent) toast('Локальный API не отвечает — проверьте, что он запущен', 'error');
    // The bundled Tauri sidecar can take a second to unpack/start; retry quietly.
    window.setTimeout(() => {
      if (!state.apiOnline) checkHealth(true);
    }, 1200);
    return false;
  } finally {
    window.clearTimeout(timer);
    state.healthChecking = false;
  }
}

function scheduleHealth() {
  window.clearInterval(state.healthTimer);
  state.healthTimer = window.setInterval(() => {
    if (!document.hidden) checkHealth(true);
  }, 5000);
}

/* ------------------------------------------------------------------ files & queue */

function addFiles(fileList) {
  const incoming = Array.from(fileList).filter(isSupportedFile);
  if (!incoming.length) {
    toast('Нужны PDF или изображения (PNG, JPG, WebP, BMP, TIFF, GIF) — другие форматы не поддерживаются', 'warn');
    return;
  }
  const hasImage = incoming.some(isImageFile);
  for (const file of incoming) {
    state.items.push({
      id: `f${++state.idSeq}`,
      name: file.name,
      size: file.size,
      file,
      status: 'ready',
      progress: 0,
      stage: '',
      jobId: null,
      error: null,
      outputs: null,
      zipBytes: null,
      formats: [],
      engine: 'native',
      pollFailures: 0,
    });
  }
  if (!state.selectedId) state.selectedId = state.items[0].id;
  renderAll();
  toast(`Добавлено файлов: ${incoming.length}`, 'ok');
  if (
    hasImage
    && $('engine-select').value === 'auto'
    && state.apiOnline
    && !state.engines?.docling
    && !state.engines?.marker
  ) {
    toast('Для редактируемого текста из изображений установите движки OCR (кнопка в панели слева). Без них auto не распознаёт изображения; native вставит их картинкой.', 'warn');
  }
}

async function removeItem(item) {
  if (item.jobId) {
    await cancelJobOnServer(item.jobId);
    await deleteJobOnServer(item.jobId);
  }
  const index = state.items.findIndex((entry) => entry.id === item.id);
  if (index === -1) return;
  state.items.splice(index, 1);
  if (state.selectedId === item.id) {
    const next = state.items[Math.min(index, state.items.length - 1)] || null;
    state.selectedId = next ? next.id : null;
  }
  renderAll();
}

function retryItem(item) {
  item.status = 'ready';
  item.progress = 0;
  item.stage = '';
  item.error = null;
  item.outputs = null;
  item.zipBytes = null;
  item.jobId = null;
  item.pollFailures = 0;
  state.selectedId = item.id;
  renderAll();
}

function activeStatus(status) {
  return ['uploading', 'queued', 'running', 'cancelling'].includes(status);
}

function statusText(item) {
  switch (item.status) {
    case 'ready': return 'Готов к конвертации';
    case 'uploading': return 'Отправка в локальный API…';
    case 'queued': return 'В очереди…';
    case 'running': return `${Math.round(item.progress * 100)}% · ${item.stage || 'конвертация'}`;
    case 'cancelling': return 'Останавливаем…';
    case 'done': return 'Готово';
    case 'failed': return item.error || 'Ошибка конвертации';
    case 'cancelled': return 'Отменено';
    default: return item.status;
  }
}

function humanizeJobError(message) {
  const text = String(message || '');
  if (/image OCR needs an OCR engine/i.test(text)) {
    return 'Для редактируемого текста из изображения нужен OCR-движок. Установите движки OCR в панели слева — изображение распознаётся в редактируемый текст. Либо выберите движок native, тогда изображение будет вставлено картинкой.';
  }
  if (/no OCR engine is installed/i.test(text)) {
    return 'Для этого файла нужен OCR-движок. Установите движки OCR в панели слева (кнопка «Установить движки OCR») или выберите native — страницы будут вставлены картинками.';
  }
  if (/unidoc engine binary not found/i.test(text)) {
    return 'Движок UniDoc не установлен. Установите его в панели слева (кнопка «Установить движок UniDoc») или задайте переменную UNIDOC_ENGINE_BIN / добавьте unidoc-engine в PATH.';
  }
  if (/unidoc engine timed out/i.test(text)) {
    return 'Движок UniDoc не успел обработать файл (таймаут). Увеличьте значение UNIDOC_TIMEOUT (в секундах) или упростите документ.';
  }
  if (/unidoc failed \(exit 3\)|fetch_models\.py|UNIDOC_MODELS_DIR/i.test(text)) {
    return 'OCR-модели UniDoc не найдены или не загрузились. Переустановите движок UniDoc в панели слева или укажите каталог моделей через UNIDOC_MODELS_DIR.';
  }
  if (/PDF is password-protected/i.test(text)) {
    return 'PDF защищён паролем — снимите пароль и повторите конвертацию.';
  }
  if (/cannot read PDF|cannot read image|unsupported input|unidoc rejected the input file|invalid unidoc image/i.test(text)) {
    return 'Не удалось прочитать файл: он повреждён или этот формат не поддерживается.';
  }
  return text;
}

function createQueueCard(item) {
  const card = el('div', `queue-card status-${item.status}${item.id === state.selectedId ? ' selected' : ''}`);
  card.dataset.id = item.id;
  card.tabIndex = 0;
  card.setAttribute('role', 'button');
  card.setAttribute('aria-label', `${item.name}: ${statusText(item)}`);
  card.addEventListener('click', () => selectItem(item.id));
  card.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      selectItem(item.id);
    }
  });

  const top = el('div', 'q-top');
  const imageItem = isImageFile(item.file);
  const badge = el('span', `pdf-badge${imageItem ? ' img-badge' : ''}`, fileBadge(item.name));
  top.appendChild(badge);
  const text = el('div', 'q-text');
  text.appendChild(el('div', 'q-name', item.name));
  text.title = item.name;
  text.appendChild(el('div', 'q-size', formatBytes(item.size)));
  top.appendChild(text);
  const remove = el('button', 'q-remove', '×');
  remove.type = 'button';
  remove.title = 'Убрать из очереди';
  remove.setAttribute('aria-label', `Убрать ${item.name}`);
  remove.addEventListener('click', (event) => {
    event.stopPropagation();
    removeItem(item);
  });
  top.appendChild(remove);
  card.appendChild(top);

  const status = el('div', 'q-status');
  status.title = statusText(item);
  status.appendChild(el('span', 'q-status-dot'));
  status.appendChild(el('span', 'q-status-text', statusText(item)));
  card.appendChild(status);

  const progress = el('div', 'q-progress');
  const fill = el('div', 'q-progress-fill');
  const pct = item.status === 'done' ? 100 : Math.max(0, Math.min(100, Math.round((item.progress || 0) * 100)));
  fill.style.width = `${pct}%`;
  progress.appendChild(fill);
  card.appendChild(progress);

  const actions = el('div', 'q-actions');
  if (activeStatus(item.status)) {
    const cancel = el('button', 'q-mini-btn danger', item.status === 'cancelling' ? 'Останавливаем…' : 'Отменить');
    cancel.type = 'button';
    cancel.disabled = item.status === 'cancelling';
    cancel.addEventListener('click', (event) => {
      event.stopPropagation();
      cancelItem(item);
    });
    actions.appendChild(cancel);
  } else if (item.status === 'failed' || item.status === 'cancelled') {
    const retry = el('button', 'q-mini-btn', 'Повторить');
    retry.type = 'button';
    retry.addEventListener('click', (event) => {
      event.stopPropagation();
      retryItem(item);
    });
    actions.appendChild(retry);
  } else if (item.status === 'done') {
    const downloads = el('div', 'q-formats');
    for (const fmt of FORMATS) {
      if (item.outputs && item.outputs[fmt]) downloads.appendChild(el('span', 'q-fmt-tag', fmt.toUpperCase()));
    }
    actions.appendChild(downloads);
  }
  card.appendChild(actions);
  return card;
}

function updateQueueCard(item) {
  const old = document.querySelector(`.queue-card[data-id="${item.id}"]`);
  if (!old) return;
  old.replaceWith(createQueueCard(item));
}

function renderQueue() {
  const strip = $('queue-strip');
  strip.hidden = state.items.length === 0;
  const list = $('queue-list');
  list.replaceChildren(...state.items.map(createQueueCard));
}

function updateToolbar() {
  const items = state.items;
  const done = items.filter((item) => item.status === 'done').length;
  const active = items.filter((item) => activeStatus(item.status)).length;
  const failed = items.filter((item) => item.status === 'failed').length;
  const runnable = items.filter((item) => ['ready', 'failed', 'cancelled'].includes(item.status)).length;
  const ready = items.filter((item) => item.status === 'ready').length;

  $('btn-start').disabled = runnable === 0;
  $('btn-start').textContent = runnable > 0 ? `Конвертировать (${runnable})` : 'Конвертировать';
  $('btn-cancel-all').disabled = active === 0;
  $('btn-clear').disabled = items.length === 0;

  if (!items.length) {
    $('queue-summary').textContent = 'Перетащите файлы в окно или добавьте через панель слева';
    return;
  }
  const parts = [`Файлов: ${items.length}`];
  if (ready) parts.push(`готово к запуску: ${ready}`);
  if (active) parts.push(`в работе: ${active}`);
  if (done) parts.push(`готово: ${done}`);
  if (failed) parts.push(`ошибок: ${failed}`);
  $('queue-summary').textContent = parts.join(' · ');
}

function renderAll() {
  renderQueue();
  updateToolbar();
  renderSelection();
}

/* ------------------------------------------------------------------ selection & source preview */

function selectItem(id) {
  if (state.selectedId === id) return;
  state.selectedId = id;
  state.resultTab = null;
  renderQueue();
  renderSelection();
}

function cancelPdfPreview() {
  state.pdfRenderToken += 1;
  if (state.pdfLoadingTask) {
    state.pdfLoadingTask.destroy().catch(() => {});
    state.pdfLoadingTask = null;
  }
  if (state.pdfObjectUrl) {
    URL.revokeObjectURL(state.pdfObjectUrl);
    state.pdfObjectUrl = null;
  }
}

function pdfPlaceholder(title, text, kind = '') {
  const wrap = el('div', 'preview-placeholder');
  wrap.appendChild(el('div', `placeholder-icon ${kind}`, kind === 'error' ? '!' : 'PDF'));
  wrap.appendChild(el('strong', '', title));
  wrap.appendChild(el('p', '', text));
  return wrap;
}

async function renderPdfPreview(item) {
  const container = $('pdf-preview');
  container.replaceChildren();
  cancelPdfPreview();
  const token = ++state.pdfRenderToken;
  const title = $('source-title');
  if (title) title.textContent = 'Исходный PDF';
  $('source-meta').textContent = `${formatBytes(item.size)} · PDF`;

  const loading = el('div', 'pdf-page');
  loading.style.minHeight = '300px';
  loading.style.display = 'grid';
  loading.style.placeItems = 'center';
  loading.style.color = '#7a837c';
  loading.style.fontSize = '12px';
  loading.textContent = 'Рендерим страницы PDF…';
  container.appendChild(loading);

  try {
    const data = new Uint8Array(await item.file.arrayBuffer());
    if (token !== state.pdfRenderToken) return;
    const loadingTask = pdfjsLib.getDocument({ data, standardFontDataUrl: STANDARD_FONTS_URL });
    state.pdfLoadingTask = loadingTask;
    const pdf = await loadingTask.promise;
    if (token !== state.pdfRenderToken) return;
    container.replaceChildren();
    const pageLimit = Math.min(pdf.numPages, 60);
    if (pdf.numPages > pageLimit) {
      container.appendChild(el('div', 'preview-note', `Показаны первые ${pageLimit} из ${pdf.numPages} страниц`));
    }
    for (let pageNumber = 1; pageNumber <= pageLimit; pageNumber += 1) {
      if (token !== state.pdfRenderToken) return;
      const page = await pdf.getPage(pageNumber);
      if (token !== state.pdfRenderToken) return;
      const viewport = page.getViewport({ scale: 1.5 });
      const pageWrap = el('div', 'pdf-page');
      const canvas = document.createElement('canvas');
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      pageWrap.appendChild(canvas);
      pageWrap.appendChild(el('div', 'pdf-page-label', `Страница ${pageNumber} из ${pdf.numPages}`));
      container.appendChild(pageWrap);
      const context = canvas.getContext('2d', { alpha: false });
      await page.render({ canvasContext: context, viewport }).promise;
    }
  } catch (error) {
    if (token !== state.pdfRenderToken) return;
    container.replaceChildren(pdfPlaceholder(
      'Не удалось показать PDF',
      `Файл всё равно можно конвертировать. ${error?.message || error}`,
      'warn',
    ));
  }
}

function renderImagePreview(item) {
  const container = $('pdf-preview');
  container.replaceChildren();
  cancelPdfPreview();
  const token = ++state.pdfRenderToken;
  const badge = fileBadge(item.name);
  const title = $('source-title');
  if (title) title.textContent = 'Исходное изображение';
  $('source-meta').textContent = `${formatBytes(item.size)} · ${badge}`;

  const pageWrap = el('div', 'pdf-page image-page');
  const img = document.createElement('img');
  img.className = 'source-image';
  img.alt = item.name;
  img.draggable = false;
  const url = URL.createObjectURL(item.file);
  state.pdfObjectUrl = url;
  img.addEventListener('load', () => {
    if (token !== state.pdfRenderToken) return;
    pageWrap.appendChild(el('div', 'pdf-page-label', `${img.naturalWidth} × ${img.naturalHeight} px`));
  });
  img.addEventListener('error', () => {
    if (token !== state.pdfRenderToken) return;
    container.replaceChildren(pdfPlaceholder(
      'Не удалось показать изображение',
      `Формат ${badge} не поддерживается встроенным просмотрщиком. Файл всё равно можно конвертировать.`,
      'warn',
    ));
  });
  img.src = url;
  pageWrap.appendChild(img);
  container.appendChild(pageWrap);
}

function renderSourcePreview(item) {
  if (isImageFile(item.file)) {
    renderImagePreview(item);
  } else {
    renderPdfPreview(item);
  }
}

function renderSelection() {
  const item = currentItem();
  $('empty-state').hidden = Boolean(item);
  $('preview-shell').hidden = !item;
  if (!item) {
    cancelPdfPreview();
    state.previewedItemId = null;
    return;
  }
  if (state.previewedItemId !== item.id) {
    state.previewedItemId = item.id;
    state.resultTab = null;
    renderSourcePreview(item);
  }
  renderResultPanel(item);
}

/* ------------------------------------------------------------------ conversion jobs */

async function cancelJobOnServer(jobId) {
  if (!jobId) return;
  try { await fetch(`${apiUrl()}/jobs/${jobId}/cancel`, { method: 'POST' }); } catch { /* offline */ }
}

async function deleteJobOnServer(jobId) {
  if (!jobId) return;
  try { await fetch(`${apiUrl()}/jobs/${jobId}`, { method: 'DELETE' }); } catch { /* ignore */ }
}

function ensurePolling() {
  if (state.pollTimer) return;
  state.pollTimer = window.setInterval(pollJobs, 350);
}

async function startItem(item, formats, engine, docxMode) {
  item.status = 'uploading';
  item.progress = 0.01;
  item.stage = 'Отправка на локальный API…';
  item.error = null;
  item.outputs = null;
  item.zipBytes = null;
  item.jobId = null;
  item.formats = formats;
  item.engine = engine;
  item.docxMode = docxMode;
  item.pollFailures = 0;
  updateQueueCard(item);
  renderToolbarAndSelection(item);

  try {
    const fd = new FormData();
    fd.append('files', item.file, item.file.name);
    fd.append('formats', formats.join(','));
    fd.append('engine', engine);
    fd.append('docx_mode', docxMode);
    const response = await fetch(`${apiUrl()}/jobs`, { method: 'POST', body: fd });
    if (!response.ok) throw new Error(await errorDetail(response));
    const job = await response.json();
    item.jobId = job.id;
    item.status = job.status === 'running' ? 'running' : 'queued';
    item.stage = job.stage || 'В очереди';
    item.progress = Math.max(item.progress, job.progress || 0.01);
    ensurePolling();
  } catch (error) {
    item.status = 'failed';
    item.stage = 'Ошибка';
    item.error = humanizeJobError(error?.message || String(error));
  }
  updateQueueCard(item);
  renderToolbarAndSelection(item);
}

function renderToolbarAndSelection(item) {
  updateToolbar();
  if (item && item.id === state.selectedId) renderResultPanel(item);
}

async function finishItem(item, jobId) {
  item.stage = 'Сборка результата…';
  updateQueueCard(item);
  const response = await fetch(`${apiUrl()}/jobs/${jobId}/result`, { cache: 'no-store' });
  if (!response.ok) throw new Error(await errorDetail(response));
  const zipBytes = new Uint8Array(await response.arrayBuffer());
  const entries = fflate.unzipSync(zipBytes);
  const outputs = {};
  for (const [name, data] of Object.entries(entries)) {
    const ext = name.split('.').pop().toLowerCase();
    if (FORMATS.includes(ext)) outputs[ext] = data;
  }
  if (!Object.keys(outputs).length) throw new Error('в результате не найдено Office-файлов');
  item.outputs = outputs;
  item.zipBytes = zipBytes;
  item.progress = 1;
  item.stage = 'Готово';
  item.status = 'done';
  item.jobId = null;
  await deleteJobOnServer(jobId);
}

async function pollJobs() {
  if (state.polling) return;
  state.polling = true;
  const active = state.items.filter(
    (item) => item.jobId && ['uploading', 'queued', 'running', 'cancelling'].includes(item.status),
  );
  if (!active.length) {
    window.clearInterval(state.pollTimer);
    state.pollTimer = null;
    state.polling = false;
    updateToolbar();
    return;
  }
  await Promise.all(active.map(async (item) => {
    const jobId = item.jobId;
    if (!jobId) return;
    try {
      const response = await fetch(`${apiUrl()}/jobs/${jobId}`, { cache: 'no-store' });
      if (!response.ok) throw new Error(await errorDetail(response));
      const job = await response.json();
      if (item.jobId !== jobId) return;
      item.pollFailures = 0;
      item.progress = Math.max(0, Math.min(1, job.progress || 0));
      item.stage = job.stage || '';
      if (job.status === 'running' || job.status === 'queued') {
        item.status = job.status;
      } else if (job.status === 'cancelling') {
        item.status = 'cancelling';
      } else if (job.status === 'done') {
        await finishItem(item, jobId);
      } else if (job.status === 'failed') {
        item.status = 'failed';
        item.stage = 'Ошибка';
        item.error = humanizeJobError(job.error || 'Ошибка конвертации');
        item.jobId = null;
        await deleteJobOnServer(jobId);
      } else if (job.status === 'cancelled') {
        item.status = 'cancelled';
        item.stage = 'Отменено';
        item.jobId = null;
        await deleteJobOnServer(jobId);
      }
    } catch (error) {
      item.pollFailures = (item.pollFailures || 0) + 1;
      if (item.pollFailures >= 5) {
        item.status = 'failed';
        item.stage = 'Ошибка связи';
        item.error = `Потеряна связь с локальным API: ${error?.message || error}`;
        item.jobId = null;
      }
    }
    updateQueueCard(item);
    if (item.id === state.selectedId) renderResultPanel(item);
  }));
  state.polling = false;
  updateToolbar();
}

async function startAll() {
  const formats = selectedFormats();
  if (!formats.length) {
    toast('Выберите хотя бы один выходной формат', 'warn');
    return;
  }
  if (!state.apiOnline) {
    const ok = await checkHealth(true);
    if (!ok) {
      toast('Локальный API недоступен — запустите uvicorn pdftoall.api:app --port 8765', 'error');
      return;
    }
  }
  const engine = $('engine-select').value;
  const docxMode = $('docx-mode-select').value;
  const targets = state.items.filter((item) => ['ready', 'failed', 'cancelled'].includes(item.status));
  if (!targets.length) return;
  saveSettings();
  for (const item of targets) {
    startItem(item, formats, engine, docxMode);
  }
}

async function cancelItem(item) {
  if (!item.jobId || !activeStatus(item.status) || item.status === 'cancelling') return;
  item.status = 'cancelling';
  item.stage = 'Останавливаем…';
  updateQueueCard(item);
  if (item.id === state.selectedId) renderResultPanel(item);
  updateToolbar();
  await cancelJobOnServer(item.jobId);
  ensurePolling();
}

async function cancelAll() {
  const active = state.items.filter((item) => activeStatus(item.status));
  await Promise.all(active.map((item) => cancelItem(item)));
}

async function clearAll() {
  const active = state.items.filter((item) => item.jobId && activeStatus(item.status));
  await Promise.all(active.map(async (item) => {
    await cancelJobOnServer(item.jobId);
    await deleteJobOnServer(item.jobId);
  }));
  state.items = [];
  state.selectedId = null;
  state.previewedItemId = null;
  state.resultTab = null;
  cancelPdfPreview();
  renderAll();
}

/* ------------------------------------------------------------------ result preview */

function placeholderForStatus(item) {
  const wrap = el('div', 'preview-placeholder');
  if (item.status === 'ready') {
    wrap.appendChild(el('div', 'placeholder-icon', '→'));
    wrap.appendChild(el('strong', '', 'Файл готов к конвертации'));
    wrap.appendChild(el('p', '', 'Нажмите «Конвертировать» — здесь появится предпросмотр DOCX, XLSX, PPTX или Markdown.'));
  } else if (activeStatus(item.status)) {
    wrap.appendChild(el('div', 'placeholder-icon', '◌'));
    wrap.appendChild(el('strong', '', item.status === 'cancelling' ? 'Останавливаем задание…' : 'Идёт конвертация…'));
    wrap.appendChild(el('p', '', item.stage || statusText(item)));
    const progress = el('div', 'placeholder-progress');
    const fill = el('i');
    fill.style.width = `${Math.round((item.progress || 0) * 100)}%`;
    progress.appendChild(fill);
    wrap.appendChild(progress);
  } else if (item.status === 'failed') {
    wrap.appendChild(el('div', 'placeholder-icon error', '!'));
    wrap.appendChild(el('strong', '', 'Не удалось сконвертировать'));
    const errorText = item.error || 'Неизвестная ошибка';
    wrap.appendChild(el('p', '', errorText));
    const retry = el('button', 'btn btn-ghost', 'Повторить');
    retry.type = 'button';
    retry.addEventListener('click', () => {
      retryItem(item);
      startAll();
    });
    wrap.appendChild(retry);
    if (/OCR-движ/i.test(errorText) && !state.engines?.docling && !state.engines?.marker) {
      const install = el('button', 'btn btn-primary', 'Установить движки OCR');
      install.type = 'button';
      install.addEventListener('click', () => {
        onEnginePackClick();
      });
      wrap.appendChild(install);
    }
  } else if (item.status === 'cancelled') {
    wrap.appendChild(el('div', 'placeholder-icon warn', '×'));
    wrap.appendChild(el('strong', '', 'Конвертация отменена'));
    wrap.appendChild(el('p', '', 'Файл остался в очереди — можно запустить снова.'));
    const retry = el('button', 'btn btn-ghost', 'Запустить снова');
    retry.type = 'button';
    retry.addEventListener('click', () => {
      retryItem(item);
      startAll();
    });
    wrap.appendChild(retry);
  } else {
    wrap.appendChild(el('div', 'placeholder-icon', '…'));
    wrap.appendChild(el('strong', '', 'Ожидаем результат'));
  }
  return wrap;
}

function renderResultPanel(item) {
  const meta = $('result-meta');
  const tabs = $('result-tabs');
  const actions = $('download-actions');
  const body = $('result-preview');
  const formats = item.status === 'done' && item.outputs
    ? FORMATS.filter((fmt) => Boolean(item.outputs[fmt]))
    : [];

  if (!formats.length) {
    tabs.replaceChildren();
    actions.replaceChildren();
    meta.textContent = statusText(item);
    body.replaceChildren(placeholderForStatus(item));
    state.resultRenderToken += 1;
    return;
  }

  if (!formats.includes(state.resultTab)) state.resultTab = formats[0];
  const active = state.resultTab;
  meta.textContent = `${item.name} → ${formats.map((f) => f.toUpperCase()).join(' · ')} · готово`;

  tabs.replaceChildren(...formats.map((fmt) => {
    const btn = el('button', `tab-btn${fmt === active ? ' active' : ''}`, fmt.toUpperCase());
    btn.type = 'button';
    btn.setAttribute('role', 'tab');
    btn.setAttribute('aria-selected', String(fmt === active));
    btn.addEventListener('click', () => {
      state.resultTab = fmt;
      renderResultPanel(item);
    });
    return btn;
  }));

  actions.replaceChildren();
  const dl = el('button', 'dl-btn', `Скачать ${active.toUpperCase()}`);
  dl.type = 'button';
  dl.addEventListener('click', () => downloadOutput(item, active));
  actions.appendChild(dl);
  if (item.zipBytes) {
    const zip = el('button', 'dl-btn', 'Скачать ZIP');
    zip.type = 'button';
    zip.addEventListener('click', () => saveBytes(`${baseName(item.name)}-pdftoall.zip`, item.zipBytes, MIME.zip));
    actions.appendChild(zip);
  }

  const token = ++state.resultRenderToken;
  const loading = el('div', 'preview-placeholder');
  loading.appendChild(el('div', 'placeholder-icon', '◌'));
  loading.appendChild(el('strong', '', 'Готовим предпросмотр…'));
  body.replaceChildren(loading);

  const data = item.outputs[active];
  renderResultContent(active, data, body, item, token).catch((error) => {
    if (token !== state.resultRenderToken) return;
    body.replaceChildren(placeholderForStatus({ ...item, status: 'failed', error: `Предпросмотр не построен: ${error?.message || error}` }));
  });
}

function asArrayBuffer(bytes) {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
}

/* flow-preview-fix:start */
function fixFlowPreview(bodyHost, styleHost) {
  // docx-preview renders anchored full-page shapes (the transparent vector
  // decoration layer of forms: underlines, boxes) as in-flow images, pushing
  // all text down by one page. Move page-sized images to absolute page
  // backgrounds behind the article content.
  for (const section of bodyHost.querySelectorAll('section.docx')) {
    const pageW = parseFloat(section.style.width);
    const pageH = parseFloat(section.style.minHeight || section.style.height);
    if (!(pageW > 0 && pageH > 0)) continue;
    let moved = false;
    for (const img of [...section.querySelectorAll('img')]) {
      const w = parseFloat(img.style.width);
      const h = parseFloat(img.style.height);
      if (!(w > 0 && h > 0)) continue;
      if (Math.abs(w - pageW) > 2.5 || Math.abs(h - pageH) > 2.5) continue;
      const holder = img.parentElement;
      section.insertBefore(img, section.firstChild);
      if (holder && holder !== section && !holder.textContent.trim() && !holder.children.length) {
        holder.remove();
      }
      img.style.position = 'absolute';
      img.style.left = '0';
      img.style.top = '0';
      img.style.width = `${pageW}pt`;
      img.style.height = `${pageH}pt`;
      img.style.zIndex = '0';
      img.style.pointerEvents = 'none';
      moved = true;
    }
    if (moved) {
      section.style.position = 'relative';
      const article = section.querySelector(':scope > article');
      if (article) {
        article.style.position = 'relative';
        article.style.zIndex = '1';
      }
    }
  }
  // docx-preview merges the linked Heading Char style (blue, theme font) into
  // heading spans; our generated headings are explicit runs, so a plain
  // (non-!important) override restores the styles.xml heading look while
  // inline run colors/fonts still win.
  const style = document.createElement('style');
  style.textContent = [
    'p.docx_heading1 span,p.docx_heading2 span,p.docx_heading3 span,p.docx_heading4 span{color:#000;font-family:Arial,sans-serif;}',
  ].join('\n');
  styleHost.appendChild(style);
  stretchJustifiedBreaks(bodyHost);
}

function stretchJustifiedBreaks(root) {
  // Browsers do not justify the line before a forced <br/>, but Word does
  // when the break is inside a justified paragraph. Split such paragraphs
  // into per-source-line blocks and stretch every segment but the last.
  for (const p of [...root.querySelectorAll('p')]) {
    if (!p.querySelector('br')) continue;
    if (getComputedStyle(p).textAlign !== 'justify') continue;
    const segments = [[]];
    for (const node of [...p.childNodes]) {
      const br = (node.nodeName === 'BR' ? node : node.querySelector?.('br'));
      if (br) {
        segments.push([]);
        continue;
      }
      segments[segments.length - 1].push(node);
    }
    if (segments.length < 2) continue;
    const lineHeight = getComputedStyle(p).lineHeight;
    const fragment = document.createDocumentFragment();
    segments.forEach((nodes, index) => {
      const div = document.createElement('div');
      div.style.textAlign = 'justify';
      if (index < segments.length - 1) div.style.textAlignLast = 'justify';
      if (lineHeight) div.style.lineHeight = lineHeight;
      if (!nodes.length) div.style.minHeight = '1em';
      for (const node of nodes) div.appendChild(node);
      fragment.appendChild(div);
    });
    p.replaceChildren(fragment);
  }
}
/* flow-preview-fix:end */

async function renderResultContent(fmt, data, container, item, token) {
  if (fmt === 'md') {
    const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
    renderMarkdownPreview(new TextDecoder('utf-8').decode(bytes), container);
    return;
  }
  if (fmt === 'docx') {
    if (!window.docx || !window.JSZip) throw new Error('docx-preview не загружен');
    const layoutHost = el('div', 'layout-preview');
    container.replaceChildren(layoutHost);
    let usedLayout = false;
    try {
      usedLayout = await tryRenderLayoutDocx(asArrayBuffer(data), layoutHost);
    } catch (error) {
      console.warn('layout preview failed, falling back to docx-preview', error);
    }
    if (token !== state.resultRenderToken) return;
    if (usedLayout) {
      for (const page of layoutHost.querySelectorAll('.lp-page')) {
        const width = page.scrollWidth || parseFloat(page.style.width) || 0;
        const available = Math.max(200, layoutHost.clientWidth);
        if (width > available) page.style.zoom = String((available / width) * 0.98);
      }
      return;
    }
    const styleHost = el('div', 'docx-style-host');
    const bodyHost = el('div', 'docx-body');
    container.replaceChildren(styleHost, bodyHost);
    await window.docx.renderAsync(
      asArrayBuffer(data),
      bodyHost,
      styleHost,
      { className: 'docx', inWrapper: true, breakPages: true, experimental: true },
    );
    if (token !== state.resultRenderToken) return;
    if (!bodyHost.childNodes.length) throw new Error('пустой документ');
    fixFlowPreview(bodyHost, styleHost);
    // docx-preview keeps the original page width; scale the rendered pages down to the pane.
    for (const page of bodyHost.querySelectorAll('section.docx')) {
      const width = page.scrollWidth;
      const available = Math.max(200, bodyHost.clientWidth);
      if (width > available) page.style.zoom = String((available / width) * 0.98);
    }
    return;
  }

  if (fmt === 'xlsx') {
    if (!window.JSZip) throw new Error('JSZip не загружен');
    const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
    let styledBook = null;
    try {
      styledBook = await parseXlsxWorkbook(bytes);
    } catch (error) {
      console.warn('styled XLSX preview failed, using SheetJS fallback', error);
    }
    if (token !== state.resultRenderToken) return;
    const wrap = el('div', 'result-toolbar');
    const sheetTabs = el('div', 'sheet-tabs');
    const tableHost = el('div');
    wrap.appendChild(sheetTabs);
    const preview = el('div');
    preview.appendChild(wrap);
    preview.appendChild(tableHost);
    container.replaceChildren(preview);

    if (styledBook && styledBook.sheetNames.length) {
      const renderStyledSheet = (name) => {
        for (const btn of sheetTabs.children) btn.classList.toggle('active', btn.dataset.name === name);
        renderXlsxSheet(styledBook, name, tableHost);
      };
      for (const name of styledBook.sheetNames) {
        const btn = el('button', 'tab-btn', name);
        btn.type = 'button';
        btn.dataset.name = name;
        btn.addEventListener('click', () => renderStyledSheet(name));
        sheetTabs.appendChild(btn);
      }
      const initial =
        styledBook.sheetNames.find((name) => !/^index$/i.test(name)) || styledBook.sheetNames[0];
      renderStyledSheet(initial);
      return;
    }

    if (!window.XLSX) throw new Error('SheetJS не загружен');
    const wb = window.XLSX.read(data, { type: 'array' });
    if (!wb.SheetNames.length) throw new Error('в книге нет листов');

    const renderSheet = (name) => {
      for (const btn of sheetTabs.children) btn.classList.toggle('active', btn.dataset.name === name);
      const sheet = wb.Sheets[name];
      const rows = window.XLSX.utils.sheet_to_json(sheet, { header: 1, raw: false, defval: '' });
      const maxRows = Math.min(rows.length, 220);
      const maxCols = Math.max(1, Math.min(rows.reduce((m, r) => Math.max(m, r.length), 0), 36));
      tableHost.replaceChildren();
      if (rows.length > maxRows) {
        tableHost.appendChild(el('p', 'preview-caption', `Показаны первые ${maxRows} из ${rows.length} строк`));
      }
      const tableWrap = el('div', 'xlsx-table-wrap');
      const table = el('table', 'xlsx-table');
      for (let r = 0; r < maxRows; r += 1) {
        const row = rows[r] || [];
        const tr = document.createElement('tr');
        for (let c = 0; c < maxCols; c += 1) {
          const cell = document.createElement(r === 0 ? 'th' : 'td');
          const value = row[c] ?? '';
          cell.textContent = String(value);
          if (r > 0 && /^[-+]?\d[\d\s.,%]*$/.test(String(value).trim())) cell.classList.add('num');
          tr.appendChild(cell);
        }
        table.appendChild(tr);
      }
      tableWrap.appendChild(table);
      tableHost.appendChild(tableWrap);
    };

    for (const name of wb.SheetNames) {
      const btn = el('button', 'tab-btn', name);
      btn.type = 'button';
      btn.dataset.name = name;
      btn.addEventListener('click', () => renderSheet(name));
      sheetTabs.appendChild(btn);
    }
    renderSheet(wb.SheetNames[0]);
    return;
  }

  if (fmt === 'pptx') {
    const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
    let rendered = false;
    if (window.JSZip) {
      try {
        rendered = await tryRenderPptxPreview(bytes, container);
      } catch (error) {
        console.warn('visual PPTX preview failed, using text fallback', error);
      }
    }
    if (token !== state.resultRenderToken) return;
    if (rendered) return;
    if (!window.fflate) throw new Error('fflate не загружен');
    const entries = window.fflate.unzipSync(data);
    const slideNames = Object.keys(entries)
      .filter((name) => /^ppt\/slides\/slide\d+\.xml$/.test(name))
      .sort((a, b) => Number(a.match(/(\d+)\.xml$/)[1]) - Number(b.match(/(\d+)\.xml$/)[1]));
    if (token !== state.resultRenderToken) return;
    if (!slideNames.length) throw new Error('в презентации нет слайдов');
    const decoder = new TextDecoder('utf-8');
    const parser = new DOMParser();
    const wrap = el('div', 'pptx-slides');
    if (slideNames.length > 40) {
      wrap.appendChild(el('p', 'preview-caption', `Показаны первые 40 из ${slideNames.length} слайдов`));
    }
    for (const name of slideNames.slice(0, 40)) {
      const xml = parser.parseFromString(decoder.decode(entries[name]), 'application/xml');
      const texts = Array.from(xml.getElementsByTagNameNS('*', 't')).map((node) => node.textContent.trim()).filter(Boolean);
      const card = el('div', 'pptx-slide');
      const head = el('div', 'pptx-slide-head');
      const index = Number(name.match(/(\d+)\.xml$/)[1]);
      head.appendChild(el('span', '', `Слайд ${index}`));
      head.appendChild(el('span', '', `${texts.length} текст. блоков`));
      card.appendChild(head);
      if (!texts.length) {
        card.appendChild(el('p', '', 'На слайде только изображения или графика'));
      } else {
        for (const text of texts.slice(0, 24)) card.appendChild(el('p', '', text));
        if (texts.length > 24) card.appendChild(el('p', '', `…ещё ${texts.length - 24} блоков`));
      }
      wrap.appendChild(card);
    }
    container.replaceChildren(wrap);
    return;
  }

  container.replaceChildren(placeholderForStatus({ ...item, status: 'failed', error: `Предпросмотр ${fmt.toUpperCase()} пока не поддерживается` }));
}

/* ------------------------------------------------------------------ saving files */

function bytesToBase64(bytes) {
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function tauriInvoke() {
  return window.__TAURI__?.core?.invoke || window.__TAURI__?.invoke || null;
}

async function saveBytes(name, bytes, mime) {
  const invoke = tauriInvoke();
  if (invoke) {
    try {
      const path = await invoke('save_file', { defaultName: name, dataBase64: bytesToBase64(bytes) });
      if (path) toast(`Сохранено: ${path}`, 'ok');
      else toast('Сохранение отменено', 'warn');
    } catch (error) {
      toast(`Не удалось сохранить файл: ${error}`, 'error');
    }
    return;
  }
  const blob = new Blob([bytes], { type: mime || 'application/octet-stream' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  toast(`Скачивание: ${name}`, 'ok');
}

function downloadOutput(item, fmt) {
  if (!item.outputs || !item.outputs[fmt]) return;
  saveBytes(`${baseName(item.name)}.${fmt}`, item.outputs[fmt], MIME[fmt]);
}

/* ------------------------------------------------------------------ events */

$('pick-files').addEventListener('click', () => $('file-input').click());
$('empty-pick').addEventListener('click', () => $('file-input').click());
$('pick-folder').addEventListener('click', () => $('folder-input').click());
$('file-input').addEventListener('change', (event) => {
  addFiles(event.target.files);
  event.target.value = '';
});
$('folder-input').addEventListener('change', (event) => {
  addFiles(event.target.files);
  event.target.value = '';
});

$('btn-start').addEventListener('click', startAll);
$('btn-cancel-all').addEventListener('click', cancelAll);
$('btn-clear').addEventListener('click', clearAll);

$('api-check').addEventListener('click', async () => {
  saveSettings();
  await checkHealth(false);
});
apiInput.addEventListener('keydown', (event) => {
  if (event.key === 'Enter') {
    event.preventDefault();
    saveSettings();
    checkHealth(false);
  }
});
$('engine-pack-install').addEventListener('click', onEnginePackClick);
$('unidoc-pack-install').addEventListener('click', onUnidocInstallClick);
$('unidoc-pack-remove').addEventListener('click', onUnidocRemoveClick);
$('engine-select').addEventListener('change', () => {
  updateEngineHint();
  saveSettings();
});
for (const fmt of FORMATS) {
  $(`fmt-${fmt}`).addEventListener('change', saveSettings);
}

function hasFiles(event) {
  return Array.from(event.dataTransfer?.types || []).includes('Files');
}

window.addEventListener('dragenter', (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  state.dragDepth += 1;
  $('drop-overlay').hidden = false;
});
window.addEventListener('dragover', (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'copy';
});
window.addEventListener('dragleave', (event) => {
  if (!hasFiles(event)) return;
  state.dragDepth = Math.max(0, state.dragDepth - 1);
  if (state.dragDepth === 0) $('drop-overlay').hidden = true;
});
window.addEventListener('drop', (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  state.dragDepth = 0;
  $('drop-overlay').hidden = true;
  if (event.dataTransfer?.files?.length) addFiles(event.dataTransfer.files);
});

window.addEventListener('beforeunload', () => {
  cancelPdfPreview();
});

/* ------------------------------------------------------------------ boot */

async function boot() {
  await refreshAutoApiUrl();
  renderAll();
  initEnginePack();
  checkHealth(true);
  scheduleHealth();
}

boot();
