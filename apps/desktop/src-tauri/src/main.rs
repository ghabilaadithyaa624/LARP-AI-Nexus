#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::sync::Mutex;
use tauri::{Manager, RunEvent, State, WebviewWindow};
use tauri_plugin_shell::{
    process::{CommandChild, CommandEvent},
    ShellExt,
};
use tokio::{
    sync::watch,
    time::{timeout, Duration},
};

#[derive(Clone, Serialize)]
struct Connection {
    base_url: String,
    token: String,
}

#[derive(Deserialize)]
struct Ready {
    port: u16,
}

#[derive(Clone)]
enum BackendStatus {
    Starting,
    Ready(Connection),
    Failed,
}

struct Backend {
    status: watch::Receiver<BackendStatus>,
    child: Mutex<Option<CommandChild>>,
}

#[tauri::command]
async fn backend_connection(
    window: WebviewWindow,
    backend: State<'_, Backend>,
) -> Result<Connection, String> {
    if window.label() != "main" {
        return Err("The local Nexus session is only available in the main window.".into());
    }
    let mut status = backend.status.clone();
    timeout(Duration::from_secs(45), async move {
        loop {
            let current = status.borrow_and_update().clone();
            match current {
                BackendStatus::Ready(connection) => return Ok(connection),
                BackendStatus::Failed => {
                    return Err(
                        "The local Nexus backend exited. Check the Nexus data folder and relaunch LARP AI Nexus."
                            .into(),
                    )
                }
                BackendStatus::Starting => {}
            }
            status
                .changed()
                .await
                .map_err(|_| "The local Nexus backend is unavailable.".to_string())?;
        }
    })
    .await
    .map_err(|_| "The local Nexus backend timed out. Relaunch LARP AI Nexus.".to_string())?
}

mod process_guard;

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![backend_connection])
        .setup(|app| {
            let allow_multi = std::env::var("NEXUS_ALLOW_MULTI_INSTANCE").as_deref() == Ok("1");
            let instance_lock = if allow_multi {
                None
            } else {
                Some(
                    process_guard::InstanceLock::acquire("Local\\LarpAiNexusDesktopInstance")
                        .map_err(|err| format!("Single-instance startup lock failed: {err}"))?,
                )
            };
            let sidecar_job = process_guard::SidecarJob::create().ok();
            let (sender, status) = watch::channel(BackendStatus::Starting);
            let mut random = [0_u8; 32];
            getrandom::fill(&mut random)
                .map_err(|_| "Could not create the local Nexus session token")?;
            let token: String = random.iter().map(|byte| format!("{byte:02x}")).collect();
            let development_origin = if cfg!(debug_assertions) {
                "http://127.0.0.1:1421"
            } else {
                ""
            };
            let command = app
                .shell()
                .sidecar("larp-nexus-backend")?
                .env("NEXUS_PORT", "0")
                .env("NEXUS_DEV_ORIGIN", development_origin)
                .env("NEXUS_SHUTDOWN_ON_EOF", "1")
                .env("NEXUS_PARENT_PID", std::process::id().to_string())
                .env("NEXUS_API_TOKEN", &token);
            let child = match command.spawn() {
                Ok((mut events, child)) => {
                    tauri::async_runtime::spawn(async move {
                        while let Some(event) = events.recv().await {
                            match event {
                                CommandEvent::Stdout(line) => {
                                    if let Some(payload) = String::from_utf8_lossy(&line)
                                        .trim()
                                        .strip_prefix("NEXUS_READY ")
                                    {
                                        if let Ok(ready) = serde_json::from_str::<Ready>(payload) {
                                            let _ = sender.send(BackendStatus::Ready(Connection {
                                                base_url: format!(
                                                    "http://127.0.0.1:{}",
                                                    ready.port
                                                ),
                                                token: token.clone(),
                                            }));
                                        }
                                    }
                                }
                                CommandEvent::Terminated(_) => break,
                                _ => {}
                            }
                        }
                        let _ = sender.send(BackendStatus::Failed);
                    });
                    Some(child)
                }
                Err(_) => {
                    let _ = sender.send(BackendStatus::Failed);
                    None
                }
            };
            if let (Some(ref job), Some(ref sidecar_child)) = (&sidecar_job, &child) {
                let _ = job.assign_pid(sidecar_child.pid());
            }
            app.manage(instance_lock);
            app.manage(sidecar_job);
            app.manage(Backend {
                status,
                child: Mutex::new(child),
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { .. } = event {
                window.app_handle().exit(0);
            }
        })
        .build(tauri::generate_context!())
        .expect("Could not initialize LARP AI Nexus")
        .run(|app, event| {
            if matches!(event, RunEvent::Exit) {
                if let Some(backend) = app.try_state::<Backend>() {
                    if let Ok(mut child) = backend.child.lock() {
                        // Dropping the child closes stdin so NEXUS_SHUTDOWN_ON_EOF=1 triggers clean exit.
                        drop(child.take());
                    }
                }
            }
        });
}
