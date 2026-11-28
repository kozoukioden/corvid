//! CORVID desktop shell.
//!
//! Spawns the Python engine on a free loopback port with a random per-launch
//! token, hands {port, token} to the UI, and kills the engine on exit. The engine
//! also gets our PID and shuts itself down if this process dies without cleanup.
//! Engine resolution order:
//!   1. bundled `engine/corvid-engine(.exe)` or `corvid-engine(.exe)` next to the app executable (release)
//!   2. `CORVID_PYTHON` env var or `python`, running `-m corvid serve` from the repo's `core/` (dev)

use rand::{distributions::Alphanumeric, Rng};
use serde::Serialize;
use std::net::TcpListener;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use tauri::{Manager, RunEvent};

#[cfg(windows)]
use std::os::windows::process::CommandExt;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Serialize)]
struct BackendInfo {
    port: u16,
    token: String,
}

struct Engine {
    info: BackendInfo,
    child: Mutex<Option<Child>>,
}

fn free_port() -> u16 {
    for p in [47821u16, 47822, 47823] {
        if TcpListener::bind(("127.0.0.1", p)).is_ok() {
            return p;
        }
    }
    TcpListener::bind(("127.0.0.1", 0))
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(47829)
}

fn engine_command(port: u16, token: &str) -> Command {
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."));
    let name = if cfg!(windows) { "corvid-engine.exe" } else { "corvid-engine" };
    // installer layout: <install dir>/engine/corvid-engine.exe (PyInstaller one-folder build);
    // portable layout: corvid-engine.exe next to the app executable
    let bundled = exe_dir.join("engine").join(name);
    let sidecar = if bundled.exists() { bundled } else { exe_dir.join(name) };

    let mut cmd = if sidecar.exists() {
        let mut c = Command::new(sidecar);
        c.args(["serve", "--port", &port.to_string()]);
        c
    } else {
        let python = std::env::var("CORVID_PYTHON").unwrap_or_else(|_| "python".into());
        let core_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("..").join("core");
        let mut c = Command::new(python);
        c.args(["-m", "corvid", "serve", "--port", &port.to_string()]);
        c.current_dir(core_dir);
        c
    };
    cmd.env("CORVID_TOKEN", token)
        .env("CORVID_PARENT_PID", std::process::id().to_string())
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::inherit());
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd
}

#[tauri::command]
fn backend_info(state: tauri::State<Engine>) -> BackendInfo {
    state.info.clone()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let port = free_port();
    let token: String = rand::thread_rng().sample_iter(&Alphanumeric).take(40).map(char::from).collect();
    let child = engine_command(port, &token).spawn().ok();

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .manage(Engine { info: BackendInfo { port, token }, child: Mutex::new(child) })
        .invoke_handler(tauri::generate_handler![backend_info])
        .build(tauri::generate_context!())
        .expect("error while building CORVID");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(engine) = handle.try_state::<Engine>() {
                if let Ok(mut guard) = engine.child.lock() {
                    if let Some(mut c) = guard.take() {
                        let _ = c.kill();
                        let _ = c.wait();
                    }
                }
            }
        }
    });
}
