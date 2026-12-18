#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use base64::{engine::general_purpose::STANDARD, Engine as _};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;
use tauri::{Manager, RunEvent};

const API_PORT: u16 = 8765;

struct BackendProcess(Mutex<Option<Child>>);

/// Saves a converted file via the native Windows save dialog.
/// The frontend sends base64 because Tauri IPC is JSON; files are local and modest in size.
#[tauri::command]
fn save_file(default_name: String, data_base64: String) -> Result<Option<String>, String> {
    let bytes = STANDARD
        .decode(data_base64.as_bytes())
        .map_err(|err| format!("invalid file payload: {err}"))?;
    let safe_name: String = default_name
        .chars()
        .map(|ch| if matches!(ch, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|') { '_' } else { ch })
        .collect();
    let file_name = if safe_name.trim().is_empty() { "converted".to_string() } else { safe_name };

    let Some(path) = rfd::FileDialog::new().set_file_name(&file_name).save_file() else {
        return Ok(None);
    };
    std::fs::write(&path, bytes).map_err(|err| format!("cannot write {}: {err}", path.display()))?;
    Ok(Some(path.to_string_lossy().to_string()))
}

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
    for entry in std::fs::read_dir(dir).ok()?.flatten() {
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

fn start_backend() -> Option<Child> {
    if api_reachable(API_PORT) {
        return None; // user already runs a local API (e.g. pdftoall serve)
    }
    let path = find_sidecar()?;
    let port = API_PORT.to_string();
    let mut command = Command::new(&path);
    command
        .args(["serve", "--host", "127.0.0.1", "--port", &port])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    command.spawn().ok()
}

fn stop_backend(state: &BackendProcess) {
    if let Ok(mut guard) = state.0.lock() {
        if let Some(mut child) = guard.take() {
            // PyInstaller --onefile is a bootloader parent + Python child; kill the whole
            // tree on Windows, otherwise the child keeps port 8765 alive after the app exits.
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                const CREATE_NO_WINDOW: u32 = 0x0800_0000;
                let pid = child.id().to_string();
                let _ = Command::new("taskkill")
                    .args(["/PID", &pid, "/T", "/F"])
                    .stdin(Stdio::null())
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .creation_flags(CREATE_NO_WINDOW)
                    .status();
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let child = start_backend();
            app.manage(BackendProcess(Mutex::new(child)));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![save_file])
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
