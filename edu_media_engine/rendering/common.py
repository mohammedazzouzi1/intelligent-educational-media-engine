"""Local FFmpeg and atomic file utilities."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile


def is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(path))


def assert_regular_path(path: Path) -> Path:
    target = Path(path)
    for entry in (target, *target.parents):
        if entry.exists() and is_link_or_junction(entry):
            raise ValueError(f"Refusing symlink or junction path: {entry}")
    return target

def binary(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        raise FileNotFoundError(f"{name} was not found on PATH.")
    return found

def run(args, *, data: bytes | None = None, cwd: Path | None = None):
    result = subprocess.run(args, input=data, capture_output=True, cwd=cwd)
    if result.returncode:
        stderr = result.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"{args[0]} exited {result.returncode}\n{stderr.strip()}")
    return result


def ffmpeg(*args: str, data: bytes | None = None, cwd: Path | None = None):
    return run([binary("ffmpeg"), "-nostdin", "-hide_banner", "-filter_threads", "1", *args], data=data, cwd=cwd)


def probe(path: Path) -> dict:
    return json.loads(run([
        binary("ffprobe"), "-v", "error", "-protocol_whitelist", "file", "-show_streams", "-show_format",
        "-of", "json", "-i", str(path),
    ]).stdout)


def read_json(path: Path):
    assert_regular_path(Path(path))
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_text(path: Path, text: str) -> None:
    path = assert_regular_path(Path(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False)
    temporary = Path(tmp.name)
    try:
        with tmp:
            tmp.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path: Path, value) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
