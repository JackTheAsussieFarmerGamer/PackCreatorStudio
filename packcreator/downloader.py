"""Fetch the mods a pack index points at.

A .mrpack does not contain mods, only URLs and hashes, so without this step a
"built" pack ships with an empty mods folder. Downloads are hash-verified and
cached, so rebuilding the same pack is close to instant.
"""

import hashlib
import os
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from . import APP_VERSION
from .paths import default_cache_dir

USER_AGENT = f"PackCreatorStudio/{APP_VERSION} (modpack server-pack builder)"

# Modrinth only allows pack indexes to point at these hosts. Honouring the same
# list means a tampered index cannot make the app fetch from anywhere it likes.
ALLOWED_HOSTS = {
    "cdn.modrinth.com",
    "api.modrinth.com",
    "github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "gitlab.com",
    "media.forgecdn.net",
    "edge.forgecdn.net",
}

CHUNK = 64 * 1024
TIMEOUT = 30


class _HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Mirrors may redirect (GitHub does), but never down to plain http."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme != "https":
            raise urllib.error.URLError("redirected to an insecure address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_HttpsOnlyRedirects)


def url_allowed(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    return (parsed.hostname or "").lower() in ALLOWED_HOSTS


@dataclass
class DownloadOutcome:
    path: str
    ok: bool = False
    from_cache: bool = False
    error: str = ""
    size: int = 0


class DownloadCancelled(Exception):
    pass


class Downloader:
    def __init__(self, cache_dir: str = "", workers: int = 8, cancel: threading.Event | None = None):
        self.cache_dir = cache_dir or default_cache_dir()
        self.workers = max(1, min(int(workers or 8), 16))
        self.cancel = cancel or threading.Event()
        os.makedirs(self.cache_dir, exist_ok=True)

    # -- cache -------------------------------------------------------------

    def _cache_key(self, pack_file) -> str:
        digest = pack_file.sha512 or pack_file.sha1
        if digest:
            return digest[:40]
        source = (pack_file.downloads[0] if pack_file.downloads else pack_file.path)
        return hashlib.sha1(source.encode("utf-8")).hexdigest()

    def _cache_path(self, pack_file) -> str:
        key = self._cache_key(pack_file)
        return os.path.join(self.cache_dir, key[:2], key)

    def clear_cache(self) -> int:
        """Delete every cached download. Returns the number of bytes freed."""
        freed = 0
        for root, _dirs, files in os.walk(self.cache_dir):
            for name in files:
                full = os.path.join(root, name)
                try:
                    freed += os.path.getsize(full)
                except OSError:
                    pass
        shutil.rmtree(self.cache_dir, ignore_errors=True)
        os.makedirs(self.cache_dir, exist_ok=True)
        return freed

    def cache_size(self) -> int:
        total = 0
        for root, _dirs, files in os.walk(self.cache_dir):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
        return total

    # -- verification ------------------------------------------------------

    @staticmethod
    def _verify(path: str, pack_file) -> bool:
        expected, algorithm = "", ""
        if pack_file.sha512:
            expected, algorithm = pack_file.sha512.lower(), "sha512"
        elif pack_file.sha1:
            expected, algorithm = pack_file.sha1.lower(), "sha1"

        if not expected:
            # No hash to check against; fall back to a plausible-size check.
            try:
                return os.path.getsize(path) > 0
            except OSError:
                return False

        digest = hashlib.new(algorithm)
        try:
            with open(path, "rb") as handle:
                for block in iter(lambda: handle.read(CHUNK), b""):
                    digest.update(block)
        except OSError:
            return False
        return digest.hexdigest().lower() == expected

    # -- fetching ----------------------------------------------------------

    def _download_to(self, url: str, target: str) -> int:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        written = 0
        with _opener.open(request, timeout=TIMEOUT) as response:
            with open(target, "wb") as handle:
                while True:
                    if self.cancel.is_set():
                        raise DownloadCancelled()
                    block = response.read(CHUNK)
                    if not block:
                        break
                    handle.write(block)
                    written += len(block)
        return written

    def fetch_one(self, pack_file, destination_root: str) -> DownloadOutcome:
        target = os.path.join(destination_root, pack_file.path.replace("/", os.sep))
        outcome = DownloadOutcome(path=pack_file.path)

        if self.cancel.is_set():
            outcome.error = "cancelled"
            return outcome

        os.makedirs(os.path.dirname(target) or destination_root, exist_ok=True)

        cached = self._cache_path(pack_file)
        if os.path.isfile(cached) and self._verify(cached, pack_file):
            shutil.copy2(cached, target)
            outcome.ok = True
            outcome.from_cache = True
            outcome.size = os.path.getsize(target)
            return outcome

        usable = [u for u in pack_file.downloads if url_allowed(u)]
        if not usable:
            blocked = [u for u in pack_file.downloads if not url_allowed(u)]
            outcome.error = (
                f"download host not allowed: {blocked[0]}" if blocked else "no download URL in the pack index"
            )
            return outcome

        errors = []
        for url in usable:
            temporary = target + ".part"
            try:
                size = self._download_to(url, temporary)
            except DownloadCancelled:
                _remove(temporary)
                outcome.error = "cancelled"
                return outcome
            except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
                _remove(temporary)
                errors.append(f"{_host(url)}: {exc}")
                continue

            if not self._verify(temporary, pack_file):
                _remove(temporary)
                errors.append(f"{_host(url)}: checksum mismatch")
                continue

            os.replace(temporary, target)
            outcome.ok = True
            outcome.size = size
            self._store_in_cache(target, pack_file)
            return outcome

        outcome.error = "; ".join(errors) or "download failed"
        return outcome

    def _store_in_cache(self, source: str, pack_file) -> None:
        cached = self._cache_path(pack_file)
        try:
            os.makedirs(os.path.dirname(cached), exist_ok=True)
            shutil.copy2(source, cached)
        except OSError:
            pass  # a broken cache must never fail a build

    def fetch_all(self, pack_files, destination_root: str, on_done=None) -> list[DownloadOutcome]:
        """Download every entry concurrently.

        `on_done(index, total, outcome)` is called once per finished file, from
        a worker thread, so keep it cheap and thread-safe.
        """
        entries = list(pack_files)
        results: list[DownloadOutcome] = []
        if not entries:
            return results

        total = len(entries)
        done = 0
        lock = threading.Lock()

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = {pool.submit(self.fetch_one, entry, destination_root): entry for entry in entries}
            for future in as_completed(futures):
                entry = futures[future]
                try:
                    outcome = future.result()
                except Exception as exc:  # never let one bad file kill the batch
                    outcome = DownloadOutcome(path=entry.path, error=str(exc))
                results.append(outcome)
                with lock:
                    done += 1
                    current = done
                if on_done is not None:
                    on_done(current, total, outcome)

        return results


def _host(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).hostname or url
    except ValueError:
        return url


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
