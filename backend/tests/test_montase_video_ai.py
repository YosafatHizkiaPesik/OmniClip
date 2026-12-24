"""Klip video AI gratis dari foto produk (Space Hugging Face), tanpa jaringan."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from app.montase import video_ai as V


class Prompt(unittest.TestCase):
    def test_prompt_inggris_menjaga_bentuk_produk(self):
        p = V.prompt_produk("Powerbank Mini 10000mAh", "dekat")
        self.assertIn("Powerbank Mini 10000mAh", p)
        self.assertIn("push-in", p)
        self.assertIn("stay exactly the same", p)
        self.assertLessEqual(len(V.prompt_produk("x" * 500, "putar", "y" * 500)), V.PROMPT_MAKS)

    def test_token_harus_berawalan_hf(self):
        with mock.patch.object(V.settings_repo, "set_value") as setel:
            V.setel_token("hf_" + "a" * 30)
            setel.assert_called_once()
        with self.assertRaises(ValueError):
            V.setel_token("bukan-token")


class Galat(unittest.TestCase):
    def test_pesan_ramah_untuk_kuota_dan_space_mati(self):
        self.assertIn("Jatah GPU", V.pesan_galat(RuntimeError("You have exceeded your GPU quota (60s left)")))
        self.assertIn("mati", V.pesan_galat(ValueError("Could not fetch config for https://x.hf.space")))
        self.assertIn("Token", V.pesan_galat(RuntimeError("401 Unauthorized")))


class PanggilSpace(unittest.TestCase):
    def test_argumen_wan_dan_durasi_dijepit(self):
        with tempfile.TemporaryDirectory() as d:
            keluar = Path(d) / "hasil.mp4"
            keluar.write_bytes(b"x")
            klien = mock.Mock()
            klien.predict.return_value = ({"video": str(keluar)}, 42)
            gc = types.ModuleType("gradio_client")
            gc.Client = mock.Mock(return_value=klien)
            gc.handle_file = lambda p: {"berkas": p}
            with mock.patch.dict(sys.modules, {"gradio_client": gc}), \
                 mock.patch.object(V, "token", return_value=""):
                hasil = V.panggil_space(Path("/tmp/foto.jpg"), "orbit", 9)
            self.assertEqual(hasil, keluar)
            gc.Client.assert_called_once_with("zerogpu-aoti/wan2-2-fp8da-aoti-faster", hf_token=None, verbose=False)
            args, kw = klien.predict.call_args
            self.assertEqual(args[0], {"berkas": "/tmp/foto.jpg"})
            self.assertEqual(args[1], "orbit")
            self.assertEqual(args[4], 5.0)              # dijepit ke batas Space
            self.assertEqual(kw["api_name"], "/generate_video")

    def test_keluaran_tanpa_berkas_ditolak(self):
        with self.assertRaises(V.GagalVideoAi):
            V._jalur_video(("/tidak/ada.mp4", 1), 0)


class Pekerjaan(unittest.TestCase):
    def _ctx(self, **payload):
        return mock.Mock(cancelled=False, payload={"profil_id": 1, "bahan": "g1", **payload})

    def test_foto_jadi_bahan_video_ai(self):
        foto = {"id": "g1", "jenis": "gambar", "nama": "powerbank"}
        with mock.patch.object(V.repo, "ambil_bahan", return_value=foto), \
             mock.patch("app.montase.bahan.jalur_asli", return_value=Path("/tmp/foto.jpg")), \
             mock.patch.object(V, "panggil_space", return_value=Path("/tmp/v.mp4")) as panggil, \
             mock.patch.object(V, "catat_bahan", return_value={"id": "bh_ai"}) as catat:
            h = V.run_video_ai(self._ctx(nama_produk="Powerbank Mini", gerak="putar"))
        self.assertEqual(h["bahan"]["id"], "bh_ai")
        self.assertIn("Powerbank Mini", panggil.call_args[0][1])
        self.assertEqual(catat.call_args[0][2], "Video AI - powerbank")

    def test_kuota_habis_jadi_pesan_ramah(self):
        from app.errors import InvalidInput
        foto = {"id": "g1", "jenis": "gambar", "nama": "p"}
        with mock.patch.object(V.repo, "ambil_bahan", return_value=foto), \
             mock.patch("app.montase.bahan.jalur_asli", return_value=Path("/tmp/foto.jpg")), \
             mock.patch.object(V, "panggil_space", side_effect=RuntimeError("exceeded your GPU quota")):
            with self.assertRaises(InvalidInput) as k:
                V.run_video_ai(self._ctx())
        self.assertIn("Jatah GPU", str(k.exception))

    def test_bukan_foto_ditolak(self):
        from app.errors import InvalidInput
        with mock.patch.object(V.repo, "ambil_bahan", return_value={"id": "v1", "jenis": "video"}):
            with self.assertRaises(InvalidInput):
                V.run_video_ai(self._ctx(bahan="v1"))


class TandaAi(unittest.TestCase):
    def test_penanda_dibaca_ekspor_dan_label_unggah(self):
        from app.montase import ekspor
        from app.services import unggah
        with tempfile.TemporaryDirectory() as d, \
             mock.patch("app.montase.bahan.folder", side_effect=lambda bid: Path(d) / bid):
            self.assertFalse(V.dari_ai("bh_ai"))
            V.tandai_ai("bh_ai", {"space": "x", "prompt": "orbit"})
            self.assertTrue(V.dari_ai("bh_ai"))
            dok = {"lajur": [{"id": "v", "jenis": "video", "item": [
                {"id": "i1", "jenis": "video", "bahan": "bh_ai"}]}]}
            self.assertTrue(ekspor._visual_sintetis(dok))
            dok["lajur"][0]["sembunyi"] = True
            self.assertFalse(ekspor._visual_sintetis(dok))
        with mock.patch("app.services.analitik._sidecar", return_value={"visual_sintetis": True}), \
             mock.patch("app.services.profil.unggah", return_value={}):
            self.assertTrue(unggah.label_sintetis("x.mp4", 1))


if __name__ == "__main__":
    unittest.main()
