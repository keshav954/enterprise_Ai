import contextvars
import hashlib
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

# Base workspace directory (user-facing files only —
# the AI agent cannot access the app's own source code or escape sandbox)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
WORKSPACE_DIR = PROJECT_ROOT / "workspace"
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

# ContextVar for per-user workspace isolation and agent-execution gating
current_key_hash: contextvars.ContextVar[str] = contextvars.ContextVar("current_key_hash", default="dev_default")
in_agent_execution: contextvars.ContextVar[bool] = contextvars.ContextVar("in_agent_execution", default=False)


def sanitize_tenant_id(key_hash: str) -> str:
    """Return a filesystem-safe, fixed-length tenant identifier from a key_hash."""
    raw = (key_hash or "dev_default").strip() or "dev_default"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", raw):
        raw = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw[:16]


def set_current_key_hash(key_hash: str):
    """Sets the caller's sanitized key hash in contextvars for per-user workspace isolation."""
    raw = (key_hash or "dev_default").strip() or "dev_default"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", raw):
        raw = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return current_key_hash.set(raw)


def get_current_key_hash() -> str:
    """Gets the caller's key hash from contextvars."""
    return current_key_hash.get() or "dev_default"


def set_agent_execution(active: bool):
    """Mark whether execution is occurring inside an autonomous AI tool call."""
    return in_agent_execution.set(bool(active))


def is_agent_execution() -> bool:
    """Return True if currently executing inside an autonomous AI tool call."""
    return bool(in_agent_execution.get())


def wrap_untrusted_data(content: str, label: str = "DATA", source: str = "") -> str:
    """
    Wrap external file, spreadsheet, or document text in clear data delimiters
    and neutralize any forged closing markers so the model treats content strictly as DATA.
    """
    clean_label = re.sub(r"[^A-Z0-9_]", "_", str(label or "DATA").upper())
    raw = "" if content is None else str(content)
    safe_body = raw.replace("<<<END_UNTRUSTED_", "<<<ESCAPED_END_UNTRUSTED_")
    safe_source = str(source or "").replace('"', "'").replace("\n", " ").strip()
    source_attr = f' source="{safe_source}"' if safe_source else ""
    return (
        f"<<<BEGIN_UNTRUSTED_{clean_label}{source_attr}>>>\n"
        f"{safe_body}\n"
        f"<<<END_UNTRUSTED_{clean_label}>>>"
    )


def get_workspace_dir() -> Path:
    """
    Returns the sandboxed workspace directory for the current caller.
    Each API key gets workspace/<first 16 chars of key_hash>/.
    Created on first use.
    """
    subfolder = sanitize_tenant_id(get_current_key_hash())
    user_workspace = WORKSPACE_DIR / subfolder
    user_workspace.mkdir(parents=True, exist_ok=True)

    # Seed sample workspace datasets only when SEED_SAMPLE_DATA is enabled
    from app.config.settings import settings

    if settings.seed_sample_data:
        samples_ws = PROJECT_ROOT / "samples" / "workspace"
        for seed_dir in (WORKSPACE_DIR, samples_ws):
            if seed_dir.exists():
                for base_seed in seed_dir.iterdir():
                    if not base_seed.is_symlink() and base_seed.is_file() and not base_seed.name.startswith("."):
                        target_seed = user_workspace / base_seed.name
                        if not target_seed.exists():
                            try:
                                shutil.copy2(base_seed, target_seed)
                            except Exception:
                                pass

    return user_workspace


# Files that AI is NOT allowed to access (checked case-insensitively)
SENSITIVE_FILES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "secrets.json",
}
SENSITIVE_FILES_LOWER = {name.lower() for name in SENSITIVE_FILES}

# Maximum file size allowed for read/write operations (1 MB)
MAX_FILE_BYTES = 1024 * 1024
MAX_DIR_COPY_BYTES = 10 * MAX_FILE_BYTES


