"""Attachments — images and documents the user uploads with a query.

Two attachment kinds:
  - "image"    — base64 + mime; sent only to vision-capable brains.
  - "document" — already-extracted text + filename; sent to all brains as
                 part of the user message ("## Attached document: …").

We do extraction server-side rather than trusting the client so that:
  (a) PDFs work even if the user's browser can't read them
  (b) the size/format checks live in one place

Hard limits:
  MAX_IMAGE_BYTES  = 8 MB per image
  MAX_DOC_BYTES    = 4 MB per document file
  MAX_TEXT_CHARS   = 200 000 chars of extracted text per document
  MAX_ATTACHMENTS  = 8 per query
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_DOC_BYTES = 4 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_ATTACHMENTS = 8

IMAGE_MIMES = {
    "image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif",
}

# File extensions we treat as plain-text documents (read as utf-8 with
# fallback). PDFs handled separately via pypdf.
TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst",
    ".json", ".jsonl", ".yaml", ".yml", ".toml",
    ".csv", ".tsv",
    ".py", ".js", ".jsx", ".ts", ".tsx", ".rb", ".go", ".rs", ".java",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".swift", ".kt", ".scala",
    ".php", ".sh", ".bash", ".zsh", ".fish",
    ".html", ".css", ".scss", ".sql", ".xml", ".dockerfile",
    ".log", ".env", ".ini", ".conf",
}


@dataclass
class Attachment:
    """Normalized representation passed through to the brain dispatcher.

    `kind`     = "image" | "document"
    `mime`     = MIME type (for images)
    `name`     = original filename
    `data_b64` = base64-encoded raw bytes (for images)
    `text`     = extracted text (for documents)
    `bytes_size` = original file size (for sanity)
    """
    kind: str
    name: str
    mime: str = ""
    data_b64: str = ""
    text: str = ""
    bytes_size: int = 0


def _ext(name: str) -> str:
    n = name.lower()
    i = n.rfind(".")
    return n[i:] if i >= 0 else ""


def _decode_b64(data_b64: str) -> bytes:
    if data_b64.startswith("data:"):
        # data:image/png;base64,xxxx
        comma = data_b64.find(",")
        if comma < 0:
            raise ValueError("malformed data URL")
        data_b64 = data_b64[comma + 1:]
    return base64.b64decode(data_b64)


def _extract_pdf_text(raw: bytes) -> str:
    try:
        import pypdf
    except ImportError:
        raise ValueError(
            "PDF support requires `pypdf` — install with: "
            "pip install pypdf"
        )
    reader = pypdf.PdfReader(io.BytesIO(raw))
    parts = []
    for i, page in enumerate(reader.pages):
        try:
            t = page.extract_text() or ""
        except Exception:
            t = ""
        if t.strip():
            parts.append(f"[page {i+1}]\n{t}")
    return "\n\n".join(parts)


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_attachment(payload: dict) -> Attachment:
    """Accepts {kind, name, mime?, data_b64} and returns a parsed Attachment.

    For documents: decodes raw bytes, runs the right extractor, stores the
    extracted TEXT (drops raw bytes — we only need text for the LLM).
    For images: keeps the base64 data, validates size + mime.
    """
    name = (payload.get("name") or "untitled").strip() or "untitled"
    kind = (payload.get("kind") or "").strip()
    mime = (payload.get("mime") or "").lower()
    data_b64 = payload.get("data_b64") or ""

    if not data_b64:
        raise ValueError(f"{name}: empty data")

    raw = _decode_b64(data_b64)
    bytes_size = len(raw)

    # Auto-detect kind if not provided
    if not kind:
        if mime in IMAGE_MIMES or mime.startswith("image/"):
            kind = "image"
        else:
            kind = "document"

    if kind == "image":
        if mime not in IMAGE_MIMES and not mime.startswith("image/"):
            raise ValueError(f"{name}: unsupported image mime '{mime}'")
        if bytes_size > MAX_IMAGE_BYTES:
            raise ValueError(
                f"{name}: image too large ({bytes_size//1024} KB, "
                f"max {MAX_IMAGE_BYTES//1024} KB)"
            )
        return Attachment(kind="image", name=name, mime=mime,
                           data_b64=base64.b64encode(raw).decode("ascii"),
                           bytes_size=bytes_size)

    # Document
    if bytes_size > MAX_DOC_BYTES:
        raise ValueError(
            f"{name}: document too large ({bytes_size//1024} KB, "
            f"max {MAX_DOC_BYTES//1024} KB)"
        )
    ext = _ext(name)
    if ext == ".pdf" or mime == "application/pdf":
        text = _extract_pdf_text(raw)
    elif ext in TEXT_EXTENSIONS or mime.startswith("text/"):
        text = _decode_text(raw)
    else:
        # Best-effort: try as text
        text = _decode_text(raw)
        if not text or sum(1 for c in text[:1000] if not c.isprintable() and c not in "\n\r\t") > 100:
            raise ValueError(
                f"{name}: unsupported document type. "
                f"Supported: PDF, text files, code, markdown, JSON, CSV."
            )
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + (
            f"\n\n[…truncated to {MAX_TEXT_CHARS} chars; "
            f"original was {len(text)}]"
        )
    return Attachment(kind="document", name=name, text=text,
                       bytes_size=bytes_size)


def parse_all(payloads: list[dict]) -> list[Attachment]:
    if len(payloads) > MAX_ATTACHMENTS:
        raise ValueError(
            f"too many attachments ({len(payloads)}; max {MAX_ATTACHMENTS})"
        )
    return [parse_attachment(p) for p in payloads]


# ---------------------------------------------------------------------------
# Per-provider message formatting
# ---------------------------------------------------------------------------
def docs_text_block(attachments: list[Attachment]) -> str:
    """Combined plain-text block for documents — same for every provider."""
    docs = [a for a in attachments if a.kind == "document"]
    if not docs:
        return ""
    parts = []
    for d in docs:
        parts.append(f"## Attached document: {d.name}\n{d.text}")
    return "\n\n---\n\n".join(parts)


def openai_user_content(text: str, attachments: list[Attachment],
                        vision: bool) -> list | str:
    """OpenAI / DeepSeek / Kimi / Qwen / Perplexity (OpenAI-compatible).

    Returns plain string when no images or brain doesn't support vision.
    Returns content array with image_url parts otherwise.
    """
    images = [a for a in attachments if a.kind == "image"] if vision else []
    if not images:
        return text
    parts: list = [{"type": "text", "text": text}]
    for img in images:
        url = f"data:{img.mime};base64,{img.data_b64}"
        parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts


def anthropic_user_content(text: str, attachments: list[Attachment],
                           vision: bool) -> list | str:
    images = [a for a in attachments if a.kind == "image"] if vision else []
    if not images:
        return text
    parts: list = [{"type": "text", "text": text}]
    for img in images:
        parts.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": img.mime,
                "data": img.data_b64,
            },
        })
    return parts


def gemini_user_parts(text: str, attachments: list[Attachment],
                      vision: bool) -> list[dict]:
    parts: list[dict] = [{"text": text}]
    images = [a for a in attachments if a.kind == "image"] if vision else []
    for img in images:
        parts.append({
            "inline_data": {"mime_type": img.mime, "data": img.data_b64}
        })
    return parts
