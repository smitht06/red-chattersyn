"""Images for chat rows: fetched with httpx, decoded off the GUI thread, kept in memory
and on disk between runs (DiskCache), and announced on bridge.image_ready."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import tempfile
import time
from collections import OrderedDict
from pathlib import Path

import httpx
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Signal
from PySide6.QtGui import QImage, QImageReader, QMovie, QPixmap

from .sandbox_fix import heal_before_decode

DISK_MAX_BYTES = 256 * 1024 * 1024
MAX_AGE = 30 * 24 * 3600  # emote/badge/avatar URLs are immutable by id


class DiskCache:
    def __init__(self, root: Path, *, max_bytes: int = DISK_MAX_BYTES, max_age: float = MAX_AGE):
        self.root = Path(root)
        self.max_bytes = max_bytes
        self.max_age = max_age

    def _path(self, url: str) -> Path:
        return self.root / hashlib.sha256(url.encode("utf-8")).hexdigest()

    def get(self, url: str) -> bytes | None:
        path = self._path(url)
        try:
            if time.time() - path.stat().st_mtime > self.max_age:
                return None
            data = path.read_bytes()
            os.utime(path)  # recently used: keep it through the next prune
            return data
        except FileNotFoundError:
            return None

    def put(self, url: str, data: bytes) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp, self._path(url))
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
            raise

    def _entries(self) -> list[tuple[float, int, Path]]:
        if not self.root.is_dir():
            return []
        entries = []
        for path in self.root.iterdir():
            with contextlib.suppress(FileNotFoundError):
                stat = path.stat()
                entries.append((stat.st_mtime, stat.st_size, path))
        return entries

    def prune(self) -> int:
        """Drop expired files, then the oldest until under max_bytes; returns
        how many were removed."""
        now = time.time()
        removed = 0
        keep = []
        for mtime, size, path in sorted(self._entries()):
            # A .tmp- file under an hour old may be a write still in flight.
            stale_tmp = path.name.startswith(".tmp-") and now - mtime > 3600
            if now - mtime > self.max_age or stale_tmp:
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
                    removed += 1
            else:
                keep.append((mtime, size, path))
        total = sum(size for _, size, _ in keep)
        for _, size, path in keep:  # oldest first
            if total <= self.max_bytes:
                break
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
                removed += 1
            total -= size
        return removed

    def clear(self) -> None:
        for _, _, path in self._entries():
            with contextlib.suppress(FileNotFoundError):
                path.unlink()

    def size_bytes(self) -> int:
        return sum(size for _, size, _ in self._entries())


log = logging.getLogger(__name__)

MAX_BYTES = 256 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024  # one download; emotes and avatars are far smaller
MAX_MOVIES = 64
TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=20.0, pool=10.0)


def _decode_image(data: bytes) -> tuple[QImage, bool]:
    """Runs in an executor thread; QImage/QImageReader are safe off the GUI thread.
    Returns (first frame, has more than one frame)."""
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf)
    multi_frame = reader.supportsAnimation() and reader.imageCount() > 1
    return reader.read(), multi_frame


def _estimate_bytes(image: QImage) -> int:
    return max(image.sizeInBytes(), image.width() * image.height() * 4)


class ImageCache(QObject):
    image_ready = Signal(str)  # url
    frame_changed = Signal(str)  # url — an animated emote advanced a frame

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._cache: OrderedDict[str, QPixmap | tuple[QMovie, QBuffer]] = OrderedDict()
        self._bytes = 0
        self._inflight: set[str] = set()
        self._movies = 0
        self._client: httpx.AsyncClient | None = None
        self.max_bytes = MAX_BYTES
        self._tasks: set[asyncio.Task] = set()
        self._refused: set[str] = set()  # URLs over MAX_IMAGE_BYTES
        self.max_movies = MAX_MOVIES
        # Optional on-disk copy of downloaded bytes (DiskCache; wired by app.py).
        self.disk: DiskCache | None = None

    # -- public ---------------------------------------------------------------

    def request(self, url: str, animated: bool = False) -> QPixmap | QMovie | None:
        """The cached image for `url`, or None while it is fetched (ask again after
        `image_ready(url)`). With `animated`, a multi-frame image is a playing QMovie."""
        key = self._key(url, animated)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached[0] if isinstance(cached, tuple) else cached
        if url in self._refused:
            return None  # over the size cap: never downloaded again
        if key not in self._inflight:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return None  # no event loop (plain synchronous code): nothing can fetch
            self._inflight.add(key)
            task = loop.create_task(self._fetch(url, animated, key))
            self._tasks.add(task)  # keep a reference until it finishes
            task.add_done_callback(self._tasks.discard)
        return None

    def invalidate(self, url: str) -> None:
        for animated in (False, True):
            key = self._key(url, animated)
            entry = self._cache.pop(key, None)
            if entry is not None:
                self._discard(entry)

    def clear(self) -> None:
        while self._cache:
            _, entry = self._cache.popitem(last=False)
            self._discard(entry)

    # -- internals --------------------------------------------------------------

    @staticmethod
    def _key(url: str, animated: bool) -> str:
        return ("a:" if animated else "i:") + url

    def _refuse(self, url: str) -> None:
        self._refused.add(url)
        log.info("image too large (> 8 MB), skipped: %s", url)

    async def _download(self, url: str) -> bytes | None:
        """The image's bytes, or None when it's larger than MAX_IMAGE_BYTES —
        checked against Content-Length and again while reading, so a body
        without that header is cut off too."""
        async with self._client.stream("GET", url) as response:
            response.raise_for_status()
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                return self._refuse(url)
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_IMAGE_BYTES:
                    return self._refuse(url)
                chunks.append(chunk)
            return b"".join(chunks)

    async def _fetch(self, url: str, animated: bool, key: str) -> None:
        loop = asyncio.get_running_loop()
        data = await self._disk_call(loop, "get", url)
        from_disk = data is not None
        if data is None:
            try:
                if self._client is None:
                    self._client = httpx.AsyncClient(timeout=TIMEOUT)
                data = await self._download(url)
            except Exception as exc:
                log.debug("image fetch failed for %s: %s", url, exc)
                self._inflight.discard(key)
                return

        if data is None:  # over the size cap: logged by _download
            self._inflight.discard(key)
            return

        # Imageformat plugins load at first decode and the dev sandbox may have
        # re-hidden them: heal right before decoding (a no-op in installed builds).
        heal_before_decode()
        try:
            image, multi_frame = await loop.run_in_executor(None, _decode_image, data)
        except Exception as exc:
            log.debug("image decode failed for %s: %s", url, exc)
            self._inflight.discard(key)
            return

        if image.isNull():
            self._inflight.discard(key)
            return
        if not from_disk:
            # Only bytes that decoded are worth keeping for the next run.
            await self._disk_call(loop, "put", url, data)

        # Single-frame data is kept as a pixmap even when asked as animated, so it
        # takes no movie slot (IRC tags don't say which Twitch emotes animate).
        if animated and multi_frame:
            buffer = QBuffer()
            buffer.setData(QByteArray(data))
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            movie = QMovie(buffer)
            movie.setCacheMode(QMovie.CacheMode.CacheAll)
            movie.frameChanged.connect(lambda _frame, u=url: self.frame_changed.emit(u))
            movie.start()
            entry: QPixmap | tuple[QMovie, QBuffer] = (movie, buffer)
            self._movies += 1
        else:
            entry = QPixmap.fromImage(image)

        self._cache[key] = entry
        self._cache.move_to_end(key)
        self._bytes += _estimate_bytes(image)
        self._evict()
        self.image_ready.emit(url)
        self._inflight.discard(key)

    async def _disk_call(self, loop, method: str, *args):
        """DiskCache.<method>(*args) in the executor; disk trouble is logged
        and ignored (None) so the network path always still works."""
        if self.disk is None:
            return None
        try:
            return await loop.run_in_executor(None, getattr(self.disk, method), *args)
        except Exception as exc:
            log.debug("image disk cache %s failed for %s: %s", method, args[0], exc)
            return None

    def _discard(self, entry: QPixmap | tuple[QMovie, QBuffer]) -> None:
        if isinstance(entry, tuple):
            movie, _buffer = entry
            self._movies -= 1
            movie.stop()
            movie.setDevice(None)
            movie.deleteLater()

    def _evict(self) -> None:
        while self._cache and (self._bytes > self.max_bytes or self._movies > self.max_movies):
            _, entry = self._cache.popitem(last=False)
            if isinstance(entry, tuple):
                self._bytes -= max(64 * 1024, _estimate_bytes(entry[0].currentImage()))
                self._discard(entry)
            else:
                self._bytes -= max(64 * 1024, _estimate_bytes(entry.toImage()))


# Module-level singleton: widgets and services import this directly.
image_cache = ImageCache()
