#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::Mutex;
use tauri::Manager;
use tauri_plugin_shell::process::CommandChild;

struct ApiProcess(Mutex<Option<CommandChild>>);

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .setup(|app| {
            if !cfg!(debug_assertions) {
                use tauri_plugin_shell::ShellExt;

                let (mut events, child) = app
                    .shell()
                    .sidecar("binaries/ai-video-studio-api")?
                    .spawn()?;
                app.manage(ApiProcess(Mutex::new(Some(child))));

                tauri::async_runtime::spawn(async move {
                    while let Some(event) = events.recv().await {
                        if matches!(event, tauri_plugin_shell::process::CommandEvent::Terminated(_)) {
                            break;
                        }
                    }
                });
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build AI Video Studio");

    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<ApiProcess>() {
                if let Ok(mut process) = state.0.lock() {
                    if let Some(mut child) = process.take() {
                        let _ = child.kill();
                    }
                }
            }
        }
    });
}
