"""Kosakata Whisper dan kamus koreksi subtitle (services/kamus_koreksi.py)."""

import unittest
from unittest import mock

from app.services import kamus_koreksi as kk


def kata(teks, mulai=0.0, jarak=0.4):
    return [{"w": k, "s": round(mulai + i * jarak, 3), "e": round(mulai + i * jarak + 0.3, 3)}
            for i, k in enumerate(teks.split())]


class Terapkan(unittest.TestCase):
    KAMUS = [{"salah": "omni klip", "benar": "OmniClip"},
             {"salah": "windah", "benar": "Windah"},
             {"salah": "jakarta selatan barat", "benar": "Jaksel"}]

    def test_frasa_digabung_dengan_waktu_membentang(self):
        hasil = kk.terapkan(kata("pakai omni klip, gratis"), self.KAMUS)
        self.assertEqual([w["w"] for w in hasil], ["pakai", "OmniClip,", "gratis"])
        self.assertEqual((hasil[1]["s"], hasil[1]["e"]), (0.4, 1.1))

    def test_tidak_peduli_besar_kecil_dan_tanda_baca(self):
        hasil = kk.terapkan(kata('kata "WINDAH" tadi'), self.KAMUS)
        self.assertEqual(hasil[1]["w"], '"Windah"')

    def test_kecocokan_terpanjang_menang(self):
        kamus = [{"salah": "omni", "benar": "Omni"}, {"salah": "omni klip", "benar": "OmniClip"}]
        self.assertEqual([w["w"] for w in kk.terapkan(kata("omni klip omni"), kamus)],
                         ["OmniClip", "Omni"])

    def test_label_penutur_ikut_kata_pertama(self):
        kata_kata = kata("omni klip")
        kata_kata[0]["sp"] = 2
        self.assertEqual(kk.terapkan(kata_kata, self.KAMUS)[0]["sp"], 2)

    def test_kamus_kosong_tidak_mengubah(self):
        isi = kata("halo semua")
        self.assertIs(kk.terapkan(isi, []), isi)
        self.assertIs(kk.terapkan(isi, None), isi)

    def test_kata_lain_tetap_objek_yang_sama(self):
        isi = kata("halo windah")
        hasil = kk.terapkan(isi, self.KAMUS)
        self.assertIs(hasil[0], isi[0])


class Bersihkan(unittest.TestCase):
    def test_membuang_yang_tidak_sah(self):
        hasil = kk.bersihkan([
            {"salah": "omni  klip", "benar": " OmniClip "},
            {"salah": "OMNI KLIP", "benar": "lain"},          # ganda
            {"salah": "", "benar": "x"},
            {"salah": "sama", "benar": "sama"},
            {"salah": "...", "benar": "titik"},
            {"salah": "satu dua tiga empat lima", "benar": "x"},
            "bukan kamus",
        ])
        self.assertEqual(hasil, [{"salah": "omni klip", "benar": "OmniClip"}])

    def test_batas_jumlah(self):
        banyak = [{"salah": f"kata{i}", "benar": f"Kata{i}"} for i in range(kk.MAKS_PASANGAN + 20)]
        self.assertEqual(len(kk.bersihkan(banyak)), kk.MAKS_PASANGAN)

    def test_muat_setelan_rusak_jadi_kosong(self):
        with mock.patch("app.repos.settings.get", return_value="{bukan json"):
            self.assertEqual(kk.muat(), [])


class Kosakata(unittest.TestCase):
    def test_istilah_judul(self):
        self.assertEqual(kk.istilah_judul("Ngobrol bareng Raditya Dika soal PUBG dan GTA5"),
                         ["Raditya", "Dika", "PUBG", "GTA5"])
        self.assertEqual(kk.istilah_judul("Review OmniClip | Official Video #shorts"),
                         ["OmniClip"])

    def test_judul_huruf_besar_semua(self):
        self.assertEqual(kk.istilah_judul("RUGI BESAR DI GTA5 HARI INI"), ["GTA5"])

    def test_urutan_dan_ganda(self):
        teks = kk.kosakata(judul="Main bareng Windah di GTA5", kanal="Windah Basudara",
                           kamus=[{"salah": "windah", "benar": "Windah"}])
        self.assertEqual(teks, "Windah, Windah Basudara, GTA5")

    def test_dibatasi(self):
        judul = " ".join(f"x Nama{i}" for i in range(60))
        istilah = kk.kosakata(judul=judul).split(", ")
        self.assertLessEqual(len(istilah), kk.MAKS_KOSAKATA)
        self.assertLessEqual(len(kk.kosakata(judul=judul)), kk.MAKS_HURUF_KOSAKATA)

    def test_kosong(self):
        self.assertEqual(kk.kosakata(), "")

    def test_video_impor_tanpa_nama_kanal_dan_sakelar(self):
        from app.services.paths import KANAL_IMPOR
        with mock.patch.object(kk, "muat", return_value=[]), \
             mock.patch.object(kk, "kosakata_aktif", return_value=True):
            self.assertIsNone(kk.kosakata_video({"title": "rekaman rapat", "channel": KANAL_IMPOR}))
            self.assertEqual(kk.kosakata_video({"title": "x", "channel": "Kanal Saya"}), "Kanal Saya")
        with mock.patch.object(kk, "kosakata_aktif", return_value=False):
            self.assertIsNone(kk.kosakata_video({"title": "x", "channel": "Kanal Saya"}))


class SusunSubtitle(unittest.TestCase):
    def test_kamus_berlaku_saat_subtitle_klip_disusun(self):
        from app.services import clipmodel

        kata_video = kata("hari ini kita coba omni klip yang baru", mulai=10.0)
        with mock.patch.object(kk, "muat", return_value=[{"salah": "omni klip", "benar": "OmniClip"}]), \
             mock.patch.object(clipmodel, "_kata_tekan_aktif", return_value=False):
            baris, words = clipmodel.rebuild_subtitles_for_segments(
                [{"start": 10.0, "end": 14.0}], kata_video)
        self.assertIn("OmniClip", [w["w"] for w in words])
        self.assertIn("OmniClip", " ".join(b["text"] for b in baris))


class Whisper(unittest.TestCase):
    def test_hotwords_hanya_dikirim_bila_ada(self):
        from app.services import whisper

        class Info:
            language = "id"

        model = mock.Mock()
        model.transcribe.return_value = ([], Info())
        whisper._transcribe_file(model, "a.wav", "id", 0.0, None, None)
        self.assertNotIn("hotwords", model.transcribe.call_args.kwargs)
        whisper._transcribe_file(model, "a.wav", "id", 0.0, None, None, "OmniClip, Windah")
        self.assertEqual(model.transcribe.call_args.kwargs["hotwords"], "OmniClip, Windah")


if __name__ == "__main__":
    unittest.main()
