"""
Waktu kata dirapikan terhadap suaranya (services/selaras_waktu.py).

Dua kesalahan yang diperbaiki, keduanya dari caption otomatis YouTube:
kata terakhir sebelum jeda menempati seluruh jedanya, dan kata pertama sesudah
jeda mulai di dalam hening. Kata yang jatuh di atas suara tidak disentuh.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.services import selaras_waktu as sw

L = sw.LANGKAH


def topeng_dari(rentang_bunyi, durasi):
    """Topeng buatan: True di dalam rentang bunyi (detik)."""
    n = int(round(durasi / L))
    t = [False] * n
    for a, b in rentang_bunyi:
        for i in range(int(round(a / L)), min(n, int(round(b / L)))):
            t[i] = True
    return t


def w(teks, s, e):
    return {"w": teks, "s": s, "e": e}


class Rapikan(unittest.TestCase):
    # Bunyi: "halo" 0,5-0,9, "semua" 1,0-1,5, jeda 1,5-3,0, "hari" 3,0-3,4.
    TOPENG = topeng_dari([(0.5, 0.9), (1.0, 1.5), (3.0, 3.4)], 4.0)

    def test_ujung_sebelum_jeda_dipotong(self):
        # Gaya YouTube: "semua" berakhir tepat saat "hari" mulai, menutup jeda.
        kata = [w("halo", 0.5, 1.0), w("semua", 1.0, 3.0), w("hari", 3.0, 3.4)]
        hasil, ringkas = sw.rapikan(kata, self.TOPENG)
        self.assertAlmostEqual(hasil[1]["e"], 1.5 + sw.EKOR, places=2)
        self.assertEqual(hasil[1]["s"], 1.0)
        self.assertEqual(ringkas["ujung_dipotong"], 1)
        # Yang sudah di atas suara tidak berubah, dan tetap objek yang sama.
        self.assertIs(hasil[0], kata[0])
        self.assertIs(hasil[2], kata[2])

    def test_awal_di_dalam_hening_digeser_maju(self):
        kata = [w("halo", 0.5, 0.9), w("hari", 2.8, 3.4)]
        hasil, ringkas = sw.rapikan(kata, self.TOPENG)
        self.assertAlmostEqual(hasil[1]["s"], 3.0, places=2)
        self.assertEqual(ringkas["awal_digeser"], 1)

    def test_geser_terlalu_jauh_dibiarkan(self):
        # Awal di 1,6 dan bunyi baru datang di 3,0: 1,4 dtk lebih dari GESER_MAKS.
        kata = [w("hari", 1.6, 3.4)]
        hasil, _ = sw.rapikan(kata, self.TOPENG)
        self.assertEqual(hasil[0]["s"], 1.6)

    def test_letupan_di_tengah_kata_tidak_memotong(self):
        # Hening 0,1 dtk di tengah kata panjang (konsonan letup) bukan jeda.
        topeng = topeng_dari([(0.0, 0.4), (0.5, 1.0)], 1.5)
        kata = [w("panjangnya", 0.0, 1.0)]
        hasil, ringkas = sw.rapikan(kata, topeng)
        self.assertEqual(hasil[0]["e"], 1.0)
        self.assertEqual(ringkas["ujung_dipotong"], 0)

    def test_tidak_pernah_lebih_pendek_dari_minimum(self):
        topeng = topeng_dari([(1.0, 1.06)], 3.0)
        kata = [w("eh", 1.0, 2.5)]
        hasil, _ = sw.rapikan(kata, topeng)
        self.assertGreaterEqual(hasil[0]["e"] - hasil[0]["s"], sw.KATA_MIN - 1e-6)

    def test_tanpa_topeng_kata_kembali_utuh(self):
        kata = [w("halo", 0.5, 1.0)]
        hasil, ringkas = sw.rapikan(kata, None)
        self.assertEqual(hasil, kata)
        self.assertEqual(ringkas["ujung_dipotong"], 0)

    def test_jumlah_dan_urutan_tetap(self):
        kata = [w(str(i), i * 0.3, i * 0.3 + 0.25) for i in range(12)]
        hasil, _ = sw.rapikan(kata, self.TOPENG)
        self.assertEqual([k["w"] for k in hasil], [k["w"] for k in kata])

    def test_kunci_lain_ikut(self):
        kata = [{"w": "semua", "s": 1.0, "e": 3.0, "sp": 1, "p": 0.9}]
        hasil, _ = sw.rapikan(kata, self.TOPENG)
        self.assertEqual(hasil[0]["sp"], 1)
        self.assertEqual(hasil[0]["p"], 0.9)


class Topeng(unittest.TestCase):
    def test_rentang_dinamik_kecil_tidak_dipercaya(self):
        # Musik terus-menerus: tidak ada hening yang bisa dipakai.
        self.assertIsNone(sw.topeng_bicara([-20.0, -19.0, -21.0] * 500))

    def test_hening_dan_bunyi_terpisah(self):
        db = [-70.0] * 100 + [-18.0] * 100 + [-70.0] * 100
        t = sw.topeng_bicara(db)
        self.assertIsNotNone(t)
        self.assertFalse(t[50])
        self.assertTrue(t[150])
        self.assertFalse(t[250])

    def test_lubang_pendek_ditutup(self):
        db = [-70.0] * 50 + [-18.0] * 40 + [-70.0] * 3 + [-18.0] * 40 + [-70.0] * 50
        t = sw.topeng_bicara(db)
        self.assertTrue(all(t[50:133]))


@unittest.skipUnless(shutil.which("ffmpeg"), "butuh ffmpeg")
class DariWavSungguhan(unittest.TestCase):
    """Ujung ke ujung dengan WAV buatan ffmpeg: bunyi, hening, bunyi."""

    def test_jeda_ditemukan_di_wav(self):
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "a.wav"
            # 1 dtk nada, 1,5 dtk hening, 1 dtk nada.
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "sine=frequency=300:duration=1",
                 "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=1.5",
                 "-f", "lavfi", "-i", "sine=frequency=300:duration=1",
                 "-filter_complex", "[0][1][2]concat=n=3:v=0:a=1,aresample=16000",
                 "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
                check=True)
            kata = [w("satu", 0.2, 2.5), w("dua", 2.3, 3.4)]
            hasil = sw.rapikan_dari_wav(kata, wav)
        self.assertLess(hasil[0]["e"], 1.2)          # ujung dipotong ke ~1,0
        self.assertGreater(hasil[0]["e"], 0.95)
        self.assertGreater(hasil[1]["s"], 2.45)      # awal digeser ke ~2,5
        self.assertLess(hasil[1]["s"], 2.6)

    def test_wav_tidak_ada_tidak_menjatuhkan(self):
        kata = [w("satu", 0.0, 1.0)]
        self.assertEqual(sw.rapikan_dari_wav(kata, "/tidak/ada.wav"), kata)


if __name__ == "__main__":
    unittest.main()
