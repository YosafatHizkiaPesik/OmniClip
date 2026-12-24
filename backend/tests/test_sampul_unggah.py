"""Sampul pilihan pengguna ikut terpasang saat klip diunggah ke YouTube.

Tidak ada yang benar-benar dikirim ke Google di sini: layanan YouTube, unggahan
berkas, dan konteks job semuanya tiruan.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.services import google_upload as gu


class GalatHttp(Exception):
    def __init__(self, status, teks):
        super().__init__(teks)
        self.resp = mock.Mock(status=status)


def layanan(galat=None):
    svc = mock.Mock()
    perintah = svc.thumbnails.return_value.set.return_value
    if galat is not None:
        perintah.execute.side_effect = galat
    return svc


class PasangSampul(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.jpg = self.d / "klip.sampul.jpg"
        self.jpg.write_bytes(b"\xff\xd8" + b"0" * 1000)
        p = mock.patch("googleapiclient.http.MediaFileUpload")
        self.media = p.start()
        self.addCleanup(p.stop)

    def test_terpasang(self):
        svc = layanan()
        self.assertEqual(gu.pasang_sampul(svc, "abc", self.jpg), {"terpasang": True, "alasan": ""})
        svc.thumbnails.return_value.set.assert_called_once()
        self.assertEqual(svc.thumbnails.return_value.set.call_args.kwargs["videoId"], "abc")
        self.assertEqual(self.media.call_args.kwargs["mimetype"], "image/jpeg")

    def test_kanal_belum_terverifikasi_tidak_melempar(self):
        svc = layanan(GalatHttp(403, "The authenticated user doesn't have permissions"))
        self.assertEqual(gu.pasang_sampul(svc, "abc", self.jpg),
                         {"terpasang": False, "alasan": "kanal_belum_terverifikasi"})

    def test_kuota_dan_galat_lain(self):
        self.assertEqual(gu.pasang_sampul(layanan(GalatHttp(400, "quotaExceeded")), "a", self.jpg)["alasan"],
                         "kuota")
        self.assertEqual(gu.pasang_sampul(layanan(RuntimeError("putus")), "a", self.jpg)["alasan"], "gagal")

    def test_terlalu_besar_tidak_dikirim(self):
        besar = self.d / "besar.jpg"
        besar.write_bytes(b"0" * (gu.SAMPUL_MAKS_BYTE + 1))
        svc = layanan()
        self.assertEqual(gu.pasang_sampul(svc, "a", besar)["alasan"], "terlalu_besar")
        svc.thumbnails.assert_not_called()

    def test_berkas_hilang(self):
        self.assertEqual(gu.pasang_sampul(layanan(), "a", self.d / "tidak.jpg")["alasan"], "tidak_ada")


class UnggahYoutube(unittest.TestCase):
    def _unggah(self, **kw):
        svc = layanan()
        with mock.patch.object(gu, "_service", return_value=svc), \
             mock.patch("googleapiclient.http.MediaFileUpload"), \
             mock.patch.object(gu, "_resumable_upload", return_value={"id": "vid123"}):
            return svc, gu.upload_to_youtube(Path("/tmp/klip.mp4"), title="Judul", **kw)

    def test_tanpa_sampul_seperti_dulu(self):
        svc, hasil = self._unggah()
        self.assertEqual(hasil, {"remote_id": "vid123",
                                 "remote_url": "https://www.youtube.com/watch?v=vid123"})
        svc.thumbnails.assert_not_called()

    def test_dengan_sampul(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        jpg = d / "klip.sampul.jpg"
        jpg.write_bytes(b"\xff\xd8x")
        svc, hasil = self._unggah(sampul=jpg)
        self.assertEqual(hasil["sampul"], {"terpasang": True, "alasan": ""})
        self.assertEqual(svc.thumbnails.return_value.set.call_args.kwargs["videoId"], "vid123")


class JobUnggah(unittest.TestCase):
    """run_upload menemukan sampul terpilih di samping klip dan melaporkannya."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.klip = self.d / "klip.mp4"
        self.klip.write_bytes(b"0" * 2048)

    def _jalankan(self, hasil_unggah):
        from app.services import pipeline

        ctx = mock.Mock()
        ctx.payload = {"clip_name": "klip.mp4", "target": "youtube", "title": "Judul"}
        ctx.cancelled = False
        unggah = mock.Mock(return_value=hasil_unggah)
        with mock.patch("app.services.paths.safe_media_path", return_value=self.klip), \
             mock.patch("app.services.google_upload.upload_to_youtube", unggah), \
             mock.patch("app.config.UPLOAD_GAP_SECONDS", 0):
            hasil = pipeline.run_upload(ctx)
        return hasil, unggah, ctx.progress.call_args_list[-1].kwargs["message"]

    def test_tanpa_sampul_terpilih(self):
        hasil, unggah, pesan = self._jalankan({"remote_id": "v", "remote_url": "u"})
        self.assertIsNone(unggah.call_args.kwargs["sampul"])
        self.assertNotIn("sampul", hasil)
        self.assertEqual(pesan, "Terunggah ke YouTube.")

    def test_sampul_terpilih_dikirim(self):
        (self.d / "klip.sampul.jpg").write_bytes(b"\xff\xd8x")
        hasil, unggah, pesan = self._jalankan(
            {"remote_id": "v", "remote_url": "u", "sampul": {"terpasang": True, "alasan": ""}})
        self.assertEqual(unggah.call_args.kwargs["sampul"], self.d / "klip.sampul.jpg")
        self.assertTrue(hasil["sampul"]["terpasang"])
        self.assertIn("sampul pilihan", pesan)

    def test_sampul_gagal_unggahan_tetap_berhasil(self):
        (self.d / "klip.sampul.jpg").write_bytes(b"\xff\xd8x")
        hasil, _, pesan = self._jalankan(
            {"remote_id": "v", "remote_url": "u",
             "sampul": {"terpasang": False, "alasan": "kanal_belum_terverifikasi"}})
        self.assertEqual(hasil["remote_id"], "v")
        self.assertIn("diverifikasi", pesan)


if __name__ == "__main__":
    unittest.main()
