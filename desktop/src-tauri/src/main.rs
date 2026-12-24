#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use base64::{engine::general_purpose::STANDARD, Engine as _};
use serde::Serialize;
use std::fs;
use std::fs::OpenOptions;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicU16, Ordering};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter, Manager, RunEvent};

const DEFAULT_API_PORT: u16 = 8765;
const API_PORT_MAX: u16 = 8799;
static ACTIVE_API_PORT: AtomicU16 = AtomicU16::new(DEFAULT_API_PORT);
const ENGINE_PACK_VERSION: &str = "1.0.11";
const ENGINE_PACK_URL: &str =
    "https://github.com/vkust/PdfToAll/releases/download/v0.1.34/pdftoall-engines-1.0.11-windows-x64.zip";

#[derive(Default)]
struct BackendInner {
    child: Option<Child>,
    error: Option<String>,
}

struct BackendProcess(Mutex<BackendInner>);

#[derive(Clone, Serialize)]
struct BackendStatus {
    ok: bool,
    port: u16,
    sidecar: Option<String>,
    error: Option<String>,
    log_path: Option<String>,
}

#[derive(Clone, Serialize)]
struct EnginePackStatus {
    installed: bool,
    version: Option<String>,
    path: Option<String>,
    expected_version: String,
    download_url: String,
}

/// Saves a converted file via the native Windows save dialog.
/// The frontend sends base64 because Tauri IPC is JSON; files are local and modest in size.
#[tauri::command]
fn save_file(default_name: String, data_base64: String) -> Result<Option<String>, String> {
    let bytes = STANDARD
        .decode(data_base64.as_bytes())
        .map_err(|err| format!("invalid file payload: {err}"))?;
    let safe_name: String = default_name
        .chars()
        .map(|ch| {
            if matches!(ch, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|') {
                '_'
            } else {
                ch
            }
        })
        .collect();
    let file_name = if safe_name.trim().is_empty() {
        "converted".to_string()
    } else {
        safe_name
    };

    let Some(path) = rfd::FileDialog::new().set_file_name(&file_name).save_file() else {
        return Ok(None);
    };
    fs::write(&path, bytes).map_err(|err| format!("cannot write {}: {err}", path.display()))?;
    Ok(Some(path.to_string_lossy().to_string()))
}

#[cfg(windows)]
fn hide_window(command: &mut Command) {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    command.creation_flags(CREATE_NO_WINDOW);
}

#[cfg(not(windows))]
fn hide_window(_command: &mut Command) {}

fn api_reachable(port: u16) -> bool {
    let Ok(addr) = format!("127.0.0.1:{port}").parse::<SocketAddr>() else {
        return false;
    };
    TcpStream::connect_timeout(&addr, Duration::from_millis(220)).is_ok()
}

fn active_api_port() -> u16 {
    ACTIVE_API_PORT.load(Ordering::Relaxed)
}

fn api_is_pdftoall(port: u16) -> bool {
    let Ok(addr) = format!("127.0.0.1:{port}").parse::<SocketAddr>() else {
        return false;
    };
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(700)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(300)));
    if stream
        .write_all(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        .is_err()
    {
        return false;
    }
    let mut text = String::new();
    let mut buf = [0u8; 2048];
    loop {
        match stream.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                text.push_str(&String::from_utf8_lossy(&buf[..n]));
                if text.len() > 4096 {
                    break;
                }
            }
            Err(_) => break,
        }
    }
    let low = text.to_ascii_lowercase();
    low.contains("\"status\":\"ok\"") && low.contains("\"version\"")
}

fn port_free(port: u16) -> bool {
    let Ok(addr) = format!("127.0.0.1:{port}").parse::<SocketAddr>() else {
        return false;
    };
    match TcpListener::bind(addr) {
        Ok(listener) => {
            drop(listener);
            true
        }
        Err(_) => false,
    }
}

