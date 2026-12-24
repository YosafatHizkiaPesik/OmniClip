"""Sakelar peningkatan klip di Pengaturan (routers/settings.py SAKELAR_KLIP)."""

import asyncio
import unittest
from unittest import mock

from app.errors import InvalidInput
from app.routers import settings as r


class SakelarKlip(unittest.TestCase):
    def test_menulis_kunci_yang_benar(self):
        tersimpan = {}
        with mock.patch.object(r.settings_repo, "set_value",
                               side_effect=lambda k, v: tersimpan.__setitem__(k, v)):
            asyncio.run(r.set_sakelar_klip(r.SakelarKlipRequest(nama="dengar_tawa", aktif=False)))
        self.assertEqual(tersimpan, {"analisis.dengar_tawa": "0"})

    def test_nama_tak_dikenal_ditolak(self):
        with self.assertRaises(InvalidInput):
            asyncio.run(r.set_sakelar_klip(r.SakelarKlipRequest(nama="subtitle.sensor", aktif=False)))

    def test_kunci_sama_dengan_yang_dibaca_layanan(self):
        from app.services import clipmodel, peristiwa_suara, selaras_waktu
        self.assertEqual(r.SAKELAR_KLIP["selaras_waktu"], selaras_waktu.NAMA_SETELAN)
        self.assertEqual(r.SAKELAR_KLIP["kata_tekan"], clipmodel.NAMA_KATA_TEKAN)
        self.assertEqual(r.SAKELAR_KLIP["dengar_tawa"], peristiwa_suara.NAMA_SETELAN)


if __name__ == "__main__":
    unittest.main()
