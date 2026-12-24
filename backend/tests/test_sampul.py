"""Sampul klip dari momen terkuat (services/sampul.py)."""

import asyncio
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.services import sampul


def bingkai(t, tajam=100.0, terang=120.0, kontras=50.0, beda=2.0, **lain):
    return {"t": t, "tajam": tajam, "terang": terang, "kontras": kontras, "beda": beda, **lain}


class NilaiSampel(unittest.TestCase):
    def test_wajah_mengalahkan_bingkai_kosong(self):
        sampel = [bingkai(t / 4) for t in range(40)]
        sampel[20] = bingkai(5.0, wajah=0.3, wajah_y=0.35)
        terbaik = sampul.pilih(sampul.nilai_sampel(sampel, durasi=10.0), 10.0, 1)[0]
        self.assertEqual(terbaik["t"], 5.0)
        self.assertIn("wajah", terbaik["alasan"])
        self.assertEqual(terbaik["wajah_y"], 0.35)

    def test_tepi_klip_tidak_diusulkan(self):
        sampel = [bingkai(0.25, wajah=0.4), bingkai(9.75, wajah=0.4), bingkai(5.0)]
        ts = [c["t"] for c in sampul.nilai_sampel(sampel, durasi=10.0)]
        self.assertEqual(ts, [5.0])

    def test_tawa_dan_suara_menambah(self):
        sampel = [bingkai(t / 4) for t in range(40)]
        energi = [-30.0] * 200
        for i in range(140, 150):                 # 7,0-7,5 dtk keras
            energi[i] = -6.0
        peristiwa = [{"jenis": "tawa", "mulai": 6.8, "akhir": 7.6}]
        terbaik = sampul.pilih(sampul.nilai_sampel(sampel, durasi=10.0, energi=energi,
                                                   peristiwa=peristiwa), 10.0, 1)[0]
        self.assertTrue(6.5 <= terbaik["t"] <= 8.0)
        self.assertIn("tawa", terbaik["alasan"])
        self.assertIn("suara", terbaik["alasan"])

    def test_subtitle_tergambar_mengurangi(self):
        sampel = [bingkai(3.0), bingkai(6.0)]
        subs = [{"start": 2.5, "end": 3.5, "text": "halo"}]
        dinilai = {c["t"]: c for c in sampul.nilai_sampel(sampel, durasi=10.0, subtitles=subs)}
        self.assertGreater(dinilai[6.0]["skor"], dinilai[3.0]["skor"])
        self.assertIn("bersih", dinilai[6.0]["alasan"])
        self.assertNotIn("bersih", dinilai[3.0]["alasan"])

    def test_perpindahan_adegan_didenda(self):
        sampel = [bingkai(t / 4) for t in range(40)]
        sampel[24] = bingkai(6.0, beda=60.0)      # bingkai sesudah potongan
        dinilai = {c["t"]: c for c in sampul.nilai_sampel(sampel, durasi=10.0)}
        self.assertLess(dinilai[6.0]["skor"], dinilai[5.0]["skor"] * 0.5)
        # Bingkai sebelum potongan juga ikut: ia berbagi lompatan dengan sesudahnya.
        self.assertLess(dinilai[5.75]["skor"], dinilai[5.0]["skor"] * 0.5)

    def test_masa_hook_didenda(self):
        sampel = [bingkai(2.0), bingkai(6.0)]
        dinilai = {c["t"]: c for c in sampul.nilai_sampel(sampel, durasi=10.0, ada_hook=True)}
        self.assertLess(dinilai[2.0]["skor"], dinilai[6.0]["skor"])

    def test_kosong(self):
        self.assertEqual(sampul.nilai_sampel([], durasi=10.0), [])


class Pilih(unittest.TestCase):
    def test_usulan_saling_berjauhan(self):
        dinilai = [{"t": t / 4, "skor": 1.0 - abs(t / 4 - 15) / 30, "alasan": []}
                   for t in range(4, 116)]
        usulan = sampul.pilih(dinilai, 30.0)
        self.assertEqual(len(usulan), 3)
        ts = sorted(u["t"] for u in usulan)
        self.assertTrue(all(b - a >= 3.6 for a, b in zip(ts, ts[1:])))
        self.assertEqual(usulan[0]["t"], 15.0)


