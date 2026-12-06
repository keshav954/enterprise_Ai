from typing import List, Union

from app.tools.workspace_tools import (
    MAX_FILE_BYTES,
    check_workspace_quota,
    get_current_key_hash,
    get_workspace_dir,
    is_agent_execution,
    read_workspace_file,
    safe_workspace_path,
    wrap_untrusted_data,
)

SKIPPED_DIR_NAMES = {"venv", "__pycache__"}


def read_multiple_workspace_files(filenames: Union[List[str], str]):
    """
    Reads multiple files and returns concatenated results.
    Each file access is validated and capped at 1 MB.
    """
    if isinstance(filenames, str):
        file_list = [f.strip() for f in filenames.split(",") if f.strip()]
    else:
        file_list = list(filenames or [])

    if not file_list:
        return "No filenames provided."

    results = []
    for filename in file_list:
        results.append(f"\n===== {filename} =====\n")
        results.append(read_workspace_file(filename))
    return "\n".join(results)


def read_workspace_lines(filename: str, start: int, end: int):
    """
    Reads only selected line ranges from a file (1-indexed, inclusive). Capped at 1 MB.
    """
    try:
        if start < 1 or end < start:
            return "Invalid line range: 'start' must be >= 1 and 'end' must be >= 'start'."

        target = safe_workspace_path(filename)
        if not target.exists():
            return "File not found."
        if target.is_dir():
            return "Cannot read a directory."
        if target.stat().st_size > MAX_FILE_BYTES:
            return f"Error: File '{filename}' exceeds maximum allowed size of 1 MB."

        with open(target, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        start_idx = max(0, start - 1)
        end_idx = min(len(lines), end)
        snippet = "".join(lines[start_idx:end_idx])
        if is_agent_execution():
            return wrap_untrusted_data(snippet, label="FILE", source=f"{filename}:{start}-{end}")
        return snippet
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return str(e)


def replace_text_in_file(filename: str, old_text: str, new_text: str):
    """
    Replaces text inside a file with size limits (1 MB).
    In agent mode, overwriting an existing file requires prior human approval.
    """
    try:
        agent_mode = is_agent_execution()
        reserved_task_id: str | None = None
        if agent_mode:
            from app.tools.workflow_tools import reserve_human_approval, restore_human_approval

            reserved_task_id = reserve_human_approval(get_current_key_hash(), target_path=filename)
            if not reserved_task_id:
                return (
                    "Approval Required: Overwriting existing workspace files requires explicit prior human approval "
                    "in the Approvals workflow panel before execution."
                )

        try:
            if not old_text:
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "old_text must not be empty."

            target = safe_workspace_path(filename)
            if not target.exists():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "File not found."
            if target.is_dir():
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Cannot edit a directory."
            if target.stat().st_size > MAX_FILE_BYTES:
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return f"Error: File '{filename}' exceeds maximum allowed size of 1 MB."

            # Strict decoding: refuse to edit files we can't read losslessly
            try:
                with open(target, "r", encoding="utf-8") as f:
                    content = f.read()
            except UnicodeDecodeError:
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Cannot edit: file is not valid UTF-8 text."

            if old_text not in content:
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Target text to replace was not found in file."

            new_content = content.replace(old_text, new_text)
            new_bytes = len(new_content.encode("utf-8"))
            if new_bytes > MAX_FILE_BYTES:
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return "Error: Resulting file size would exceed 1 MB limit."

            delta_bytes = max(0, new_bytes - len(content.encode("utf-8")))
            quota_err = check_workspace_quota(additional_files=0, additional_bytes=delta_bytes)
            if quota_err:
                if reserved_task_id:
                    restore_human_approval(reserved_task_id, get_current_key_hash())
                return quota_err

            with open(target, "w", encoding="utf-8") as f:
                f.write(new_content)
        except Exception:
            if reserved_task_id:
                restore_human_approval(reserved_task_id, get_current_key_hash())
            raise

        return "Replacement completed."
    except (PermissionError, ValueError):
        return "Access Denied."
    except Exception as e:
        return str(e)


def list_python_files():
    """
    Lists all Python files in the workspace (safely skipping symlink escapes).
    """
    files = []
    ws = get_workspace_dir()
    resolved_workspace = ws.resolve()
    for file in ws.rglob("*.py"):
        if file.is_symlink():
            try:
                if not file.resolve().is_relative_to(resolved_workspace):
                    continue
            except Exception:
                continue
        relative = file.relative_to(ws)
        if any(part.startswith(".") or part in SKIPPED_DIR_NAMES for part in relative.parts):
            continue
        files.append(str(relative))
    return "\n".join(files)
