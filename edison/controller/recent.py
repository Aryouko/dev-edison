"""Projects shown on the home page and in the "Projets récents" menu."""

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QFile, QSettings

from edison.config import PROJECT_EXTENSION, backups_dir, projects_dir
from edison.model.project import ProjectFileError, read_project_file

logger = logging.getLogger(__name__)

MAX_RECENT = 8
_RECENT_KEY = "recent_projects"


@dataclass
class ProjectSummary:
    """What the home page displays for a project."""

    path: str
    name: str
    saved_at: float
    thumbnail: str | None


def recent_projects() -> list[str]:
    """Return the recently opened project files that still exist."""
    value = QSettings().value(_RECENT_KEY, [])
    paths = [value] if isinstance(value, str) else list(value or [])
    return [path for path in paths if Path(path).exists()]


def add_recent_project(path: str | Path) -> None:
    """Put a project at the top of the recent list."""
    path = str(Path(path).resolve())
    paths = [path] + [p for p in recent_projects() if p != path]
    QSettings().setValue(_RECENT_KEY, paths[:MAX_RECENT])


def list_projects() -> list[ProjectSummary]:
    """Return the projects of the default folder and the recent ones, most recent first."""
    paths = {str(p.resolve()) for p in projects_dir().glob(f"*{PROJECT_EXTENSION}")}
    paths.update(recent_projects())
    summaries = []
    for path in paths:
        try:
            data = read_project_file(path)
        except ProjectFileError:
            continue
        summaries.append(ProjectSummary(path, data.get("name", Path(path).stem),
                                        data.get("saved_at") or Path(path).stat().st_mtime, data.get("thumbnail")))
    return sorted(summaries, key=lambda summary: summary.saved_at, reverse=True)


def backup_path(path: str | Path) -> Path:
    """Return the file of the automatic backup of a project."""
    key = hashlib.sha1(str(Path(path).resolve()).encode()).hexdigest()[:16]
    return backups_dir() / f"{key}{PROJECT_EXTENSION}"


def find_backup(path: str | Path) -> Path | None:
    """Return the backup of a project if it is more recent than its file.

    The backup is removed when the project is saved or closed: there is one only if
    Edison stopped unexpectedly.
    """
    backup = backup_path(path)
    try:
        read_project_file(backup)
        if not Path(path).exists() or backup.stat().st_mtime > Path(path).stat().st_mtime:
            return backup
    except (ProjectFileError, OSError):
        pass
    return None


def remove_backup(path: str | Path) -> None:
    """Delete the backup of a project, if any."""
    try:
        backup_path(path).unlink(missing_ok=True)
    except OSError:
        logger.warning("Cannot delete the backup of %s", path, exc_info=True)


def unique_project_path(name: str) -> Path:
    """Return a free file name in the default folder for a new project."""
    safe = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" .") or "Projet"
    path = projects_dir() / f"{safe}{PROJECT_EXTENSION}"
    number = 2
    while path.exists():
        path = projects_dir() / f"{safe} ({number}){PROJECT_EXTENSION}"
        number += 1
    return path


def delete_project(path: str | Path) -> None:
    """Move a project file to the recycle bin and forget it (the imported media are kept).

    Raises
    ------
    OSError
        If the file cannot be moved.
    """
    path = str(Path(path).resolve())
    if Path(path).exists() and not QFile.moveToTrash(path):
        raise OSError("Le fichier n'a pas pu être placé dans la corbeille.")
    QSettings().setValue(_RECENT_KEY, [p for p in recent_projects() if p != path])
