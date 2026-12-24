"""
Tawa dan sorak di seluruh video ikut memilih klip (24 Desember 2026).

Dua bagian: pendengaran per potongan dari WAV tersimpan
(peristiwa_suara.skor_wav), dan komponen reaksi di pemilih klip
(heuristics._skor_reaksi / generate_candidates(reaksi=...)).
"""

import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from app.services import heuristics as H
from app.services import peristiwa_suara as ps


def kal(teks_list, durasi=4.0):
    out, t, w = [], 0.0, 0
    for teks in teks_list:
        n = len(teks.split())
        out.append({"s": t, "e": t + durasi - 0.2, "text": teks, "wi": (w, w + n)})
        t += durasi
        w += n
    return out


class SkorReaksi(unittest.TestCase):
    def test_tanpa_reaksi_nol(self):
        self.assertEqual(H._skor_reaksi([], 0, 30), (0.0, []))

    def test_tawa_di_dalam_dan_di_akhir(self):
        waktu = H._waktu_reaksi([{"t": 12.0, "jenis": "tawa"}, {"t": 29.0, "jenis": "tawa"}])
        nilai, alasan = H._skor_reaksi(waktu, 0.0, 30.0)
        self.assertIn("reaksi_penonton", alasan)
        self.assertIn("akhir_tawa", alasan)
        self.assertGreater(nilai, 0.8)

    def test_tawa_di_detik_pertama_milik_lelucon_sebelumnya(self):
        waktu = H._waktu_reaksi([{"t": 10.5, "jenis": "tawa"}])
        self.assertEqual(H._skor_reaksi(waktu, 10.0, 40.0), (0.0, []))

    def test_teriak_lebih_lemah_dan_bukan_akhir_tawa(self):
        waktu = H._waktu_reaksi([{"t": 28.0, "jenis": "teriak"}])
        nilai, alasan = H._skor_reaksi(waktu, 0.0, 30.0)
        self.assertNotIn("akhir_tawa", alasan)
        self.assertLess(nilai, 0.2)

    def test_jenis_tak_dikenal_diabaikan(self):
        self.assertEqual(H._waktu_reaksi([{"t": 3, "jenis": "musik"}, {"jenis": "tawa"}]), [])


class PilihKlip(unittest.TestCase):
    ISI = ["kenapa harga rumah naik terus padahal gaji tetap",
           "karena bunga bank turun dan orang berutang",
           "akhirnya semua orang berebut aset yang sama",
           "itulah gelembung yang saya lihat dulu"] * 6

    def test_tanpa_reaksi_skor_tidak_berubah(self):
        a = H.generate_candidates(kal(self.ISI), [], duration=96.0, max_out=10, dur_min=10, dur_max=30)
        b = H.generate_candidates(kal(self.ISI), [], duration=96.0, max_out=10, dur_min=10, dur_max=30,
                                  reaksi=None)
        self.assertEqual([(c.start, c.score) for c in a], [(c.start, c.score) for c in b])
        self.assertTrue(all("reaksi" not in c.breakdown for c in a))

    def test_bagian_bertawa_naik_peringkat(self):
        tanpa = H.generate_candidates(kal(self.ISI), [], duration=96.0, max_out=10, dur_min=10, dur_max=30)
        tawa = [{"t": 70.0, "jenis": "tawa"}, {"t": 79.0, "jenis": "tawa"}]
        dengan = H.generate_candidates(kal(self.ISI), [], duration=96.0, max_out=10, dur_min=10,
                                       dur_max=30, reaksi=tawa)
        kena = [c for c in dengan if c.start <= 70.0 <= c.end]
        self.assertTrue(kena)
        self.assertTrue(any("reaksi_penonton" in c.reason_keys for c in kena))
        terbaik_tanpa = max(tanpa, key=lambda c: c.score)
        terbaik_dengan = max(dengan, key=lambda c: c.score)
        self.assertTrue(terbaik_dengan.start <= 70.0 <= terbaik_dengan.end
                        or terbaik_dengan.score >= terbaik_tanpa.score * 0.88)
        self.assertTrue(all(0.0 <= c.score <= 1.0 for c in dengan))


class SesiPalsu:
    """YAMNet palsu: satu bingkai per 0,48 dtk, tawa tinggi di detik ke-90."""

    def __init__(self):
        self.panjang = []

    def run(self, _keluaran, masukan):
        x = masukan["waveform"]
        self.panjang.append(len(x))
        n = (len(x) - ps.SAMPEL_JENDELA) // ps.SAMPEL_LANGKAH + 1
        sk = np.full((n, 521), 1e-5, dtype=np.float32)
        return [sk]


class SkorWav(unittest.TestCase):
    def tulis_wav(self, detik):
        d = tempfile.mkdtemp()
        p = Path(d) / "a.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(np.zeros(int(16000 * detik), dtype="<i2").tobytes())
        return p

    def test_bingkai_menyambung_di_perbatasan_potongan(self):
        wav = self.tulis_wav(150.0)
        sesi = SesiPalsu()
        with mock.patch.object(ps, "_dapatkan_sesi", return_value=sesi):
            hasil = ps.skor_wav(wav)
        # Satu bingkai per 0,48 dtk untuk seluruh berkas, tanpa celah: sama
        # dengan jumlah bingkai bila seluruh audio dimasukkan sekaligus.
        utuh = (int(16000 * 150.0) - ps.SAMPEL_JENDELA) // ps.SAMPEL_LANGKAH + 1
        self.assertEqual(len(hasil["tawa"]), utuh)
        self.assertGreater(len(sesi.panjang), 1)
        self.assertTrue(all(n <= ps.POTONGAN_LANGKAH * ps.SAMPEL_LANGKAH + ps.SAMPEL_JENDELA
                            for n in sesi.panjang))

    def test_model_tidak_ada(self):
        with mock.patch.object(ps, "_dapatkan_sesi", return_value=None):
            self.assertIsNone(ps.skor_wav(self.tulis_wav(5)))
            self.assertEqual(ps.peristiwa_video(self.tulis_wav(5)), [])

    def test_bisa_dibatalkan(self):
        with mock.patch.object(ps, "_dapatkan_sesi", return_value=SesiPalsu()):
            self.assertIsNone(ps.skor_wav(self.tulis_wav(130), should_cancel=lambda: True))


if __name__ == "__main__":
    unittest.main()
