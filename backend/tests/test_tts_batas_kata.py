"""Suara Microsoft menyimpan batas kata di samping WAV-nya (subtitle narasi Montase)."""

import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from app.services import tts


class Communicate:
    def __init__(self, text, voice, **kw):
        self.kw = kw

    async def stream(self):
        yield {"type": "WordBoundary", "offset": 1_000_000, "duration": 2_000_000, "text": "Halo"}
        yield {"type": "audio", "data": b"mp3"}
        yield {"type": "WordBoundary", "offset": 4_000_000, "duration": 3_000_000, "text": "semua"}


class BatasKata(unittest.TestCase):
    def test_batas_kata_ditulis_dan_mp3_diubah_wav(self):
        dipakai = {}

        def palsu_ffmpeg(args, **kw):
            dipakai["args"] = args
            import wave
            with wave.open(args[-1], "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(22050)
                w.writeframes(b"\x00\x00" * 22050)
            return subprocess.CompletedProcess(args, 0)

        modul = types.SimpleNamespace(Communicate=Communicate)
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.dict(sys.modules, {"edge_tts": modul}), \
             mock.patch("subprocess.run", side_effect=palsu_ffmpeg):
            keluar = Path(d) / "narasi_x.wav"
            detik = tts._synthesize_edge("Halo semua", keluar, "id-ID-GadisNeural", 1.0)
            kata = json.loads(keluar.with_suffix(".kata.json").read_text())
            self.assertFalse(keluar.with_suffix(".mp3").exists())
        self.assertAlmostEqual(detik, 1.0)
        self.assertEqual(kata, [{"w": "Halo", "s": 0.1, "e": 0.3}, {"w": "semua", "s": 0.4, "e": 0.7}])


if __name__ == "__main__":
    unittest.main()
