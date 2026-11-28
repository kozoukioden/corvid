import { useCallback, useEffect, useState } from "react";
import { upload } from "./task";

export type ImageSource = { file_id?: string; url?: string; name?: string };

/** Image picked by drop / paste / file / URL → uploaded to the engine's local store. */
export function useImageSource() {
  const [src, setSrc] = useState<ImageSource | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  useEffect(() => () => {
    if (preview?.startsWith("blob:")) URL.revokeObjectURL(preview);
  }, [preview]);

  const setFile = useCallback(async (f: File) => {
    setErr(null);
    if (f.size > 60 * 1024 * 1024) {
      setErr("file too large (60 MB max)");
      return null;
    }
    setPreview(URL.createObjectURL(f));
    setUploading(true);
    try {
      const r = await upload(f);
      const s = { file_id: r.id, name: f.name };
      setSrc(s);
      return s;
    } catch (e: any) {
      setErr(String(e?.message || e));
      return null;
    } finally {
      setUploading(false);
    }
  }, []);

  const setUrl = useCallback((u: string) => {
    setErr(null);
    setPreview(u);
    const s = { url: u, name: u };
    setSrc(s);
    return s;
  }, []);

  const reset = () => {
    setSrc(null);
    setPreview(null);
  };

  return { src, preview, setFile, setUrl, reset, err, uploading };
}