class Teks(unittest.TestCase):
    def test_urutan_sumber(self):
        meta = {"hook_text": "Ternyata rugi besar", "title": "Judul klip"}
        self.assertEqual(sampul.teks_sampul(meta), "Ternyata rugi besar")
        self.assertEqual(sampul.teks_sampul({"title": "Judul klip"}), "Judul klip")
        self.assertEqual(sampul.teks_sampul(meta, "Teks saya"), "Teks saya")
        self.assertEqual(sampul.teks_sampul(meta, ""), "")

    def test_dipendekkan_tanpa_elipsis_dan_tagar(self):
        teks = sampul.teks_sampul({"title": "satu dua tiga empat lima enam tujuh delapan #shorts"})
        self.assertEqual(teks, "satu dua tiga empat lima enam tujuh")

    def test_kata_sorot(self):
        self.assertEqual(sampul.kata_sorot("ternyata dia rugi 10 juta"), [3, 4])
        self.assertEqual(sampul.kata_sorot("halo"), [])
        self.assertEqual(sampul.kata_sorot("ini cara yang paling mudah"), [4])

    def test_letak_menjauhi_wajah(self):
        self.assertEqual(sampul.letak_teks(0.3), "bawah")
        self.assertEqual(sampul.letak_teks(0.7), "atas")
        self.assertEqual(sampul.letak_teks(None), "atas")

    def test_ass_menyorot_dan_meloloskan(self):
        ass = sampul.susun_ass("rugi 10 juta {x}", 1080, 1920, "bawah")
        self.assertIn("Style: Sampul,Anton,138,", ass)
        self.assertIn(",2,75,75,384,1", ass)            # rata bawah, di atas bilah Shorts
        self.assertIn("\\c&H0000D4FF&", ass)            # kata penting kuning
        self.assertNotIn("{X}", ass)                    # kurung kurawal diloloskan


def buat_klip(d: Path, detik: int = 12) -> Path:
    klip = d / "klip.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size=360x640:rate=25:duration={detik}",
                    "-f", "lavfi", "-i",
                    f"sine=f=330:d={detik},volume='if(between(t,7,7.6),1.0,0.05)':eval=frame",
                    "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    str(klip)], check=True)
    return klip


@unittest.skipUnless(shutil.which("ffmpeg"), "butuh ffmpeg")
class UjungKeUjung(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.klip = buat_klip(self.d)
        self.klip.with_suffix(".json").write_text(json.dumps(
            {"duration": 12.0, "hook_text": "Ternyata rugi 10 juta"}), encoding="utf-8")
        self.tambal = [
            mock.patch("app.services.peristiwa_suara.skor_klip", return_value=None),
            mock.patch("app.services.paths.safe_media_path", return_value=self.klip),
        ]
        for p in self.tambal:
            p.start()
            self.addCleanup(p.stop)

    def test_usulan_pilih_dan_buang(self):
        from app.routers import clips

        hasil = asyncio.run(clips.clip_sampul(clips.SampulRequest(clip_name="klip.mp4")))
        self.assertEqual(hasil["teks"], "Ternyata rugi 10 juta")
        self.assertEqual(len(hasil["usulan"]), 3)
        self.assertIsNone(hasil["terpilih"])
        # Lonjakan suara di detik 7 jadi usulan teratas.
        self.assertTrue(6.5 <= hasil["usulan"][0]["t"] <= 8.0)
        for u in hasil["usulan"]:
            berkas = self.d / u["berkas"]
            self.assertTrue(berkas.is_file())
            self.assertEqual(berkas.read_bytes()[:2], b"\xff\xd8")     # JPG
            self.assertIn("/api/media/", u["url"])

        # Ganti teks: bingkai yang sama, tanpa menilai ulang.
        with mock.patch.object(sampul, "cari_momen", side_effect=AssertionError("dinilai ulang")):
            ulang = asyncio.run(clips.clip_sampul(clips.SampulRequest(
                clip_name="klip.mp4", teks="Teks baru",
                waktu=[clips.MomenSampulModel(**{k: u[k] for k in ("t", "wajah_y", "alasan")})
                       for u in hasil["usulan"]])))
        self.assertEqual(ulang["teks"], "Teks baru")
        self.assertEqual([u["t"] for u in ulang["usulan"]], [u["t"] for u in hasil["usulan"]])

        pilihan = asyncio.run(clips.clip_sampul_pilih(clips.PilihSampulRequest(
            clip_name="klip.mp4", n=2)))
        self.assertEqual(pilihan["terpilih"], "klip.sampul.jpg")
        self.assertTrue((self.d / "klip.sampul.jpg").is_file())
        self.assertEqual(list(self.d.glob("klip.sampul-*.jpg")), [])
        meta = json.loads(self.klip.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(meta["sampul"]["berkas"], "klip.sampul.jpg")
        self.assertEqual(meta["hook_text"], "Ternyata rugi 10 juta")    # isi lama tetap

        dibuang = asyncio.run(clips.clip_sampul_pilih(clips.PilihSampulRequest(
            clip_name="klip.mp4", n=0)))
        self.assertIsNone(dibuang["terpilih"])
        self.assertFalse((self.d / "klip.sampul.jpg").exists())
        meta = json.loads(self.klip.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertNotIn("sampul", meta)

    def test_hapus_klip_ikut_membuang_sampul(self):
        from app.routers import clips

        (self.d / "klip.sampul.jpg").write_bytes(b"x")
        (self.d / "klip.sampul-1.jpg").write_bytes(b"x")
        clips._buang_berkas(self.klip)
        self.assertEqual(sorted(p.name for p in self.d.iterdir()), [])

    def test_daftar_klip_menyebut_sampul(self):
        from app.services import render

        render._DAFTAR_KLIP = None
        (self.d / "klip.sampul.jpg").write_bytes(b"x")
        daftar = render.list_local_clips(self.d)
        render._DAFTAR_KLIP = None
        self.assertEqual(daftar[0]["sampul"], "klip.sampul.jpg")


if __name__ == "__main__":
    unittest.main()
