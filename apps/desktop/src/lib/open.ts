// Open a URL in the user's default browser (Tauri) or a new tab (dev browser).
export async function openExternal(url: string) {
  if (!/^https?:\/\//i.test(url)) return;
  if ("__TAURI_INTERNALS__" in window) {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}
