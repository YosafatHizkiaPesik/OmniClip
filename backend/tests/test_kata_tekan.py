"""
Kata penting di subtitle (services/kata_tekan.py) dan cara menggambarnya.

Satu kata per baris diberi warna dan ukuran lain, seperti klip yang disunting
tangan. Pemilihannya usulan yang tersimpan di kata itu sendiri; berkas ASS
menggambarnya dengan warna `tekan_warna` dan skala `tekan_skala`.
"""

import unittest

from app.services import kata_tekan as kt
from app.services.subtitles import CaptionStyle, animasi_campur, build_ass, VARIASI_ANIMASI


def baris(teks, mulai=0.0, per_kata=0.3):
    kata = teks.split()
    return {"start": mulai, "end": mulai + per_kata * len(kata), "text": teks,
            "words": [{"w": k, "s": round(mulai + i * per_kata, 3),
                       "e": round(mulai + (i + 1) * per_kata, 3)} for i, k in enumerate(kata)]}


def ditandai(line):
    return [w["w"] for w in line["words"] if w.get("tekan")]


class Pilih(unittest.TestCase):
    def test_angka_dipilih(self):
        hasil = kt.tandai([baris("gue rugi 10 juta"), baris("terus gimana ya")])
        self.assertIn(ditandai(hasil[0])[0], ("10", "juta"))

    def test_kata_sesudah_paling(self):
        hasil = kt.tandai([baris("ini yang paling susah"), baris("oke lanjut")])
        self.assertEqual(ditandai(hasil[0]), ["susah"])

    def test_kata_sebelum_banget(self):
        hasil = kt.tandai([baris("capek banget hari ini"), baris("oke lanjut")])
        self.assertEqual(ditandai(hasil[0]), ["capek"])

    def test_kata_fungsi_tidak_pernah(self):
        hasil = kt.tandai([baris("yang itu juga sih")])
        self.assertEqual(ditandai(hasil[0]), [])

    def test_kata_panjang_saja_tidak_cukup(self):
        hasil = kt.tandai([baris("perkembangannya lumayan")])
        self.assertEqual(ditandai(hasil[0]), [])

    def test_satu_per_baris_pendek(self):
        hasil = kt.tandai([baris("rahasia 10 juta gratis"), baris("ya")])
        self.assertEqual(len(ditandai(hasil[0])), 1)

    def test_paling_banyak_separuh_baris(self):
        lines = [baris(f"rahasia {i} juta", mulai=i * 2) for i in range(10)]
        hasil = kt.tandai(lines)
        self.assertLessEqual(sum(1 for l in hasil if ditandai(l)), 5)

    def test_berulang_hasilnya_sama(self):
        lines = [baris("gue rugi 10 juta"), baris("paling susah")]
        sekali = kt.tandai(lines)
        self.assertEqual(kt.tandai(sekali), sekali)

    def test_masukan_tidak_diubah(self):
        lines = [baris("gue rugi 10 juta")]
        kt.tandai(lines)
        self.assertFalse(any(w.get("tekan") for w in lines[0]["words"]))

    def test_hapus(self):
        hasil = kt.hapus(kt.tandai([baris("gue rugi 10 juta")]))
        self.assertEqual(ditandai(hasil[0]), [])

    def test_suara_keras_menambah(self):
        # "tadi" sendiri kata fungsi; "kencang" (7 huruf, 0,5) + suara keras (1,0)
        # belum cukup, + "banget" sesudahnya sudah.
        lines = [baris("dia teriak kencang")]
        self.assertEqual(ditandai(kt.tandai(lines)[0]), [])
        energi = [0.0, 0.0, 3.0]                # langkah 0,3: kata ketiga keras
        hasil = kt.tandai([baris("dia teriak kencang banget")], energi_z=energi, langkah=0.3)
        self.assertEqual(ditandai(hasil[0]), ["kencang"])


class Gambar(unittest.TestCase):
    def ass(self, line, **gaya):
        st = CaptionStyle(**gaya)
        return build_ass(lines=[line], style=st, sensor=False)

    def test_warna_dan_skala_di_ass(self):
        line = baris("gue rugi 10 juta")
        line["words"][2]["tekan"] = True
        isi = self.ass(line, tekan_warna="#00FF00", tekan_skala=120)
        self.assertIn(r"\fscx120\fscy120", isi)
        self.assertIn(r"\c&H0000FF00&", isi)

    def test_sakelar_mati_tidak_menggambar(self):
        line = baris("gue rugi 10 juta")
        line["words"][2]["tekan"] = True
        isi = self.ass(line, tekan=False)
        self.assertNotIn(r"\fscx115", isi)

    def test_tanpa_sorotan_tetap_berwarna(self):
        line = baris("gue rugi 10 juta")
        line["words"][2]["tekan"] = True
        isi = self.ass(line, sorot="mati", animation="fade")
        self.assertIn(r"\fscx115\fscy115", isi)
        # Satu kejadian saja: baris utuh, bukan satu per kata.
        self.assertEqual(isi.count("Dialogue: 0,0:00:00.00"), 1)

    def test_kotak_lapis_pelat_ikut_berskala(self):
        line = baris("gue rugi 10 juta")
        line["words"][2]["tekan"] = True
        isi = self.ass(line, sorot="kotak")
        pelat = [l for l in isi.splitlines() if ",CaptionKotak," in l]
        self.assertTrue(pelat)
        self.assertTrue(all(r"\fscx115\fscy115" in l for l in pelat))

    def test_baris_tanpa_tanda_tidak_berubah(self):
        line = baris("gue rugi 10 juta")
        self.assertEqual(self.ass(line), self.ass(line, tekan=False))


class Campur(unittest.TestCase):
    def test_baris_berurutan_tidak_kembar(self):
        mulai = [0.0, 1.2, 2.4, 3.6, 4.8, 6.0, 7.2]
        anim, sebelum = [], None
        for m in mulai:
            sebelum = animasi_campur(m, sebelum, False)
            anim.append(sebelum)
        for a, b in zip(anim, anim[1:]):
            self.assertNotEqual(a, b)
        self.assertTrue(set(anim) <= set(VARIASI_ANIMASI))

    def test_baris_menonjol_memantul(self):
        self.assertEqual(animasi_campur(3.0, 1.0, True), "pantul")

    def test_ass_memakai_animasi_berbeda(self):
        lines = [baris("satu dua tiga", 0.0), baris("empat lima enam", 1.2),
                 baris("tujuh delapan", 2.4)]
        isi = build_ass(lines=lines, style=CaptionStyle(animation="campur"), sensor=False)
        self.assertIn(r"\move(", isi)          # geser/slide
        self.assertIn(r"\fscx62", isi)          # pop_in



class KembarPratinjau(unittest.TestCase):
    """Urutan yang SAMA diuji di frontend/src/features/studio/kataTekan.test.js."""

    def test_urutan_sama_dengan_pratinjau(self):
        mulai = [0.0, 0.25, 1.2, 2.4, 3.65, 4.8, 6.0, 7.15]
        harap = ["pop_in", "geser_kanan", "pop_in", "slide_up", "geser_kiri",
                 "pop_in", "slide_up", "pop_in"]
        hasil, sebelum = [], None
        for m in mulai:
            sebelum = animasi_campur(m, sebelum, False)
            hasil.append(sebelum)
        self.assertEqual(hasil, harap)


if __name__ == "__main__":
    unittest.main()
