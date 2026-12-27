"""Runs ``audio.cpp``, the separate program that holds the Fish model.

It is kept out of this project's Python environment: a compiled server,
started on first use, spoken to over localhost and stopped at exit.
"""

import atexit
import io
import json
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import numpy as np
import soundfile

SERVER = "audiocpp_server"
_STARTUP_SECONDS = 60
_REQUEST_SECONDS = 600

# Found by trial on an 8 GB card, where the model only fits with its experts
# in RAM and the codec working in pieces. The full
# model ran out with 32 experts of each layer kept on the card, and with 16
# when a video player had some of it.
_SESSION = {
    "moe_disk_experts": True,
    "moe_pin_experts": True,
    "moe_cpu_expert_layers": 0,
    "moe_expert_cache_size": 12,
    "fish_drama3.context_length": 3072,
    "fish_drama3.codec_window_frames": 32,
    "fish_drama3.codec_encoder_chunk_samples": 65536,
}


class RunnerError(RuntimeError):
    """The speech runner is missing, won't start, or refused a request."""


class Runner:
    def __init__(
        self, server: Path | None, model: Path, log: Callable[[str], None] = lambda message: None
    ) -> None:
        found = str(server) if server else shutil.which(SERVER)
        if not found or not Path(found).is_file():
            raise RunnerError(
                f"{server or SERVER} not found; build audio.cpp and set audiocpp_server "
                "under [lecturer] in lecturer.conf"
            )
        if not model.is_file():
            raise RunnerError(f"no Fish model at {model}; set fish_model in lecturer.conf")
        self._server, self._model, self._log = found, model, log
        self._process: subprocess.Popen | None = None
        self._home: tempfile.TemporaryDirectory | None = None
        self._url = ""

    def speak(self, text: str, options: dict[str, object], seed: int) -> tuple[np.ndarray, int]:
        """One passage as mono samples and their rate."""
        self._start()
        body = {"model": "fish", "input": text, "seed": seed, "options": options}
        request = urllib.request.Request(
            f"{self._url}/v1/audio/speech",
            json.dumps(body).encode(),
            {"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=_REQUEST_SECONDS) as response:
                wav = response.read()
        except urllib.error.HTTPError as error:
            raise RunnerError(f"audio.cpp: {error.read().decode(errors='replace')}") from error
        except OSError as error:
            raise RunnerError(f"audio.cpp stopped answering: {error}\n{self._tail()}") from error
        samples, rate = soundfile.read(io.BytesIO(wav), dtype="float32", always_2d=True)
        return samples.mean(axis=1), rate

    def _start(self) -> None:
        if self._process is not None and self._process.poll() is None:
            return
        self.close()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self._home = tempfile.TemporaryDirectory(prefix="lecturer-fish-")
        home = Path(self._home.name)
        config = {
            "host": "127.0.0.1",
            "port": port,
            "backend": "cuda",
            "threads": 8,
            "lazy_load": True,
            "models": [
                {
                    "id": "fish",
                    "family": "fish_drama3",
                    "path": str(self._model),
                    "task": "tts",
                    "mode": "offline",
                    "session_options": _SESSION,
                }
            ],
        }
        (home / "server.json").write_text(json.dumps(config))
        self._log("starting audio.cpp (the first passage waits for the model to load)")
        with (home / "server.log").open("w") as output:
            self._process = subprocess.Popen(
                [self._server, "--config", str(home / "server.json"), "--no-ui"],
                stdout=output,
                stderr=subprocess.STDOUT,
                cwd=home,
            )
        atexit.register(self.close)
        self._url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + _STARTUP_SECONDS
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"{self._url}/health", timeout=2):
                    return
            except OSError:
                time.sleep(0.2)
        tail = self._tail()
        self.close()
        raise RunnerError(f"audio.cpp didn't start:\n{tail}")

    def _tail(self) -> str:
        if self._home is None:
            return ""
        log = Path(self._home.name) / "server.log"
        return "\n".join(log.read_text(errors="replace").splitlines()[-8:]) if log.exists() else ""

    def close(self) -> None:
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._process = None
        if self._home is not None:
            self._home.cleanup()
            self._home = None
