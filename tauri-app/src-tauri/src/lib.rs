use tauri::{Manager, WebviewWindow};

#[tauri::command]
fn probe_link() -> String {
    "请在虚拟机终端运行：ros2 run vision_probe probe_node --ros-args -p seconds:=15.0".to_string()
}

#[tauri::command]
fn app_version() -> String {
    env!("CARGO_PKG_VERSION").to_string()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![probe_link, app_version])
        .setup(|app: &mut tauri::App| {
            // 窗口就绪后可在 Rust 侧做 tray/服务管理；当前 WebSocket 连接全在前端。
            if let Some(_w) = app.get_webview_window("main") {
                let _: &WebviewWindow = _w;
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
