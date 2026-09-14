"""Validate ZIP members and symlinks before any native archive extraction."""

from collections import deque
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata
from zipfile import ZipFile

MAX_FILES = 30_000
MAX_EXPANDED_BYTES = 4 * 1024 * 1024 * 1024
_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.IGNORECASE)


def validate_archive(archive: ZipFile, destination: Path, *, allow_symlinks: bool = False) -> None:
    if destination.exists() and (destination.is_symlink() or any(destination.iterdir())):
        raise ValueError("The update staging directory must be empty and not a link.")
    members = archive.infolist()
    if not members or len(members) > MAX_FILES or sum(m.file_size for m in members) > MAX_EXPANDED_BYTES:
        raise ValueError("The update ZIP exceeds extraction limits.")
    entries = {}
    links = {}
    canonical = set()
    for member in members:
        name = member.filename.rstrip("/")
        parts = name.split("/")
        if (member.orig_filename != member.filename or not name or len(name) > 1024
                or any(part in {"", ".", ".."} or part.endswith((" ", "."))
                       or _RESERVED.match(part) or any(ord(c) < 32 or c in '\\:<>"|?*' for c in part)
                       for part in parts)):
            raise ValueError("The update ZIP contains an unsafe path.")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in canonical:
            raise ValueError("The update ZIP contains duplicate or aliased paths.")
        canonical.add(key)
        mode = stat.S_IFMT(member.external_attr >> 16)
        if mode not in {0, stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK} or member.flag_bits & 1:
            raise ValueError("The update ZIP contains an unsupported file type.")
        entries[key] = member.is_dir()
        if mode == stat.S_IFLNK:
            if not allow_symlinks or member.file_size > 4096 or member.is_dir():
                raise ValueError("The update ZIP contains an unsupported symbolic link.")
            link = archive.read(member).decode("utf-8")
            if not link or link.startswith("/") or "\\" in link or any(ord(c) < 32 or c == ":" for c in link):
                raise ValueError("The update ZIP contains an unsafe symbolic link.")
            links[key] = unicodedata.normalize("NFC", link).casefold()
    # A native extractor must never traverse an archive-created link, even if
    # its target appears safe: ordering and aliasing differ between extractors.
    for name in entries:
        for parent in PurePosixPath(name).parents:
            if str(parent) in entries and not entries[str(parent)]:
                raise ValueError("The update ZIP writes through a file or symbolic link.")
    # Resolve link chains virtually, with '..' applied AFTER link expansion.
    for name in links:
        pending = deque(name.split("/"))
        resolved = []
        traversals = 0
        while pending:
            part = pending.popleft()
            if part in {"", "."}:
                continue
            if part == "..":
                if len(resolved) <= 1:
                    raise ValueError("The update ZIP contains an unsafe symbolic link.")
                resolved.pop()
                continue
            candidate = "/".join([*resolved, part])
            if candidate in links:
                traversals += 1
                if traversals > 40:
                    raise ValueError("The update ZIP contains a symbolic link cycle.")
                pending.extendleft(reversed(links[candidate].split("/")))
            else:
                resolved.append(part)
        if not resolved or resolved[0] != name.split("/")[0] or not resolved[0].endswith(".app"):
            raise ValueError("The update ZIP contains an unsafe symbolic link.")


def reject_tree_links(root: Path) -> None:
    """Portable user-data copying must not follow junctions or symbolic links."""
    if root.is_symlink() or root.is_junction():
        raise ValueError("Linked update or settings directories are not supported.")
    if root.is_dir():
        for child in root.iterdir():
            reject_tree_links(child)
