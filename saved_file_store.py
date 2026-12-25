import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx


SUPPORTED_EXTENSIONS = {".pdf", ".pptx", ".docx"}
REQUEST_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class SavedFile:
    path: str
    name: str
    size: int | None
    updated_at: str | None


def _owner_prefix(owner_id: str) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("A signed-in account is required to access saved files.")
    if "/" in owner_id or "\\" in owner_id or owner_id in {".", ".."}:
        raise ValueError("Invalid account identifier for saved files.")
    return owner_id


def _storage_url(project_url: str, bucket: str, object_path: str | None = None) -> str:
    base_url = project_url.rstrip("/")
    bucket_path = quote(bucket, safe="")
    url = f"{base_url}/storage/v1/object/{bucket_path}"
    if object_path is not None:
        url += f"/{quote(object_path, safe='/')}"
    return url


def _headers(service_key: str) -> dict[str, str]:
    if not isinstance(service_key, str) or not service_key.strip():
        raise ValueError("Supabase Storage is not configured.")
    return {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Authorization": f"Bearer {service_key}",
    }


def _safe_filename(filename: str) -> str:
    clean_name = Path(filename.replace("\\", "/")).name
    extension = Path(clean_name).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError("Only PDF, PowerPoint, and Word files can be saved.")
    stem = Path(clean_name).stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return f"{safe_stem or 'course_file'}{extension}"


def list_saved_files(
    project_url: str,
    service_key: str,
    bucket: str,
    owner_id: str,
) -> list[SavedFile]:
    owner = _owner_prefix(owner_id)
    saved_files = []
    offset = 0
    page_size = 100
    while True:
        response = httpx.post(
            f"{project_url.rstrip('/')}/storage/v1/object/list/{quote(bucket, safe='')}",
            headers={**_headers(service_key), "Content-Type": "application/json"},
            json={
                "prefix": f"{owner}/",
                "limit": page_size,
                "offset": offset,
                "sortBy": {"column": "name", "order": "asc"},
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        items = response.json()
        if not isinstance(items, list):
            raise ValueError("Supabase returned an invalid saved-file listing.")

        for item in items:
            if not isinstance(item, dict):
                continue
            object_name = item.get("name")
            metadata = item.get("metadata")
            if not isinstance(object_name, str) or not isinstance(metadata, dict):
                continue
            if Path(object_name).suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            saved_path = f"{owner}/{object_name}"
            saved_files.append(
                SavedFile(
                    path=saved_path,
                    name=_display_name(object_name),
                    size=metadata.get("size")
                    if isinstance(metadata.get("size"), int)
                    else None,
                    updated_at=item.get("updated_at")
                    if isinstance(item.get("updated_at"), str)
                    else None,
                )
            )
        if len(items) < page_size:
            break
        offset += page_size
    return saved_files


def upload_saved_file(
    project_url: str,
    service_key: str,
    bucket: str,
    owner_id: str,
    filename: str,
    content: bytes,
) -> SavedFile:
    owner = _owner_prefix(owner_id)
    safe_name = _safe_filename(filename)
    object_name = f"{uuid4().hex}_{safe_name}"
    object_path = f"{owner}/{object_name}"
    response = httpx.post(
        _storage_url(project_url, bucket, object_path),
        headers={
            **_headers(service_key),
            "Content-Type": _content_type(safe_name),
            "x-upsert": "false",
        },
        content=content,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return SavedFile(
        path=object_path,
        name=Path(filename.replace("\\", "/")).name,
        size=len(content),
        updated_at=None,
    )


def download_saved_file(
    project_url: str,
    service_key: str,
    bucket: str,
    owner_id: str,
    object_path: str,
) -> bytes:
    owned_path = _require_owned_path(owner_id, object_path)
    response = httpx.get(
        _storage_url(project_url, bucket, owned_path),
        headers=_headers(service_key),
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.content


def delete_saved_files(
    project_url: str,
    service_key: str,
    bucket: str,
    owner_id: str,
    object_paths: list[str],
) -> None:
    owned_paths = [
        _require_owned_path(owner_id, path)
        for path in object_paths
    ]
    if not owned_paths:
        return
    response = httpx.delete(
        _storage_url(project_url, bucket),
        headers={**_headers(service_key), "Content-Type": "application/json"},
        json={"prefixes": owned_paths},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()


def _require_owned_path(owner_id: str, object_path: str) -> str:
    owner = _owner_prefix(owner_id)
    if (
        not isinstance(object_path, str)
        or not object_path.startswith(f"{owner}/")
        or any(part in {"", ".", ".."} for part in object_path.split("/"))
    ):
        raise ValueError("The selected saved file does not belong to this account.")
    if Path(object_path).suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError("The selected saved file has an unsupported file type.")
    return object_path


def _display_name(object_name: str) -> str:
    return re.sub(r"^[0-9a-f]{32}_", "", object_name, count=1)


def _content_type(filename: str) -> str:
    return {
        ".pdf": "application/pdf",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }[Path(filename).suffix.lower()]
