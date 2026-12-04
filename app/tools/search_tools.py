from app.tools.workspace_tools import (
    MAX_FILE_BYTES,
    _is_hidden_rel_path,
    get_workspace_dir,
    is_sensitive_filename,
)


def _should_skip_workspace_path(path, ws, resolved_workspace) -> bool:
    rel = path.relative_to(ws)
    if (
        _is_hidden_rel_path(rel)
        or is_sensitive_filename(path.name)
        or "venv" in rel.parts
        or "__pycache__" in rel.parts
    ):
        return True
    try:
        resolved = path.resolve()
        if not resolved.is_relative_to(resolved_workspace):
            return True
        resolved_rel = resolved.relative_to(resolved_workspace)
        if _is_hidden_rel_path(resolved_rel) or is_sensitive_filename(resolved.name):
            return True
    except Exception:
        return True
    return False


def search_workspace_files(keyword: str):
    """
    Searches for files and folders by name, skipping hidden dirs, symlink escapes, and sensitive files.
    """
    try:
        matches = []
        keyword = keyword.lower()
        ws = get_workspace_dir()
        resolved_workspace = ws.resolve()
        for path in ws.rglob("*"):
            if _should_skip_workspace_path(path, ws, resolved_workspace):
                continue

            if keyword in path.name.lower():
                if path.is_dir():
                    matches.append(f"Directory: {path.relative_to(ws)}")
                else:
                    matches.append(f"File: {path.relative_to(ws)}")

        if not matches:
            return "No matching files found."
        return "\n".join(matches)
    except Exception as e:
        return f"Error: {str(e)}"


def search_text_in_workspace(text: str):
    """
    Searches for text inside all workspace files, skipping hidden dirs, symlink escapes, and sensitive files.
    """
    try:
        matches = []
        ws = get_workspace_dir()
        resolved_workspace = ws.resolve()
        for path in ws.rglob("*"):
            if not path.is_file() or _should_skip_workspace_path(path, ws, resolved_workspace):
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                continue

            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for line_number, line in enumerate(f, start=1):
                        if text.lower() in line.lower():
                            matches.append(
                                f"{path.relative_to(ws)} (Line {line_number}): {line.strip()}"
                            )
            except Exception:
                continue

        if not matches:
            return "No matching text found."
        return "\n".join(matches)
    except Exception as e:
        return f"Error: {str(e)}"


def search_workspace_text(text: str):
    """
    Searches for text in all files within the workspace and outputs line references.
    """
    results = []
    try:
        ws = get_workspace_dir()
        resolved_workspace = ws.resolve()
        for file in ws.rglob("*"):
            if not file.is_file() or _should_skip_workspace_path(file, ws, resolved_workspace):
                continue
            if file.stat().st_size > MAX_FILE_BYTES:
                continue

            try:
                with open(file, "r", encoding="utf-8", errors="replace") as f:
                    for line_number, line in enumerate(f, start=1):
                        if text.lower() in line.lower():
                            relative = file.relative_to(ws)
                            results.append(f"{relative} : Line {line_number}\n{line.strip()}")
            except Exception:
                continue

        if not results:
            return f"No matches found for '{text}'."
        return "\n\n".join(results)
    except Exception as e:
        return f"Error: {str(e)}"


def find_workspace_files(pattern: str):
    """
    Finds files whose names contain the given pattern.
    """
    try:
        matches = []
        ws = get_workspace_dir()
        resolved_workspace = ws.resolve()
        for item in ws.rglob("*"):
            if not item.is_file() or _should_skip_workspace_path(item, ws, resolved_workspace):
                continue

            if pattern.lower() in item.name.lower():
                matches.append(str(item.relative_to(ws)))

        if not matches:
            return f"No files found matching '{pattern}'."
        return "\n".join(matches)
    except Exception as e:
        return f"Error: {str(e)}"