def is_sensitive_filename(name: str) -> bool:
    """Case-insensitive check against protected secret/environment filenames (ignoring Windows trailing dots)."""
    cleaned = str(name).strip().rstrip(".")
    base_name = cleaned.split(":", 1)[0]
    return base_name.lower() in SENSITIVE_FILES_LOWER


def _is_hidden_rel_path(rel_path: Path) -> bool:
    """Return True if any segment in rel_path starts with '.'."""
    return any(part.startswith(".") for part in rel_path.parts)


def _validate_tree_for_transfer(root_dir: Path, resolved_workspace: Path) -> None:
    """
    Recursively validate a directory before copy/move so symlinks, sensitive files,
    or oversized files cannot bypass sandbox limits.
    """
    total_bytes = 0
    for walk_root, dirs, files in os.walk(root_dir, topdown=True, followlinks=False):
        walk_path = Path(walk_root)
        for d_name in dirs:
            d_path = walk_path / d_name
            if d_path.is_symlink():
                raise PermissionError("Access Denied: Symlink escapes workspace boundary.")
        for f_name in files:
            f_path = walk_path / f_name
            if f_path.is_symlink():
                raise PermissionError("Access Denied: Symlink escapes workspace boundary.")
            if is_sensitive_filename(f_name):
                raise PermissionError("Access Denied: Access to sensitive system file is forbidden.")
            size = f_path.stat().st_size
            if size > MAX_FILE_BYTES:
                raise ValueError(f"Error: File '{f_name}' exceeds maximum allowed size of 1 MB.")
            total_bytes += size
            if total_bytes > MAX_DIR_COPY_BYTES:
                raise ValueError("Error: Directory total size exceeds maximum transfer limit (10 MB).")


def safe_workspace_path(path_str: str) -> Path:
    """
    Validates that a path is safe and strictly contained within the user's workspace.
    Rejects:
    - Empty paths
    - Absolute paths (leading slashes, Windows drive letters, Path.is_absolute())
    - Path traversal attacks (..)
    - Sandbox root paths (., ./)
    - Symlinks that escape the user's workspace
    - Sensitive configuration / secret files
    """
    if not path_str or not str(path_str).strip():
        raise ValueError("Invalid path: path cannot be empty.")

    clean_str = str(path_str).strip()

    # Reject explicit absolute paths
    if (
        clean_str.startswith("/")
        or clean_str.startswith("\\")
        or Path(clean_str).is_absolute()
        or (len(clean_str) > 1 and clean_str[1] == ":")
    ):
        raise PermissionError("Access Denied: Absolute paths are not permitted.")

    # Cross-platform normalization: reject .. traversal, colons (ADS/drives), and trailing-dot filenames
    normalized_str = clean_str.replace("\\", "/")
    parts = [p for p in normalized_str.split("/") if p and p != "."]
    if ".." in normalized_str.split("/"):
        raise PermissionError("Access Denied: Path escapes the sandboxed workspace.")
    if ":" in clean_str or any(p != "." and p.endswith(".") for p in parts):
        raise PermissionError("Access Denied: Invalid filename syntax.")

    # Sandbox root guard: refuse direct access/deletion/rename of workspace root (.)
    if normalized_str in (".", "./", ".\\") or not parts:
        raise PermissionError("Access Denied: Sandbox root directory cannot be modified or accessed directly.")

    ws = get_workspace_dir()
    resolved_workspace = ws.resolve()
    target_path = ws / normalized_str
    resolved_target = target_path.resolve()

    # Reject direct references that resolve to the sandbox root itself
    if resolved_target == resolved_workspace:
        raise PermissionError("Access Denied: Sandbox root directory cannot be modified or accessed directly.")

    # Check path traversal
    if not resolved_target.is_relative_to(resolved_workspace):
        raise PermissionError("Access Denied: Path escapes the sandboxed workspace.")

    # Check for symlink escapes along all components and disallow dotfile escapes
    if _is_hidden_rel_path(Path(normalized_str)):
        raise PermissionError("Access Denied: Access to hidden files or folders is forbidden.")

    curr = target_path
    while curr != ws and curr.parent != curr:
        if curr.is_symlink():
            if not curr.resolve().is_relative_to(resolved_workspace):
                raise PermissionError("Access Denied: Symlink escapes workspace boundary.")
            if _is_hidden_rel_path(curr.resolve().relative_to(resolved_workspace)):
                raise PermissionError("Access Denied: Hidden symlink target is forbidden.")
        curr = curr.parent

    # Check sensitive files case-insensitively
    if is_sensitive_filename(resolved_target.name) or is_sensitive_filename(target_path.name):
        raise PermissionError("Access Denied: Access to sensitive system file is forbidden.")

    return resolved_target


