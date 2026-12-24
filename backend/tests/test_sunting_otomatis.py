"""Sunting otomatis sekali klik (services/sunting_otomatis.py)."""

import unittest

from app.services import efek_otomatis as eo
from app.services import sunting_otomatis as so


def efek(i, peran):
    return {"id": f"{i:016x}", "nama": f"efek {i}", "jenis": "audio", "durasi": 1.0,
            "kategori": "efek", "peran": peran}


PUSTAKA = eo.pustaka_per_peran([efek(1, "transisi"), efek(2, "penekanan"), efek(3, "tawa")])


class Rangkai(unittest.TestCase):
    def test_semua_usulan_bersatu(self):
        teaser = {"start": 108.0, "end": 111.0, "teks": "Ternyata rugi", "hook_text": "TERNYATA RUGI"}
        subs = [{"start": 5.0, "end": 6.0, "text": "rugi 10 juta",
                 "words": [{"w": "10", "s": 12.0, "e": 12.3, "tekan": True}]}]
        hasil = so.rangkai(segments=[{"start": 108, "end": 111}, {"start": 100, "end": 130}],
                           teaser=teaser, subtitles=subs, punch=[{"t": 20.0, "dur": 1, "skala": 1.15}],
                           peristiwa=[{"t": 26.0, "jenis": "tawa"}], pustaka=PUSTAKA, durasi=33.0)
        self.assertEqual(hasil["geser"], 3.0)
        self.assertEqual(hasil["hook_text"], "TERNYATA RUGI")
        self.assertEqual(hasil["ringkasan"], {"teaser": True, "punch_in": 1,
                                              "efek": len(hasil["media_layers"]), "kata_penting": 1})
        self.assertTrue(hasil["media_layers"])
        self.assertTrue(all(l["asal"] == "otomatis" for l in hasil["media_layers"]))

    def test_tanpa_teaser_tidak_digeser(self):
        hasil = so.rangkai(segments=[{"start": 0, "end": 30}], teaser=None, subtitles=[],
                           punch=[], peristiwa=[], pustaka=eo.pustaka_per_peran([]), durasi=30.0)
        self.assertEqual(hasil["geser"], 0.0)
        self.assertEqual(hasil["hook_text"], "")
        self.assertEqual(hasil["media_layers"], [])


class Geser(unittest.TestCase):
    def test_menggeser_waktu(self):
        self.assertEqual(so.geser_waktu([{"t": 1.0, "mode": "x"}], 2.5), [{"t": 3.5, "mode": "x"}])

    def test_nol_tidak_mengubah(self):
        isi = [{"t": 1.0}]
        self.assertEqual(so.geser_waktu(isi, 0.0), isi)



import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock


@unittest.skipUnless(shutil.which("ffmpeg"), "butuh ffmpeg")
class UjungKeUjung(unittest.TestCase):
    """Endpoint dengan video buatan ffmpeg: urutan teaser -> subtitle -> punch -> efek."""

    def test_endpoint_menyusun_semua(self):
        from app.routers import clips
        from app.services import aset, peristiwa_suara

        d = Path(tempfile.mkdtemp())
        vid = d / "v.mp4"
        # 20 dtk: suara pelan dengan dua lonjakan keras (bahan punch-in).
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "color=c=gray:s=320x240:d=20",
                        "-f", "lavfi", "-i",
                        "sine=f=220:d=20,volume='if(between(t,8,8.6)+between(t,15,15.6),1.0,0.05)':eval=frame",
                        "-shortest", "-c:v", "libx264", "-c:a", "aac", str(vid)], check=True)

        def kata(teks, mulai):
            return [{"w": k, "s": round(mulai + i * 0.35, 3), "e": round(mulai + i * 0.35 + 0.3, 3)}
                    for i, k in enumerate(teks.split())]
        kata_video = (kata("Halo semua selamat datang.", 0.5) + kata("Hari ini kita ngobrol santai.", 3.5)
                      + kata("Ternyata dia rugi 10 juta sebulan!", 9.0) + kata("Gimana caranya bangkit?", 14.0))
        pustaka = [{"id": f"{1:016x}", "nama": "Whoosh", "jenis": "audio", "durasi": 1.0,
                    "kategori": "efek", "peran": "transisi"}]
        with mock.patch.object(clips, "_resolve_video_id", side_effect=lambda v: v), \
             mock.patch("app.services.paths.find_local_video", return_value=vid), \
             mock.patch("app.repos.transcripts.get_best", return_value={"words": kata_video}), \
             mock.patch.object(aset, "daftar", return_value=pustaka), \
             mock.patch.object(peristiwa_suara, "skor_klip", return_value=None):
            hasil = asyncio.run(clips.clip_sunting_otomatis(clips.SuntingOtomatisRequest(
                video_id="v", segments=[clips.SegmentModel(start=0.0, end=20.0)])))
        self.assertTrue(hasil["teaser"])
        self.assertEqual(len(hasil["segments"]), 2)
        self.assertGreater(hasil["duration"], 20.0)
        self.assertTrue(hasil["subtitles"])
        self.assertTrue(all(p["asal"] == "otomatis" for p in hasil["punch_in"]))
        self.assertTrue(hasil["hook_text"].startswith("TERNYATA"))
        self.assertTrue(any(l["aset"] == f"{1:016x}" for l in hasil["media_layers"]))


if __name__ == "__main__":
    unittest.main()