fn choose_backend_port(preferred: Option<u16>) -> Result<Option<u16>, String> {
    if let Some(port) = preferred {
        if api_is_pdftoall(port) {
            return Ok(None); // an existing PdfToAll API on the preferred port
        }
        if !api_reachable(port) && port_free(port) {
            return Ok(Some(port));
        }
    } else if api_is_pdftoall(DEFAULT_API_PORT) {
        log_line(&format!("existing PdfToAll API on {DEFAULT_API_PORT}; reusing it"));
        return Ok(None);
    }
    if api_reachable(DEFAULT_API_PORT) {
        log_line(&format!(
            "port {DEFAULT_API_PORT} is occupied by another process; looking for a free port"
        ));
    }
    for candidate in DEFAULT_API_PORT..=API_PORT_MAX {
        if !api_reachable(candidate) && port_free(candidate) {
            return Ok(Some(candidate));
        }
    }
    Err(format!(
        "no free local TCP port in {DEFAULT_API_PORT}..{API_PORT_MAX}"
    ))
}

fn find_sidecar() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    let direct = dir.join("pdftoall-api.exe");
    if direct.is_file() {
        return Some(direct);
    }
    // Dev/frozen layouts may keep the target-triple suffix next to the binary.
    for entry in fs::read_dir(dir).ok()?.flatten() {
        let path = entry.path();
        if path.is_file() {
            if let Some(name) = path.file_name().and_then(|name| name.to_str()) {
                if name.starts_with("pdftoall-api-") && name.ends_with(".exe") {
                    return Some(path);
                }
            }
        }
    }
    None
}

fn log_root() -> Option<PathBuf> {
    if let Some(base) = std::env::var_os("LOCALAPPDATA") {
        return Some(PathBuf::from(base).join("PdfToAll").join("logs"));
    }
    std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/share/PdfToAll/logs"))
}

fn log_line(message: &str) {
    let Some(dir) = log_root() else {
        return;
    };
    if fs::create_dir_all(&dir).is_err() {
        return;
    }
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|value| value.as_secs())
        .unwrap_or(0);
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(dir.join("api.log")) {
        let _ = writeln!(file, "[{secs}] {message}");
    }
}

fn engine_root() -> Option<PathBuf> {
    if let Ok(custom) = std::env::var("PDFTOALL_ENGINE_PACK_DIR") {
        let trimmed = custom.trim();
        if !trimmed.is_empty() {
            return Some(PathBuf::from(trimmed));
        }
    }
    if let Some(base) = std::env::var_os("LOCALAPPDATA") {
        return Some(PathBuf::from(base).join("PdfToAll").join("engines"));
    }
    std::env::var_os("HOME").map(|home| {
        PathBuf::from(home)
            .join(".local")
            .join("share")
            .join("PdfToAll")
            .join("engines")
    })
}

fn engine_pack_dir() -> Option<PathBuf> {
    let pack = engine_root()?.join("pack");
    if pack.join("python").join("python.exe").is_file() && pack.join("VERSION").is_file() {
        Some(pack)
    } else {
        None
    }
}

fn engine_pack_url() -> String {
    std::env::var("PDFTOALL_ENGINE_PACK_URL")
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| ENGINE_PACK_URL.to_string())
}

fn engine_pack_status_inner() -> EnginePackStatus {
    let pack = engine_pack_dir();
    let version = pack
        .as_ref()
        .and_then(|path| fs::read_to_string(path.join("VERSION")).ok())
        .map(|text| text.trim().to_string())
        .filter(|text| !text.is_empty());
    EnginePackStatus {
        installed: pack.is_some(),
        version,
        path: pack.map(|path| path.to_string_lossy().to_string()),
        expected_version: ENGINE_PACK_VERSION.to_string(),
        download_url: engine_pack_url(),
    }
}