def get_directory_usage(directory: Path) -> tuple[int, int]:
    """Return (file_count, total_bytes) for regular non-symlink files inside directory."""
    if not directory.exists():
        return 0, 0
    resolved_root = directory.resolve()
    files = 0
    total_bytes = 0
    for item in directory.rglob("*"):
        if item.is_symlink():
            continue
        try:
            if not item.resolve().is_relative_to(resolved_root):
                continue
            if item.is_file():
                files += 1
                total_bytes += item.stat().st_size
        except Exception:
            continue
    return files, total_bytes


def check_directory_quota(
    directory: Path,
    additional_files: int = 0,
    additional_bytes: int = 0,
    label: str = "Workspace",
) -> str | None:
    """
    Validate file-count and total-byte quotas against directory before writing or copying.
    Returns a clear error string if a limit would be exceeded, otherwise None.
    """
    from app.config.settings import settings

    max_files = max(1, int(settings.workspace_max_files))
    max_mb = max(1, int(settings.workspace_max_total_mb))
    max_bytes = max_mb * 1024 * 1024

    current_files, current_bytes = get_directory_usage(directory)
    projected_files = current_files + max(0, int(additional_files))
    projected_bytes = current_bytes + max(0, int(additional_bytes))

    if max(0, int(additional_files)) > 0 and projected_files > max_files:
        return (
            f"Quota Exceeded: {label} file limit reached ({current_files} / {max_files} files maximum per key). "
            "Delete unused files before creating more."
        )
    if max(0, int(additional_bytes)) > 0 and projected_bytes > max_bytes:
        used_mb = current_bytes / (1024 * 1024)
        return (
            f"Quota Exceeded: {label} storage limit reached ({used_mb:.2f} MB / {max_mb} MB maximum per key). "
            "Delete unused files to free space."
        )
    return None


def check_workspace_quota(additional_files: int = 0, additional_bytes: int = 0) -> str | None:
    """Check file count and total MB quota for the current caller's isolated workspace."""
    return check_directory_quota(
        get_workspace_dir(),
        additional_files=additional_files,
        additional_bytes=additional_bytes,
        label="Workspace",
    )


def list_workspace_files():
    """
    Lists all files and folders in the workspace.
    """
    files = []
    ws = get_workspace_dir()
    resolved_workspace = ws.resolve()
    for item in ws.iterdir():
        if item.name.startswith(".") or is_sensitive_filename(item.name):
            continue
        if item.name in ["venv", "__pycache__"]:
            continue
        if item.is_symlink():
            try:
                if not item.resolve().is_relative_to(resolved_workspace):
                    continue
            except Exception:
                continue
        item_type = "Directory" if item.is_dir() else "File"
        files.append(f"- {item.name} ({item_type})")
    return "\n".join(files)


