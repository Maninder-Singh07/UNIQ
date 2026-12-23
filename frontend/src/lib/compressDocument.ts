/**
 * Client-side document preparation for verification uploads.
 *
 * Why: the frontend host (Vercel) rejects request bodies over ~4.5 MB
 * before they ever reach the backend (live-proven 23 Dec 2026: a 4.9 MB
 * phone photo got FUNCTION_PAYLOAD_TOO_LARGE), and a normal phone photo
 * is 3-8 MB. VerifyFlow also sends every document in ONE request, so the
 * total must stay under that ceiling. Images are therefore downscaled to
 * the backend's OCR sweet spot (2200px long side) and re-encoded as JPEG
 * only when they are actually large; small files pass through untouched
 * (preserving EXIF the forensics stage reads). PDFs cannot be shrunk
 * here — callers size-check them and tell the student plainly.
 */

/** Safe total for one verify request (host ceiling is ~4.5 MB). */
export const MAX_VERIFY_REQUEST_BYTES = 4.2 * 1024 * 1024;

const MAX_IMAGE_DIMENSION = 2200;
const COMPRESS_ABOVE_BYTES = 1024 * 1024;
const TARGET_IMAGE_BYTES = 1024 * 1024;

const COMPRESSIBLE = /^image\/(jpeg|png|webp)$/;

export async function prepareDocumentFile(file: File): Promise<File> {
  if (!COMPRESSIBLE.test(file.type) || file.size <= COMPRESS_ABOVE_BYTES) {
    return file;
  }
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(
      1,
      MAX_IMAGE_DIMENSION / Math.max(bitmap.width, bitmap.height)
    );
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) return file;
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();

    for (const quality of [0.85, 0.75, 0.65, 0.55]) {
      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, "image/jpeg", quality)
      );
      if (!blob) return file;
      if (blob.size <= TARGET_IMAGE_BYTES || quality === 0.55) {
        const name = file.name.replace(/\.[^.]+$/, "") + ".jpg";
        return new File([blob], name, { type: "image/jpeg" });
      }
    }
    return file;
  } catch {
    // Undecodable in this browser — send as-is; the size guard in the
    // caller still protects the request ceiling.
    return file;
  }
}

export function formatMb(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
