use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs::File, io::Read, path::PathBuf, process::Command};
use tauri::{AppHandle, Manager};

type Reply = Result<Value, String>;

fn offline_env() -> BTreeMap<&'static str, &'static str> {
    BTreeMap::from([
        ("HF_HUB_OFFLINE", "1"),
        ("TRANSFORMERS_OFFLINE", "1"),
        ("SETEC_LOCAL_FILES_ONLY", "1"),
    ])
}

fn allowed_tool(tool: &str) -> bool {
    matches!(
        tool,
        "punctuation_cadence_audit"
            | "voice_distance"
            | "voice_fingerprint"
            | "surprisal_audit"
            | "lapd_audit"
    )
}

fn tool_device<'a>(tool: &str, requested: Option<&'a str>, apple_silicon: bool) -> Option<&'a str> {
    if tool == "voice_fingerprint" && apple_silicon {
        Some("cpu")
    } else {
        requested
    }
}

fn verify_sha256(mut reader: impl Read, expected: &str) -> Reply {
    if expected.len() != 64 || !expected.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Err("Expected a 64-digit SHA-256 hex digest.".into());
    }
    let mut hash = Sha256::new();
    let mut bytes = 0u64;
    let mut buffer = vec![0; 65536];
    loop {
        let n = reader.read(&mut buffer).map_err(|err| err.to_string())?;
        if n == 0 {
            break;
        }
        hash.update(&buffer[..n]);
        bytes += n as u64;
    }
    let actual = hex::encode(hash.finalize());
    Ok(json!({
        "ok": actual.eq_ignore_ascii_case(expected), "bytes": bytes,
        "expected_sha256": expected.to_ascii_lowercase(), "actual_sha256": actual
    }))
}

#[tauri::command]
async fn verify_model_pack_sha256(file: PathBuf, expected_sha256: String) -> Reply {
    tauri::async_runtime::spawn_blocking(move || {
        if !file.is_file() {
            return Err("Choose a regular file.".into());
        }
        verify_sha256(
            File::open(file).map_err(|e| e.to_string())?,
            &expected_sha256,
        )
    })
    .await
    .map_err(|e| e.to_string())?
}

// Only Rust selects the interpreter, scripts and flags. No command line from the WebView.
async fn sidecar(app: AppHandle, args: Vec<String>) -> Reply {
    let resources = app.path().resource_dir().map_err(|e| e.to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let root = dunce::simplified(&resources);
        let python = std::env::var_os("SETEC_PYTHON")
            .unwrap_or_else(|| if cfg!(windows) { "python" } else { "python3" }.into());
        let output = Command::new(python)
            .arg("-I")
            .arg(root.join("sidecar/vp_sidecar.py"))
            .arg("--plugin-root")
            .arg(root.join("plugins/setec-voiceprint"))
            .args(args)
            .envs(offline_env())
            .output()
            .map_err(|e| format!("Cannot start the Python sidecar. Check SETEC_PYTHON. {e}"))?;
        let reply: Value = serde_json::from_slice(&output.stdout).map_err(|_| {
            format!(
                "Invalid sidecar response ({}). Check Python and app resources.",
                output.status
            )
        })?;
        if !output.status.success() {
            return Err(reply["error"]
                .as_str()
                .unwrap_or("Sidecar failed.")
                .to_owned());
        }
        Ok(reply)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_app_health(app: AppHandle) -> Reply {
    sidecar(app, vec!["health".into()]).await
}

#[tauri::command]
async fn get_model_pack_status(app: AppHandle, pack_dir: Option<String>) -> Reply {
    let mut args = vec!["model-packs".into()];
    if let Some(dir) = pack_dir {
        args.push(format!("--pack-dir={dir}"));
    }
    sidecar(app, args).await
}

#[tauri::command]
async fn recommend_tools(app: AppHandle, situation: String) -> Reply {
    sidecar(
        app,
        vec!["recommend".into(), format!("--situation={situation}")],
    )
    .await
}

#[tauri::command]
async fn run_first_workflow(
    app: AppHandle,
    draft: String,
    baseline_dir: String,
    include_luar: bool,
    no_spacy: bool,
) -> Reply {
    let mut args = vec![
        "run-first-workflow".into(),
        format!("--draft={draft}"),
        format!("--baseline-dir={baseline_dir}"),
    ];
    if include_luar {
        args.push("--include-luar".into());
    }
    if no_spacy {
        args.push("--no-spacy".into());
    }
    sidecar(app, args).await
}

#[tauri::command]
async fn run_alpha_tool(
    app: AppHandle,
    tool: String,
    draft: String,
    baseline_dir: Option<String>,
    pair: Option<String>,
    max_tokens: Option<u32>,
    device: Option<String>,
    no_spacy: Option<bool>,
) -> Reply {
    if !allowed_tool(&tool) {
        return Err("Unsupported desktop tool.".into());
    }
    let mut args = vec![
        "run-tool".into(),
        format!("--tool={tool}"),
        format!("--draft={draft}"),
    ];
    if let Some(dir) = baseline_dir {
        args.push(format!("--baseline-dir={dir}"));
    }
    if let Some(alias) = pair {
        args.push(format!("--pair={alias}"));
    }
    if let Some(n) = max_tokens {
        args.push(format!("--max-tokens={n}"));
    }
    if let Some(dev) = tool_device(
        &tool,
        device.as_deref(),
        cfg!(all(target_os = "macos", target_arch = "aarch64")),
    ) {
        args.push(format!("--device={dev}"));
    }
    if no_spacy.unwrap_or(false) {
        args.push("--no-spacy".into());
    }
    sidecar(app, args).await
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            get_app_health,
            get_model_pack_status,
            verify_model_pack_sha256,
            recommend_tools,
            run_first_workflow,
            run_alpha_tool
        ])
        .run(tauri::generate_context!())
        .expect("Could not start SETEC Voiceprint");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn offline_flags_override_inherited_values() {
        for key in [
            "HF_HUB_OFFLINE",
            "TRANSFORMERS_OFFLINE",
            "SETEC_LOCAL_FILES_ONLY",
        ] {
            assert_eq!(offline_env()[key], "1");
        }
    }

    #[test]
    fn only_alpha_tools_are_accepted() {
        for id in [
            "voice_distance",
            "voice_fingerprint",
            "punctuation_cadence_audit",
            "lapd_audit",
            "surprisal_audit",
        ] {
            assert!(allowed_tool(id));
        }
        for id in [
            "--list",
            "voice_distance --out",
            "../voice_distance",
            "gmail_author_pipeline",
        ] {
            assert!(!allowed_tool(id));
        }
    }

    #[test]
    fn cpu_override_is_specific_to_apple_luar() {
        for device in [None, Some("mps"), Some("mps:0")] {
            assert_eq!(tool_device("voice_fingerprint", device, true), Some("cpu"));
            assert_eq!(tool_device("voice_fingerprint", device, false), device);
            assert_eq!(tool_device("lapd_audit", device, true), device);
        }
    }

    #[test]
    fn verifies_stream_and_rejects_bad_hashes() {
        let digest = "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0";
        let result = verify_sha256(
            std::io::repeat(b'a').take(1_000_000),
            &digest.to_uppercase(),
        )
        .unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(result["actual_sha256"], digest);
        assert_eq!(result["bytes"], 1_000_000);
        assert_eq!(verify_sha256(&b"x"[..], digest).unwrap()["ok"], false);
        assert!(verify_sha256(&b""[..], "bad").is_err());
    }
}