def read_workspace_file(filename: str):
    """
    Reads a file from the workspace, capped at 1 MB.
    """
    try:
        target_path = safe_workspace_path(filename)
        if not target_path.exists():
            return "File not found."
        if target_path.is_dir():
            return "Cannot read a directory."
        if target_path.stat().st_size > MAX_FILE_BYTES:
            return f"Error: File '{filename}' exceeds maximum allowed size of 1 MB."

        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        if is_agent_execution():
            return wrap_untrusted_data(text, label="FILE", source=filename)
        return text
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def write_workspace_file(filename: str, content: str):
    """
    Creates or overwrites a file, capped at 1 MB.
    In agent mode, overwriting an existing file requires prior human approval.
    """
    try:
        content_bytes = len(content.encode("utf-8"))
        if content_bytes > MAX_FILE_BYTES:
            return "Error: Content exceeds maximum allowed file size of 1 MB."

        target_path = safe_workspace_path(filename)
        if target_path.is_dir():
            return "Cannot write to a directory."

        existing_bytes = target_path.stat().st_size if target_path.exists() else 0
        delta_files = 0 if target_path.exists() else 1
        delta_bytes = max(0, content_bytes - existing_bytes)
        quota_err = check_workspace_quota(additional_files=delta_files, additional_bytes=delta_bytes)
        if quota_err:
            return quota_err

        agent_mode = is_agent_execution()
        reserved_task_id: str | None = None
        if agent_mode and target_path.exists():
            from app.tools.workflow_tools import reserve_human_approval, restore_human_approval

            reserved_task_id = reserve_human_approval(get_current_key_hash(), target_path=filename)
            if not reserved_task_id:
                return (
                    "Approval Required: Overwriting existing workspace files requires explicit prior human approval "
                    "in the Approvals workflow panel before execution."
                )

        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(content)
        except Exception:
            if reserved_task_id:
                restore_human_approval(reserved_task_id, get_current_key_hash())
            raise

        return f"Successfully wrote '{filename}'."
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def append_workspace_file(filename: str, content: str):
    """
    Appends text to a file. Creates the file if it doesn't exist. Capped at 1 MB total.
    """
    try:
        target_path = safe_workspace_path(filename)
        if target_path.is_dir():
            return "Cannot write to a directory."
        current_size = target_path.stat().st_size if target_path.exists() else 0
        content_bytes = len(content.encode("utf-8"))
        if current_size + content_bytes > MAX_FILE_BYTES:
            return "Error: File size after append would exceed 1 MB limit."

        delta_files = 0 if target_path.exists() else 1
        quota_err = check_workspace_quota(additional_files=delta_files, additional_bytes=content_bytes)
        if quota_err:
            return quota_err

        target_path.parent.mkdir(parents=True, exist_ok=True)
        with open(target_path, "a", encoding="utf-8") as f:
            f.write(content)

        return f"Successfully appended to '{filename}'."
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def delete_workspace_file(filename: str):
    """
    Deletes a file from the workspace.
    """
    try:
        agent_mode = is_agent_execution()
        reserved_task_id: str | None = None
        if agent_mode:
            from app.tools.workflow_tools import reserve_human_approval, restore_human_approval

            reserved_task_id = reserve_human_approval(get_current_key_hash(), target_path=filename)
            if not reserved_task_id:
                return (
                    "Approval Required: Deleting workspace files requires explicit prior human approval "
                    "in the Approvals workflow panel before execution."
                )

        try:
            target_path = safe_workspace_path(filename)
            if not target_path.exists():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "File not found."
            if target_path.is_dir():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Cannot delete a directory."

            target_path.unlink()
        except Exception:
            if reserved_task_id:
                restore_human_approval(reserved_task_id, get_current_key_hash())
            raise
        return f"Successfully deleted '{filename}'."
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def create_workspace_folder(foldername: str):
    """
    Creates a folder in the workspace.
    """
    try:
        target_path = safe_workspace_path(foldername)
        target_path.mkdir(parents=True, exist_ok=True)
        return f"Successfully created folder '{foldername}'."
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def delete_workspace_folder(foldername: str):
    """
    Deletes an empty folder from the workspace.
    """
    try:
        agent_mode = is_agent_execution()
        reserved_task_id: str | None = None
        if agent_mode:
            from app.tools.workflow_tools import reserve_human_approval, restore_human_approval

            reserved_task_id = reserve_human_approval(get_current_key_hash(), target_path=foldername)
            if not reserved_task_id:
                return (
                    "Approval Required: Deleting workspace folders requires explicit prior human approval "
                    "in the Approvals workflow panel before execution."
                )

        try:
            target_path = safe_workspace_path(foldername)
            if not target_path.exists():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Folder not found."
            if not target_path.is_dir():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "This is not a folder."

            target_path.rmdir()
        except Exception:
            if reserved_task_id:
                restore_human_approval(reserved_task_id, get_current_key_hash())
            raise
        return f"Successfully deleted folder '{foldername}'."
    except (PermissionError, ValueError):
        return "Access Denied."
    except OSError:
        return "Folder is not empty."
    except Exception as e:
        return f"Error: {str(e)}"


