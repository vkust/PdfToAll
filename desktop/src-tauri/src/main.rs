#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use base64::{engine::general_purpose::STANDARD, Engine as _};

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

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![save_file])
        .run(tauri::generate_context!())
        .expect("error while running PdfToAll desktop shell");
}
