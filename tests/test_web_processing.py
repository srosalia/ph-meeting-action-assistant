"""Run after building web/. Real Next routes, CLI and SQLite, with offline speech and model doubles."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def install_doubles(folder):
    # Simulate the external SDKs in Python subprocesses only. Never load a real API key.
    (folder / "numpy.py").write_text("")  # No gap recovery for a fixed language.
    (folder / "faster_whisper.py").write_text("""
from pathlib import Path
from types import SimpleNamespace

class WhisperModel:
    def __init__(self, *args, **kwargs):
        pass

    def transcribe(self, *args, **kwargs):
        if Path(__file__).with_name("interrupt").exists():
            raise RuntimeError("synthetic interruption")
        words = ["The Procurement Division will submit the report by Friday.",
                 "Director Santos agreed to circulate the updated inspection checklist next week."]
        segments = [SimpleNamespace(text=text, start=i*3, end=i*3+2) for i, text in enumerate(words)]
        return segments, SimpleNamespace(duration=8, language="en", language_probability=1.0)
""")
    (folder / "openai.py").write_text("""
from pathlib import Path

class OpenAI:
    def __init__(self, **kwargs):
        Path(__file__).with_name("remote-call").touch()
        raise AssertionError("unexpected OpenAI client")
""")


@contextmanager
def server(folder, mode):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, EXTRACTOR_MODE=mode, OPENAI_API_KEY="fake-key",
               PYTHON_BIN=sys.executable, PYTHONPATH=str(folder), LOCAL_DATA_DIR=str(folder / "data"),
               WHISPER_LANGUAGE="en", NEXT_TELEMETRY_DISABLED="1")
    proc = subprocess.Popen([str(WEB / "node_modules/.bin/next"), "start", "-H", "127.0.0.1",
                             "-p", str(port)], cwd=WEB, env=env)
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("Next.js failed to start")
            try:
                with urllib.request.urlopen(base, timeout=2):
                    break
            except urllib.error.URLError:
                time.sleep(0.1)
        else:
            raise TimeoutError("Next.js did not start")
        yield base
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def upload(base):
    body = (b'--sample\r\nContent-Disposition: form-data; name="file"; filename="synthetic.wav"\r\n'
            b'Content-Type: audio/wav\r\n\r\nsynthetic\r\n--sample--\r\n')
    req = urllib.request.Request(base + "/api/meetings", data=body,
                                 headers={"Content-Type": "multipart/form-data; boundary=sample"})
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)["meeting"]["id"]


def wait_for_result(url):
    for _ in range(60):
        with urllib.request.urlopen(url, timeout=5) as response:
            result = json.load(response)
        if result["meeting"]["status"] in ("ready", "failed"):
            return result
        time.sleep(0.15)
    raise TimeoutError("meeting did not finish")


class WebProcessingTest(unittest.TestCase):
    def test_upload_and_retry_never_inherit_remote_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            install_doubles(folder)
            marker = folder / "remote-call"
            with server(folder, "local") as base:
                local = wait_for_result(base + "/api/meetings/" + upload(base))
                self.assertEqual(local["meeting"]["status"], "ready")
                self.assertFalse(marker.exists())
                (folder / "interrupt").touch()
                mid = upload(base)
                failed = wait_for_result(base + "/api/meetings/" + mid)
                self.assertIn("synthetic interruption", failed["meeting"]["error_message"])
                (folder / "interrupt").unlink()

            with server(folder, "openai") as base:
                url = base + "/api/meetings/" + mid
                with urllib.request.urlopen(url + "/retry", data=b"", timeout=5) as response:
                    self.assertEqual(response.status, 202)
                retried = wait_for_result(url)
                fresh = wait_for_result(base + "/api/meetings/" + upload(base))
                self.assertFalse(marker.exists(), "Web job contacted the fake OpenAI client")
                self.assertEqual(retried["meeting"]["attempt_count"], 2)
                for result in (retried, fresh):
                    self.assertEqual(result["meeting"]["status"], "ready")
                    self.assertTrue(result["action_items"])
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(url + "/retry", data=b"", timeout=5)
                self.assertEqual(error.exception.code, 409)


if __name__ == "__main__":
    unittest.main()