def rename_workspace_item(old_name: str, new_name: str):
    """
    Renames a file or folder in the workspace safely without overwriting targets or bypassing size/symlink limits.
    """
    try:
        old_path = safe_workspace_path(old_name)
        new_path = safe_workspace_path(new_name)

        if not old_path.exists():
            return "Source not found."
        if new_path.exists():
            return "Destination already exists."

        resolved_workspace = get_workspace_dir().resolve()
        if old_path.is_dir():
            _validate_tree_for_transfer(old_path, resolved_workspace)
        elif old_path.is_symlink():
            return "Access Denied."
        elif old_path.stat().st_size > MAX_FILE_BYTES:
            return "Error: File exceeds maximum allowed size of 1 MB."

        new_path.parent.mkdir(parents=True, exist_ok=True)
        old_path.rename(new_path)
        return f"Successfully renamed '{old_name}' to '{new_name}'."
    except PermissionError:
        return "Access Denied."
    except ValueError as e:
        return str(e) if str(e).startswith("Error:") else "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def move_workspace_item(source: str, destination: str):
    """
    Moves a file or folder to another location within workspace without overwriting existing targets.
    In agent mode, requires prior explicit human approval.
    """
    try:
        agent_mode = is_agent_execution()
        reserved_task_id: str | None = None
        if agent_mode:
            from app.tools.workflow_tools import reserve_human_approval, restore_human_approval

            reserved_task_id = reserve_human_approval(get_current_key_hash(), target_path=source)
            if not reserved_task_id:
                return (
                    "Approval Required: Moving workspace items requires explicit prior human approval "
                    "in the Approvals workflow panel before execution."
                )

        try:
            source_path = safe_workspace_path(source)
            destination_path = safe_workspace_path(destination)

            if not source_path.exists():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Source not found."
            if destination_path.exists():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Destination already exists."

            resolved_workspace = get_workspace_dir().resolve()
            if source_path.is_dir():
                if destination_path == source_path or destination_path.is_relative_to(source_path):
                    if reserved_task_id:
                        restore_human_approval(reserved_task_id, get_current_key_hash())
                    return "Error: Cannot move a directory into itself."
                _validate_tree_for_transfer(source_path, resolved_workspace)
            elif source_path.is_symlink():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Access Denied."
            elif source_path.stat().st_size > MAX_FILE_BYTES:
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Error: File exceeds maximum allowed size of 1 MB."

            destination_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source_path), str(destination_path))
        except Exception:
            if reserved_task_id:
                restore_human_approval(reserved_task_id, get_current_key_hash())
            raise
        return f"Successfully moved '{source}' to '{destination}'."
    except PermissionError:
        return "Access Denied."
    except ValueError as e:
        return str(e) if str(e).startswith("Error:") else "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def copy_workspace_item(source: str, destination: str):
    """
    Copies a file or folder within workspace without overwriting targets or following symlinks outside bounds.
    """
    try:
        source_path = safe_workspace_path(source)
        destination_path = safe_workspace_path(destination)

        if not source_path.exists():
            return "Source not found."
        if destination_path.exists():
            return "Destination already exists."

        resolved_workspace = get_workspace_dir().resolve()
        if source_path.is_dir():
            if destination_path == source_path or destination_path.is_relative_to(source_path):
                return "Error: Cannot copy a directory into itself."
            _validate_tree_for_transfer(source_path, resolved_workspace)
            src_files, src_bytes = get_directory_usage(source_path)
            quota_err = check_workspace_quota(additional_files=src_files, additional_bytes=src_bytes)
            if quota_err:
                return quota_err
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source_path, destination_path, symlinks=True, dirs_exist_ok=True)
        else:
            if source_path.is_symlink():
                return "Access Denied."
            src_size = source_path.stat().st_size
            if src_size > MAX_FILE_BYTES:
                return "Error: File exceeds maximum allowed size of 1 MB."
            quota_err = check_workspace_quota(additional_files=1, additional_bytes=src_size)
            if quota_err:
                return quota_err
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_path, destination_path)

        return f"Successfully copied '{source}' to '{destination}'."
    except PermissionError:
        return "Access Denied."
    except ValueError as e:
        return str(e) if str(e).startswith("Error:") else "Access Denied."
    except Exception as e:
        return f"Error: {str(e)}"


