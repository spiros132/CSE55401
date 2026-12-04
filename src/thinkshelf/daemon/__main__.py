"""Entry point: lock the data directory, bind the socket, serve."""

from __future__ import annotations

import argparse
import fcntl
import os
import sys
from pathlib import Path
from socket import AF_UNIX, SOCK_STREAM, socket

import uvicorn

from thinkshelf import paths
from thinkshelf.daemon.app import create_app


def _acquire_lock(path: Path) -> int:
    """Return an open fd holding the exclusive lock for this process's lifetime."""
    fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        sys.exit(f"thinkshelf-daemon is already running (lock held: {path})")
    os.write(fd, str(os.getpid()).encode())
    return fd


def main() -> None:
    parser = argparse.ArgumentParser(prog="thinkshelf-daemon")
    parser.add_argument("--data-dir", help="override the data directory")
    args = parser.parse_args()

    if args.data_dir:
        os.environ["THINKSHELF_DATA_DIR"] = args.data_dir

    data = paths.ensure_data_dir()
    lock = _acquire_lock(paths.lock_path())
    sock_path = paths.socket_path()
    sock_path.unlink(missing_ok=True)

    listener = socket(AF_UNIX, SOCK_STREAM)
    listener.bind(str(sock_path))
    sock_path.chmod(0o600)
    listener.listen(64)

    print(f"thinkshelf-daemon listening on {sock_path} (data: {data})", flush=True)
    try:
        uvicorn.Server(uvicorn.Config(create_app(), log_level="info")).run(
            sockets=[listener]
        )
    finally:
        listener.close()
        sock_path.unlink(missing_ok=True)
        os.close(lock)


if __name__ == "__main__":
    main()
