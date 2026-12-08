#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::Mutex;
use tauri::{Manager, State};
use tauri_plugin_shell::process::CommandChild;

struct ApiProcess(Mutex<Option<CommandChild>>);
struct ApiAuthToken(String);

#[tauri::command]
fn api_auth_token(state: State<'_, ApiAuthToken>) -> String {
    state.0.clone()
}

fn generate_api_token() -> Result<String, std::io::Error> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes)
        .map_err(|error| std::io::Error::new(std::io::ErrorKind::Other, error.to_string()))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![api_auth_token])
        .setup(|app| {
            let api_token = generate_api_token()?;
            app.manage(ApiAuthToken(api_token.clone()));

            if !cfg!(debug_assertions) {
                use tauri_plugin_shell::ShellExt;

                let (mut events, child) = app
                    .shell()
                    .sidecar("ai-video-studio-api")?
                    .set_process_group(true)
                    .env("AI_VIDEO_STUDIO_API_TOKEN", api_token)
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