def workspace_tree():
    """
    Displays the workspace tree, skipping hidden directories, sensitive files, and symlink escapes.
    """
    lines = []
    ws = get_workspace_dir()
    resolved_workspace = ws.resolve()
    for path in sorted(ws.rglob("*")):
        rel = path.relative_to(ws)
        if _is_hidden_rel_path(rel) or is_sensitive_filename(path.name) or "venv" in rel.parts or "__pycache__" in rel.parts:
            continue
        if path.is_symlink():
            try:
                if not path.resolve().is_relative_to(resolved_workspace):
                    continue
            except Exception:
                continue
        level = len(rel.parts)
        indent = "    " * (level - 1)
        prefix = "📁" if path.is_dir() else "📄"
        lines.append(f"{indent}{prefix} {path.name}")
    return "\n".join(lines)


def workspace_summary():
    """
    Returns project statistics, skipping hidden directories and sensitive files.
    """
    files = 0
    folders = 0
    extensions = {}
    ws = get_workspace_dir()
    resolved_workspace = ws.resolve()

    for path in ws.rglob("*"):
        rel = path.relative_to(ws)
        if _is_hidden_rel_path(rel) or is_sensitive_filename(path.name) or "venv" in rel.parts or "__pycache__" in rel.parts:
            continue
        if path.is_symlink():
            try:
                if not path.resolve().is_relative_to(resolved_workspace):
                    continue
            except Exception:
                continue
        if path.is_dir():
            folders += 1
        elif path.is_file():
            files += 1
            ext = path.suffix.lower()
            extensions[ext] = extensions.get(ext, 0) + 1

    result = [f"Folders: {folders}", f"Files: {files}", "", "File Types:"]
    for ext, count in sorted(extensions.items()):
        name = ext if ext else "[no extension]"
        result.append(f"{name}: {count}")

    return "\n".join(result)


def get_file_information(filename: str):
    """
    Returns file information.
    """
    try:
        target = safe_workspace_path(filename)
        if not target.exists():
            return "File not found."

        stat = target.stat()
        ws = get_workspace_dir()
        return {
            "name": target.name,
            "relative_path": str(target.relative_to(ws.resolve())),
            "absolute_path": str(target),
            "size_bytes": stat.st_size,
            "created": datetime.fromtimestamp(stat.st_ctime).isoformat(),
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        }
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return str(e)


def count_workspace_files():
    """
    Counts files and folders, skipping hidden directories and sensitive files.
    """
    files = 0
    folders = 0
    ws = get_workspace_dir()
    resolved_workspace = ws.resolve()
    for item in ws.rglob("*"):
        rel = item.relative_to(ws)
        if _is_hidden_rel_path(rel) or is_sensitive_filename(item.name) or "venv" in rel.parts or "__pycache__" in rel.parts:
            continue
        if item.is_symlink():
            try:
                if not item.resolve().is_relative_to(resolved_workspace):
                    continue
            except Exception:
                continue
        if item.is_file():
            files += 1
        elif item.is_dir():
            folders += 1

    return {"files": files, "folders": folders}
