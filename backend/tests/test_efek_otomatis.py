"""
Efek suara otomatis dari pustaka pengguna (services/efek_otomatis.py).

Tidak ada suara bawaan: modul ini memilih dari efek milik pengguna menurut
perannya, menaruhnya di momen yang sudah dikenali modul lain, dan menyebut
peran yang belum punya suara.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.services import aset
from app.services import efek_otomatis as eo


def efek(i, peran, durasi=1.0, kategori="efek"):
    return {"id": f"{i:016x}", "nama": f"efek {i}", "jenis": "audio",
            "durasi": durasi, "kategori": kategori, "peran": peran}


PUSTAKA = eo.pustaka_per_peran([
    efek(1, "transisi", 0.9), efek(2, "transisi", 1.5), efek(3, "kaget", 2.5),
    efek(4, "tawa", 6.0), efek(5, "penekanan", 0.4),
])


class TebakPeran(unittest.TestCase):
    def test_nama_papan_suara(self):
        self.assertEqual(aset.tebak_peran("Whoosh Sound Effect"), "transisi")
        self.assertEqual(aset.tebak_peran("Vine Boom"), "kaget")
        self.assertEqual(aset.tebak_peran("Ketawa Sule"), "tawa")
        self.assertEqual(aset.tebak_peran("Ding"), "penekanan")

    def test_kata_pendek_tidak_tertipu(self):
        # "hit" di dalam "white", "ting" di dalam "setting".
        self.assertEqual(aset.tebak_peran("white noise"), "")
        self.assertEqual(aset.tebak_peran("setting bagus"), "")


class PeranTersimpan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.p = mock.patch.object(aset, "ASET_DIR", self.dir)
        self.p.start()
        (self.dir / "abcdefabcdefabcd.mp3").write_bytes(b"x")
        (self.dir / "abcdefabcdefabcd.mp3.json").write_text(json.dumps({
            "id": "abcdefabcdefabcd", "nama": "Pop sound", "jenis": "audio",
            "durasi": 0.5, "kategori": "efek", "berkas": "abcdefabcdefabcd.mp3"}))

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_tebakan_ditandai(self):
        d = aset.daftar()[0]
        self.assertEqual(d["peran"], "penekanan")
        self.assertTrue(d["peran_tebakan"])

    def test_pilihan_pengguna_menang_termasuk_kosong(self):
        aset.setel_peran("abcdefabcdefabcd", "")
        d = aset.daftar()[0]
        self.assertNotIn(d["peran"], aset.PERAN)
        self.assertNotIn("peran_tebakan", d)
        self.assertEqual(eo.pustaka_per_peran([d])["penekanan"], [])

    def test_peran_tak_dikenal_ditolak(self):
        self.assertIsNone(aset.setel_peran("abcdefabcdefabcd", "musik"))


class Momen(unittest.TestCase):
    def test_semua_sumber(self):
        m = eo.momen_dari(
            punch=[{"t": 5.0}],
            peristiwa=[{"t": 9.0, "jenis": "tawa"}, {"t": 14.0, "jenis": "kejut"}],
            kunci_bingkai=[{"t": 0.0, "mode": "gaming"}, {"t": 20.0, "mode": "box"}],
            subtitles=[{"words": [{"w": "juta", "s": 25.0, "e": 25.4, "tekan": True}]}],
            durasi=30.0)
        jenis = sorted((x["t"], x["jenis"]) for x in m)
        self.assertEqual(jenis, [(0.0, "pembuka"), (5.0, "transisi"), (9.0, "tawa"),
                                 (14.0, "kaget"), (20.0, "transisi"), (25.0, "penekanan")])

    def test_kunci_mode_sama_bukan_perpindahan(self):
        m = eo.momen_dari(kunci_bingkai=[{"t": 2.0, "mode": "gaming"}, {"t": 5.0, "mode": "gaming"}],
                          durasi=10.0, pembuka=False)
        self.assertEqual(len(m), 1)

    def test_di_luar_klip_dibuang(self):
        m = eo.momen_dari(punch=[{"t": 9.9}], durasi=10.0, pembuka=False)
        self.assertEqual(m, [])


class Usulkan(unittest.TestCase):
    def test_jarak_dan_prioritas(self):
        momen = [{"t": 10.0, "jenis": "penekanan"}, {"t": 11.0, "jenis": "kaget"}]
        hasil = eo.usulkan(momen, PUSTAKA, 30.0)
        self.assertEqual(len(hasil["layers"]), 1)
        self.assertEqual(hasil["layers"][0]["aset"], f"{3:016x}")
        self.assertEqual(hasil["dilewati"], 1)

    def test_kepadatan_dibatasi(self):
        momen = [{"t": float(t), "jenis": "kaget"} for t in range(0, 20, 3)]
        hasil = eo.usulkan(momen, PUSTAKA, 20.0)
        self.assertLessEqual(len(hasil["layers"]), 4)          # ceil(20 / 5)

    def test_whoosh_mendahului_dan_bergantian(self):
        momen = [{"t": 5.0, "jenis": "transisi"}, {"t": 12.0, "jenis": "transisi"}]
        lap = eo.usulkan(momen, PUSTAKA, 30.0)["layers"]
        self.assertLess(lap[0]["t"], 5.0)
        self.assertNotEqual(lap[0]["aset"], lap[1]["aset"])

    def test_tawa_dipotong_dan_memudar(self):
        lap = eo.usulkan([{"t": 3.0, "jenis": "tawa"}], PUSTAKA, 30.0)["layers"][0]
        self.assertLessEqual(lap["dur"], eo.DURASI_MAKS["tawa"])
        self.assertGreater(lap["fade_keluar"], 0)
        self.assertEqual(lap["asal"], "otomatis")
        self.assertTrue(lap["alasan"])

    def test_tidak_melewati_ujung_klip(self):
        lap = eo.usulkan([{"t": 9.5, "jenis": "kaget"}], PUSTAKA, 10.0)["layers"][0]
        self.assertLessEqual(lap["t"] + lap["dur"], 10.0 + 1e-6)

    def test_peran_kosong_disebut(self):
        pustaka = eo.pustaka_per_peran([efek(1, "transisi")])
        hasil = eo.usulkan([{"t": 2.0, "jenis": "tawa"}, {"t": 8.0, "jenis": "transisi"}],
                           pustaka, 20.0)
        self.assertEqual(hasil["peran_kosong"], ["tawa"])
        self.assertEqual(len(hasil["layers"]), 1)

    def test_musik_bukan_efek(self):
        pustaka = eo.pustaka_per_peran([efek(1, "transisi", 120.0, kategori="musik")])
        self.assertEqual(pustaka["transisi"], [])

    def test_pustaka_kosong_tanpa_lapisan(self):
        hasil = eo.usulkan([{"t": 2.0, "jenis": "kaget"}], eo.pustaka_per_peran([]), 10.0)
        self.assertEqual(hasil["layers"], [])
        self.assertEqual(hasil["peran_kosong"], ["kaget"])


if __name__ == "__main__":
    unittest.main()
