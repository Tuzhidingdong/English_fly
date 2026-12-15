"""Local browser recording console.

Serves one page on 127.0.0.1, records in the browser only after the user
clicks, and saves the submitted WAV into ``.speech-coach/recordings`` with a
sidecar JSON. Nothing is uploaded anywhere; the server is a tiny local helper.

Run::

    python -m speech_coach studio --reference reference.wav --text-file text.txt --level B2
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import CoachConfig

MAX_BODY = 30 * 1024 * 1024


class StudioState:
    def __init__(self, reference: Path, text: str, level: str, mode: str, cfg: CoachConfig):
        self.reference = reference
        self.text = text
        self.level = level
        self.mode = mode
        self.cfg = cfg
        self.material_hash = hashlib.sha256(
            (hashlib.sha256(text.strip().encode()).hexdigest()
             + hashlib.sha256(reference.read_bytes()).hexdigest()).encode()
        ).hexdigest()[:16]
        self.page = (Path(__file__).parent / "studio.html").read_text(encoding="utf-8")

    def info(self) -> dict:
        return {
            "title": "Speech Coach 录音操作台",
            "level": self.level,
            "mode": self.mode,
            "text": self.text,
            "reference_name": self.reference.name,
            "material_hash": self.material_hash,
        }


class Handler(BaseHTTPRequestHandler):
    state: StudioState

    def log_message(self, fmt: str, *args) -> None:  # keep the console readable
        print(f"[studio] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, self.state.page.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/info":
            self._send(200, json.dumps(self.state.info(), ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")
        elif path == "/reference.wav":
            if not self.state.reference.exists():
                self._send(404, b"reference missing", "text/plain")
                return
            self._send(200, self.state.reference.read_bytes(), "audio/wav")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/submit":
            self._send(404, b"not found", "text/plain")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._send(413, b"invalid body size", "text/plain")
            return
        body = self.rfile.read(length)
        if not (body[:4] == b"RIFF" and body[8:12] == b"WAVE"):
            self._send(400, json.dumps({"error": "not a WAV file"}).encode(), "application/json")
            return
        q = parse_qs(parsed.query)
        mode = (q.get("mode") or [self.state.mode])[0]
        level = (q.get("level") or [self.state.level])[0]
        mode = mode if mode in ("shadowing", "imitation", "free") else "shadowing"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        out_dir = self.state.cfg.recordings_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        wav_path = out_dir / f"studio-{mode}-{stamp}.wav"
        wav_path.write_bytes(body)
        meta = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "audio": str(wav_path),
            "mode": mode,
            "level": level,
            "material_hash": self.state.material_hash,
            "reference_audio": str(self.state.reference),
            "reference_text": self.state.text,
            "source": "studio-browser",
            "bytes": len(body),
        }
        wav_path.with_suffix(".json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        payload = json.dumps({"ok": True, "path": str(wav_path),
                              "material_hash": self.state.material_hash}, ensure_ascii=False)
        self._send(200, payload.encode("utf-8"), "application/json; charset=utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="speech_coach studio", description="Local recording console")
    p.add_argument("--reference", required=True)
    p.add_argument("--text-file", required=True)
    p.add_argument("--mode", choices=["shadowing", "imitation", "free"], default="shadowing")
    p.add_argument("--level", default="B2")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args(argv)

    ref = Path(args.reference).resolve()
    if not ref.exists():
        raise SystemExit(f"reference audio not found: {ref}")
    text = Path(args.text_file).read_text(encoding="utf-8").strip()
    cfg = CoachConfig.load()
    cfg.ensure_dirs()
    Handler.state = StudioState(ref, text, args.level, args.mode, cfg)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"[studio] http://127.0.0.1:{args.port}/  reference={ref.name}  level={args.level}  mode={args.mode}",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
