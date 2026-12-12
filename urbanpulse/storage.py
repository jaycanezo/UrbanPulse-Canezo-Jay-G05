import logging
import mimetypes
import posixpath
import re
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible

logger = logging.getLogger(__name__)
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")


@deconstructible
class SupabaseStorage(Storage):
    """Django Storage backend persisting uploaded media files in a Supabase Storage bucket."""

    def __init__(
        self,
        supabase_url: str | None = None,
        supabase_key: str | None = None,
        bucket_name: str | None = None,
        timeout: int = 30,
    ):
        self.supabase_url = (
            (supabase_url or getattr(settings, "SUPABASE_URL", ""))
            .strip()
            .strip("\"'")
            .rstrip("/")
        )
        self.supabase_key = (
            (supabase_key or getattr(settings, "SUPABASE_KEY", ""))
            .strip()
            .strip("\"'")
        )
        self.bucket_name = (
            (bucket_name or getattr(settings, "SUPABASE_STORAGE_BUCKET", "urbanpulse-media"))
            .strip()
            .strip("\"'")
        )
        self.timeout = timeout

    def _require_config(self) -> None:
        if not self.supabase_url or not self.supabase_key or not self.bucket_name:
            raise ImproperlyConfigured(
                "SupabaseStorage requires SUPABASE_URL, SUPABASE_KEY, and SUPABASE_STORAGE_BUCKET "
                "to be configured in environment variables."
            )

    def _normalize_name(self, name: str) -> str:
        raw = (name or "").replace("\\", "/").strip()
        if not raw:
            raise SuspiciousFileOperation("Storage object name cannot be empty.")
        parts = [segment for segment in raw.split("/") if segment and segment != "."]
        if not parts or any(segment == ".." for segment in parts):
            raise SuspiciousFileOperation(f"Invalid storage path: {name!r}")
        return "/".join(parts)

    def _encode_key(self, normalized_name: str) -> str:
        return urllib.parse.quote(normalized_name, safe="/")

    def _object_endpoint(self, normalized_name: str) -> str:
        bucket = urllib.parse.quote(self.bucket_name, safe="")
        encoded_key = self._encode_key(normalized_name)
        return f"{self.supabase_url}/storage/v1/object/{bucket}/{encoded_key}"

    def _auth_headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"apikey": self.supabase_key}
        if not self.supabase_key.startswith(("sb_secret_", "sb_publishable_")):
            headers["Authorization"] = f"Bearer {self.supabase_key}"
        if extra:
            headers.update(extra)
        return headers

    def get_available_name(self, name: str, max_length: int | None = None) -> str:
        normalized = self._normalize_name(name)
        directory, filename = posixpath.split(normalized)
        stem, ext = posixpath.splitext(filename)
        safe_stem = _SAFE_STEM_RE.sub("_", stem).strip("._") or "file"
        safe_ext = ext.lower()
        suffix = f"_{uuid4().hex[:10]}"

        prefix = f"{directory}/" if directory else ""
        if max_length is not None:
            available_stem_len = max_length - len(prefix) - len(suffix) - len(safe_ext)
            if available_stem_len < 1:
                raise SuspiciousFileOperation(
                    f"Storage path exceeds max_length={max_length}: {normalized!r}"
                )
            safe_stem = safe_stem[:available_stem_len]

        return f"{prefix}{safe_stem}{suffix}{safe_ext}"

    @staticmethod
    def _key_kind(key: str) -> str:
        if key.startswith("sb_secret_"):
            return "sb_secret"
        if key.startswith("sb_publishable_"):
            return "sb_publishable"
        if key.startswith("eyJ"):
            return "jwt"
        return "other"

    def upload_bytes(self, name: str, payload: bytes, content_type: str | None = None) -> str:
        """Upload raw bytes directly to a normalized key in Supabase Storage (upsert enabled)."""
        self._require_config()
        normalized = self._normalize_name(name)
        guessed_type, _ = mimetypes.guess_type(normalized)
        mime_type = (content_type or guessed_type or "application/octet-stream").strip().lower()
        if mime_type == "image/jpg":
            mime_type = "image/jpeg"

        req = urllib.request.Request(
            url=self._object_endpoint(normalized),
            data=payload,
            method="POST",
            headers=self._auth_headers(
                {
                    "Content-Type": mime_type,
                    "x-upsert": "true",
                    "Cache-Control": "max-age=3600",
                    "User-Agent": "UrbanPulse-Server/1.0",
                }
            ),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                if resp.status >= 400:
                    logger.error(
                        "Supabase Storage upload returned HTTP %s (url=%s, bucket=%s, key_kind=%s)",
                        resp.status,
                        self.supabase_url,
                        self.bucket_name,
                        self._key_kind(self.supabase_key),
                    )
                    raise RuntimeError(f"Supabase Storage upload failed with HTTP {resp.status}.")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            logger.error(
                "Supabase Storage upload HTTPError %s (url=%s, bucket=%s, key_kind=%s, mime=%s): %s",
                exc.code,
                self.supabase_url,
                self.bucket_name,
                self._key_kind(self.supabase_key),
                mime_type,
                detail,
            )
            raise RuntimeError(
                f"Supabase Storage upload failed (HTTP {exc.code}): {detail}"
            ) from exc
        except urllib.error.URLError as exc:
            logger.error(
                "Supabase Storage upload URLError (url=%s, bucket=%s, key_kind=%s): %s",
                self.supabase_url,
                self.bucket_name,
                self._key_kind(self.supabase_key),
                exc.reason,
            )
            raise RuntimeError(f"Could not reach Supabase Storage: {exc.reason}") from exc

        return normalized

    def _save(self, name: str, content) -> str:
        if hasattr(content, "seek"):
            content.seek(0)
        payload = content.read()
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        content_type = getattr(content, "content_type", None)
        return self.upload_bytes(name, payload, content_type=content_type)

    def _open(self, name: str, mode: str = "rb"):
        self._require_config()
        normalized = self._normalize_name(name)
        req = urllib.request.Request(
            url=self._object_endpoint(normalized),
            method="GET",
            headers=self._auth_headers(),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise FileNotFoundError(f"Object not found in Supabase Storage: {normalized}") from exc
            raise RuntimeError(f"Supabase Storage download failed (HTTP {exc.code}).") from exc
        return ContentFile(data, name=normalized)

    def delete(self, name: str) -> None:
        if not name:
            return
        self._require_config()
        normalized = self._normalize_name(name)
        req = urllib.request.Request(
            url=self._object_endpoint(normalized),
            method="DELETE",
            headers=self._auth_headers(),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                return
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Supabase Storage delete failed (HTTP {exc.code}): {detail}"
            ) from exc

    def exists(self, name: str) -> bool:
        if not name:
            return False
        self._require_config()
        normalized = self._normalize_name(name)
        req = urllib.request.Request(
            url=self._object_endpoint(normalized),
            method="HEAD",
            headers=self._auth_headers(),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return 200 <= resp.status < 300
        except urllib.error.HTTPError as exc:
            if exc.code in {400, 404}:
                return False
            raise

    def size(self, name: str) -> int:
        self._require_config()
        normalized = self._normalize_name(name)
        req = urllib.request.Request(
            url=self._object_endpoint(normalized),
            method="HEAD",
            headers=self._auth_headers(),
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return int(resp.headers.get("Content-Length", "0"))

    def url(self, name: str) -> str:
        if not name:
            return ""
        if name.startswith(("http://", "https://")):
            return name
        self._require_config()
        normalized = self._normalize_name(name)
        bucket = urllib.parse.quote(self.bucket_name, safe="")
        encoded_key = self._encode_key(normalized)
        return f"{self.supabase_url}/storage/v1/object/public/{bucket}/{encoded_key}"
