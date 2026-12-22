"""
Teaser di awal klip (services/teaser.py): kalimat terkuat di dalam klip
diputar lebih dulu, sebagai satu segmen tambahan di depan.
"""

import re
import unittest

from app.services import teaser

POLA = [(re.compile(r"\bternyata\b", re.I), "hook_reveal")]


def kata(teks, mulai, per=0.35, jeda_akhir=True):
    keluar = []
    for i, k in enumerate(teks.split()):
        keluar.append({"w": k, "s": round(mulai + i * per, 3), "e": round(mulai + (i + 1) * per - 0.05, 3)})
    return keluar


# Klip 0-20 dtk sumber 100-120. Kalimat kuat di tengah (dtk klip 8).
KATA = (kata("Halo semua selamat datang di podcast.", 100.2)
        + kata("Hari ini kita ngobrol santai saja.", 103.5)
        + kata("Ternyata dia rugi 10 juta sebulan!", 108.0)
        + kata("Terus gimana caranya bangkit lagi.", 112.5))
SEG = [{"start": 100.0, "end": 120.0}]


class Kalimat(unittest.TestCase):
    def test_dipecah_pada_tanda_baca_dan_waktu_klip(self):
        k = teaser.kalimat_klip(KATA, SEG)
        self.assertEqual(len(k), 4)
        self.assertAlmostEqual(k[2]["t"], 8.0, places=2)

    def test_tidak_melintasi_segmen(self):
        seg = [{"start": 100.0, "end": 101.5}, {"start": 103.0, "end": 106.0}]
        for k in teaser.kalimat_klip(KATA, seg):
            self.assertTrue(k["e"] <= 101.5 + 0.01 or k["s"] >= 103.0 - 0.01)


class Cari(unittest.TestCase):
    def test_kalimat_terkuat_dipinjam(self):
        h = teaser.cari(KATA, SEG, pola=POLA)
        self.assertIsNotNone(h)
        self.assertTrue(h["teks"].startswith("Ternyata"))
        self.assertIn("hook_reveal", h["alasan"])
        self.assertIn("kata_penting", h["alasan"])
        # Segmen teaser di depan, klip aslinya utuh di belakang.
        self.assertEqual(h["segments"][1:], SEG)
        self.assertLess(h["segments"][0]["start"], 108.0)
        self.assertLessEqual(h["segments"][0]["end"] - h["segments"][0]["start"],
                             teaser.DURASI_MAKS + teaser.EMPUK_AWAL + teaser.EMPUK_AKHIR)

    def test_pembuka_tidak_dipinjam(self):
        k = kata("Ternyata dia rugi 10 juta!", 100.5) + kata("oke lanjut saja ya.", 106.0)
        self.assertIsNone(teaser.cari(k, SEG, pola=POLA))

    def test_tanpa_kalimat_kuat_tidak_ada_teaser(self):
        k = kata("Halo semua.", 100.2) + kata("Kita ngobrol santai saja hari ini.", 105.0)
        self.assertIsNone(teaser.cari(k, SEG, pola=POLA))

    def test_tawa_sesudahnya_menaikkan(self):
        k = kata("Halo semua.", 100.2) + kata("Gue kira itu kucing beneran.", 106.0)
        self.assertIsNone(teaser.cari(k, SEG, pola=POLA))
        tawa = [{"jenis": "tawa", "t": 8.2}]
        h = teaser.cari(k, SEG, pola=POLA, peristiwa=tawa)
        self.assertIsNotNone(h)
        self.assertIn("tawa_sesudah", h["alasan"])

    def test_penyambung_didenda(self):
        kal = {"teks": "Terus ternyata rugi", "kata": ["Terus", "ternyata", "rugi"],
               "s": 0, "e": 2, "t": 5}
        kal2 = {**kal, "teks": "Ternyata rugi", "kata": ["Ternyata", "rugi"]}
        self.assertLess(teaser.nilai(kal, pola=POLA)[0], teaser.nilai(kal2, pola=POLA)[0])

    def test_tidak_ditumpuk(self):
        h = teaser.cari(KATA, SEG, pola=POLA)
        self.assertTrue(teaser.sudah_ada(h["segments"]))
        self.assertIsNone(teaser.cari(KATA, h["segments"], pola=POLA))

    def test_dua_segmen_biasa_bukan_teaser(self):
        self.assertFalse(teaser.sudah_ada([{"start": 10, "end": 30}, {"start": 50, "end": 60}]))


class TeksHook(unittest.TestCase):
    def test_huruf_besar_dan_dipotong(self):
        self.assertEqual(teaser.teks_hook("ternyata dia rugi"), "TERNYATA DIA RUGI")
        self.assertTrue(teaser.teks_hook(" ".join(["kata"] * 12)).endswith("…"))



class HookDariKalimat(unittest.TestCase):
    def test_kalimat_terkuat_bukan_pembuka(self):
        kal = [{"text": "Jadi gini ya guys.", "s": 0, "e": 1.5},
               {"text": "Ternyata dia rugi 10 juta sebulan!", "s": 6, "e": 8}]
        self.assertEqual(teaser.hook_dari_kalimat(kal, pola=POLA),
                         "TERNYATA DIA RUGI 10 JUTA SEBULAN!")

    def test_tanpa_kalimat_kuat_kosong(self):
        kal = [{"text": "Jadi gini ya guys.", "s": 0, "e": 1.5}]
        self.assertEqual(teaser.hook_dari_kalimat(kal, pola=POLA), "")

    def test_terlalu_panjang_dilewati(self):
        panjang = "Ternyata " + " ".join(["kata"] * 15) + " 10 juta."
        self.assertEqual(teaser.hook_dari_kalimat([{"text": panjang, "s": 0, "e": 9}], pola=POLA), "")


if __name__ == "__main__":
    unittest.main()
