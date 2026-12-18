#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use base64::{engine::general_purpose::STANDARD, Engine as _};
use serde::Serialize;
use std::fs;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, RunEvent};

const API_PORT: u16 = 8765;
const ENGINE_PACK_VERSION: &str = "1.0.1";
const ENGINE_PACK_URL: &str =
    "https://github.com/vkust/PdfToAll/releases/download/v0.1.21/pdftoall-engines-1.0.1-windows-x64.zip";

struct BackendProcess(Mutex<Option<Child>>);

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

fn start_backend() -> Option<Child> {
    if api_reachable(API_PORT) {
        return None; // user already runs a local API (e.g. pdftoall serve)
    }
    let port = API_PORT.to_string();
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
        if let Ok(child) = command.spawn() {
            return Some(child);
        }
        // Fall through to the bundled native sidecar if the pack cannot start.
    }
    let path = find_sidecar()?;
    let mut command = Command::new(&path);
    command
        .args(["serve", "--host", "127.0.0.1", "--port", &port])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    hide_window(&mut command);
    command.spawn().ok()
}

fn stop_backend(state: &BackendProcess) {
    if let Ok(mut guard) = state.0.lock() {
        if let Some(mut child) = guard.take() {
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
    stop_backend(&state);
    for _ in 0..30 {
        if !api_reachable(API_PORT) {
            break;
        }
        thread::sleep(Duration::from_millis(100));
    }
    if api_reachable(API_PORT) {
        return; // an external API keeps the port; do not touch it
    }
    let child = start_backend();
    if let Ok(mut guard) = state.0.lock() {
        *guard = child;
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
        for _ in 0..30 {
            if !api_reachable(API_PORT) {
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
    stop_backend(&state);
    for _ in 0..30 {
        if !api_reachable(API_PORT) {
            break;
        }
        thread::sleep(Duration::from_millis(100));
    }
    if api_reachable(API_PORT) {
        return Err("port 8765 is used by an external API; stop it and retry".to_string());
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
    let child = start_backend();
    if let Ok(mut guard) = state.0.lock() {
        *guard = child;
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

fn main() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let child = start_backend();
            app.manage(BackendProcess(Mutex::new(child)));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            save_file,
            engine_pack_status,
            install_engine_pack,
            remove_engine_pack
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