fn start_backend(preferred_port: Option<u16>) -> Result<(Option<Child>, u16), String> {
    let Some(port) = choose_backend_port(preferred_port)? else {
        ACTIVE_API_PORT.store(DEFAULT_API_PORT, Ordering::Relaxed);
        return Ok((None, DEFAULT_API_PORT));
    };
    ACTIVE_API_PORT.store(port, Ordering::Relaxed);
    if port != DEFAULT_API_PORT {
        log_line(&format!("using fallback local API port {port}"));
    }
    let port = port.to_string();
    if let Some(pack) = engine_pack_dir() {
        let python = pack.join("python").join("python.exe");
        let mut command = Command::new(&python);
        command
            .args(["-m", "pdftoall", "serve", "--host", "127.0.0.1", "--port", &port])
            .current_dir(&pack)
            .env("HF_HOME", pack.join("models").join("huggingface"))
            .env("EASYOCR_MODULE_PATH", pack.join("models").join("easyocr"))
            .env("HF_HUB_OFFLINE", "1")
            .env("TRANSFORMERS_OFFLINE", "1")
            .env("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        hide_window(&mut command);
        match command.spawn() {
            Ok(child) => {
                log_line(&format!(
                    "started engine-pack backend pid={} port={} python={}",
                    child.id(),
                    port,
                    python.display()
                ));
                return Ok((Some(child), port.parse().unwrap_or(DEFAULT_API_PORT)));
            }
            Err(err) => {
                log_line(&format!(
                    "failed to start engine-pack python {}: {err}; falling back to sidecar",
                    python.display()
                ));
            }
        }
        // Fall through to the bundled native sidecar if the pack cannot start.
    }
    let path = find_sidecar().ok_or_else(|| {
        let exe = std::env::current_exe()
            .map(|value| value.display().to_string())
            .unwrap_or_else(|_| "?".to_string());
        format!("pdftoall-api.exe not found next to {exe}")
    })?;
    let mut command = Command::new(&path);
    command
        .args(["serve", "--host", "127.0.0.1", "--port", &port])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // Keep sidecar output in a log file so a failed first start can be diagnosed.
    if let Some(dir) = log_root() {
        let _ = fs::create_dir_all(&dir);
        if let Ok(file) = OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(dir.join("api-server.log"))
        {
            if let Ok(stderr) = file.try_clone() {
                command.stdout(Stdio::from(file)).stderr(Stdio::from(stderr));
            }
        }
    }
    if !path.is_file() {
        return Err(format!("sidecar does not exist: {}", path.display()));
    }
    hide_window(&mut command);
    match command.spawn() {
        Ok(child) => {
            log_line(&format!(
                "started native sidecar pid={} port={} path={}",
                child.id(),
                port,
                path.display()
            ));
            Ok((Some(child), port.parse().unwrap_or(DEFAULT_API_PORT)))
        }
        Err(err) => {
            let message = format!("cannot start {}: {err}", path.display());
            log_line(&message);
            Err(message)
        }
    }
}

fn stop_backend(state: &BackendProcess) {
    if let Ok(mut guard) = state.0.lock() {
        if let Some(mut child) = guard.child.take() {
            // PyInstaller --onefile is a bootloader parent + Python child; kill the whole
            // tree on Windows, otherwise the child keeps port 8765 alive after the app exits.
            #[cfg(windows)]
            {
                let pid = child.id().to_string();
                let mut command = Command::new("taskkill");
                command
                    .args(["/PID", &pid, "/T", "/F"])
                    .stdin(Stdio::null())
                    .stdout(Stdio::null())
                    .stderr(Stdio::null());
                hide_window(&mut command);
                let _ = command.status();
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn restart_backend(app: &AppHandle) {
    let state = app.state::<BackendProcess>();
    let preferred = active_api_port();
    stop_backend(&state);
    for _ in 0..30 {
        if !api_reachable(preferred) {
            break;
        }
        thread::sleep(Duration::from_millis(100));
    }
    if api_reachable(preferred) {
        return; // an external API keeps the port; do not touch it
    }
    let (child, error) = match start_backend(Some(preferred)) {
        Ok((child, _port)) => (child, None),
        Err(err) => {
            log_line(&format!("backend restart failed: {err}"));
            (None, Some(err))
        }
    };
    if let Ok(mut guard) = state.0.lock() {
        guard.child = child;
        guard.error = error;
    };
}

fn emit_pack_progress(app: &AppHandle, stage: &str, bytes: Option<u64>) {
    let payload = serde_json::json!({"stage": stage, "bytes": bytes});
    let _ = app.emit("engine-pack-progress", payload);
}

fn install_engine_pack_blocking(app: &AppHandle) -> Result<EnginePackStatus, String> {
    let root = engine_root().ok_or_else(|| "cannot locate app data directory".to_string())?;
    fs::create_dir_all(&root).map_err(|err| format!("cannot create {}: {err}", root.display()))?;
    let zip_part = root.join("pack.zip.part");
    let zip_path = root.join("pack.zip");
    let _ = fs::remove_file(&zip_part);
    let _ = fs::remove_file(&zip_path);
    let url = engine_pack_url();

    emit_pack_progress(app, "download", Some(0));
    let curl = if cfg!(windows) { "curl.exe" } else { "curl" };
    let mut command = Command::new(curl);
    command
        .args(["-L", "--fail", "--retry", "3", "--retry-delay", "2", "--silent", "--show-error", "-o"])
        .arg(&zip_part)
        .arg(&url)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    hide_window(&mut command);
    let mut child = command
        .spawn()
        .map_err(|err| format!("cannot start {curl}: {err}"))?;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                if !status.success() {
                    let _ = fs::remove_file(&zip_part);
                    return Err(format!("engine pack download failed ({status})"));
                }
                break;
            }
            Ok(None) => {
                let bytes = fs::metadata(&zip_part).map(|meta| meta.len()).ok();
                emit_pack_progress(app, "download", bytes);
            }
            Err(err) => return Err(format!("download wait failed: {err}")),
        }
        thread::sleep(Duration::from_millis(500));
    }
    if !zip_part.is_file() || fs::metadata(&zip_part).map(|meta| meta.len()).unwrap_or(0) < 1024 {
        return Err("engine pack download produced no file".to_string());
    }
    fs::rename(&zip_part, &zip_path)
        .map_err(|err| format!("cannot move downloaded pack: {err}"))?;

    emit_pack_progress(app, "extract", None);
    let staging = root.join(".installing");
    if staging.exists() {
        let _ = fs::remove_dir_all(&staging);
    }
    fs::create_dir_all(&staging).map_err(|err| format!("cannot create staging dir: {err}"))?;
    let tar = if cfg!(windows) { "tar.exe" } else { "tar" };
    let mut extract = Command::new(tar);
    extract
        .arg("-xf")
        .arg(&zip_path)
        .arg("-C")
        .arg(&staging)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    hide_window(&mut extract);
    let status = extract
        .status()
        .map_err(|err| format!("cannot start {tar}: {err}"))?;
    if !status.success() {
        let _ = fs::remove_dir_all(&staging);
        let _ = fs::remove_file(&zip_path);
        return Err(format!("engine pack extraction failed ({status})"));
    }
    let valid = staging.join("VERSION").is_file()
        && staging.join("python").join("python.exe").is_file();
    if !valid {
        let _ = fs::remove_dir_all(&staging);
        let _ = fs::remove_file(&zip_path);
        return Err("engine pack archive is missing VERSION or python/python.exe".to_string());
    }

    emit_pack_progress(app, "install", None);
    // Stop a running engine-pack backend before swapping files: Windows locks
    // loaded DLLs/executables inside the old pack directory.
    if engine_pack_dir().is_some() {
        let state = app.state::<BackendProcess>();
        stop_backend(&state);
        let port = active_api_port();
        for _ in 0..30 {
            if !api_reachable(port) {
                break;
            }
            thread::sleep(Duration::from_millis(100));
        }
    }
    let pack = root.join("pack");
    let old = root.join(".old");
    if old.exists() {
        let _ = fs::remove_dir_all(&old);
    }
    if pack.exists() {
        let _ = fs::rename(&pack, &old);
    }
    if let Err(err) = fs::rename(&staging, &pack) {
        if old.exists() {
            let _ = fs::rename(&old, &pack);
        }
        let _ = fs::remove_dir_all(&staging);
        return Err(format!("cannot install engine pack: {err}"));
    }
    let _ = fs::remove_dir_all(&old);
    let _ = fs::remove_file(&zip_path);

    emit_pack_progress(app, "restart", None);
    restart_backend(app);
    emit_pack_progress(app, "done", None);
    Ok(engine_pack_status_inner())
}

#[tauri::command]
fn engine_pack_status() -> EnginePackStatus {
    engine_pack_status_inner()
}

#[tauri::command]
async fn install_engine_pack(app: AppHandle) -> Result<EnginePackStatus, String> {
    match tauri::async_runtime::spawn_blocking(move || install_engine_pack_blocking(&app)).await {
        Ok(result) => result,
        Err(err) => Err(format!("engine pack install task failed: {err}")),
    }
}

fn remove_engine_pack_blocking(app: &AppHandle) -> Result<EnginePackStatus, String> {
    let root = engine_root().ok_or_else(|| "cannot locate app data directory".to_string())?;
    let state = app.state::<BackendProcess>();
    let port = active_api_port();
    stop_backend(&state);
    for _ in 0..30 {
        if !api_reachable(port) {
            break;
        }
        thread::sleep(Duration::from_millis(100));
    }
    if api_reachable(port) {
        return Err(format!(
            "port {port} is still used by an external API; stop it and retry"
        ));
    }
    let pack = root.join("pack");
    if pack.exists() {
        fs::remove_dir_all(&pack).map_err(|err| format!("cannot remove {}: {err}", pack.display()))?;
    }
    for name in ["pack.zip", "pack.zip.part"] {
        let _ = fs::remove_file(root.join(name));
    }
    for name in [".installing", ".old"] {
        let _ = fs::remove_dir_all(root.join(name));
    }
    let (child, error) = match start_backend(Some(port)) {
        Ok((child, _port)) => (child, None),
        Err(err) => {
            log_line(&format!("backend restart after pack removal failed: {err}"));
            (None, Some(err))
        }
    };
    if let Ok(mut guard) = state.0.lock() {
        guard.child = child;
        guard.error = error;
    };
    Ok(engine_pack_status_inner())
}

#[tauri::command]
async fn remove_engine_pack(app: AppHandle) -> Result<EnginePackStatus, String> {
    match tauri::async_runtime::spawn_blocking(move || remove_engine_pack_blocking(&app)).await {
        Ok(result) => result,
        Err(err) => Err(format!("engine pack remove task failed: {err}")),
    }
}

#[tauri::command]
fn backend_status(state: tauri::State<BackendProcess>) -> BackendStatus {
    let mut stored_error = None;
    if let Ok(mut guard) = state.0.lock() {
        if let Some(child) = guard.child.as_mut() {
            if let Ok(Some(status)) = child.try_wait() {
                let message = format!("local API process exited: {status}");
                log_line(&message);
                guard.child = None;
                guard.error = Some(message);
            }
        }
        stored_error = guard.error.clone();
    }
    let port = active_api_port();
    let sidecar = find_sidecar().map(|path| path.to_string_lossy().to_string());
    let log_path = log_root().map(|path| path.join("api.log").to_string_lossy().to_string());
    BackendStatus {
        ok: api_reachable(port),
        port,
        sidecar,
        error: stored_error,
        log_path,
    }
}

#[tauri::command]
fn api_port() -> u16 {
    active_api_port()
}

fn main() {
    log_line("starting PdfToAll desktop shell");
    let app = tauri::Builder::default()
        .setup(|app| {
            let (child, error) = match start_backend(None) {
                Ok((child, _port)) => (child, None),
                Err(err) => {
                    log_line(&format!("initial backend start failed: {err}"));
                    (None, Some(err))
                }
            };
            app.manage(BackendProcess(Mutex::new(BackendInner { child, error })));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            save_file,
            engine_pack_status,
            install_engine_pack,
            remove_engine_pack,
            backend_status,
            api_port
        ])
        .build(tauri::generate_context!())
        .expect("error while building PdfToAll desktop shell");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<BackendProcess>() {
                stop_backend(&state);
            }
        }
    });
}
