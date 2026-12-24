"""Video affiliate Montase: naskah lokal/AI, penjaga klaim, dan operasinya."""

import unittest
from unittest import mock

from app.montase import affiliate as A

PRODUK = A.produk_bersih({
    "nama": "Powerbank Mini 10000mAh", "harga": 89000, "harga_coret": 129000,
    "fitur": ["Bisa isi dua HP sekaligus", "Ukuran seukuran kartu ATM", "Ada lampu senter kecil", ""],
    "platform": "tiktok", "untuk_siapa": "sering lupa ngecas HP",
})
FOTO = {"id": "g1", "jenis": "gambar", "nama": "foto depan.jpg", "durasi": None, "lebar": 1080,
        "tinggi": 1080, "fps": None, "ada_suara": False}
PERSONA = {"id": "v1", "jenis": "video", "nama": "persona flow.mp4", "durasi": 4.0, "lebar": 1080,
           "tinggi": 1920, "fps": 30, "ada_suara": False}
DOK = {"kanvas": {"lebar": 1080, "tinggi": 1920, "fps": 30},
       "lajur": [{"id": "v", "jenis": "video", "item": []}]}


class Produk(unittest.TestCase):
    def test_rupiah_dan_isian_dirapikan(self):
        self.assertEqual(A.rupiah(89000), "Rp89.000")
        self.assertEqual(A.rupiah(1250000.4), "Rp1.250.000")
        self.assertEqual(A.rupiah(None), "")
        self.assertEqual(PRODUK["harga"], "Rp89.000")
        self.assertEqual(PRODUK["harga_coret"], "Rp129.000")
        self.assertEqual(len(PRODUK["fitur"]), 3)
        self.assertEqual(PRODUK["ajakan"], "Cek keranjang kuning")

    def test_harga_coret_yang_lebih_murah_bukan_diskon(self):
        p = A.produk_bersih({"nama": "X", "harga": 100000, "harga_coret": 90000, "fitur": ["a"]})
        self.assertEqual(p["harga_coret"], "")
        self.assertEqual(A.produk_bersih({"nama": "X", "fitur": ["a"], "platform": "shopee"})["ajakan"],
                         "Cek link di bio")


class Klaim(unittest.TestCase):
    def test_testimoni_palsu_dan_janji_hasil_terdeteksi(self):
        for teks in ("Aku udah coba seminggu", "jerawatku hilang", "Dijamin ampuh!",
                     "bisa menyembuhkan maag", "turun 5 kg", "I tried it", "Aku nyesel telat beli"):
            self.assertTrue(A.periksa_klaim(teks), teks)
        for teks in ("Bisa isi dua HP sekaligus", "Banyak pembeli suka ukurannya", "Ada lampu senter"):
            self.assertFalse(A.periksa_klaim(teks), teks)

    def test_hanya_kalimat_berklaim_yang_dibuang(self):
        sisa, kena = A.buang_klaim("Kapasitasnya 10000mAh. Aku sudah pakai tiap hari. Ringan dibawa.")
        self.assertEqual(sisa, "Kapasitasnya 10000mAh. Ringan dibawa.")
        self.assertEqual(len(kena), 1)


class NaskahLokal(unittest.TestCase):
    def test_hook_fitur_harga_ajakan(self):
        n = A.naskah_lokal(PRODUK, ["g1", "v1"], "alasan")
        jenis = [s["jenis"] for s in n["segmen"]]
        self.assertEqual(jenis, ["hook", "fitur", "fitur", "fitur", "harga", "ajakan"])
        self.assertIn("3 hal", n["segmen"][0]["narasi"])
        self.assertTrue(n["segmen"][1]["narasi"].startswith("Pertama, bisa"))
        self.assertIn("Rp89.000", n["segmen"][4]["narasi"])
        self.assertIn("Rp129.000", n["segmen"][4]["narasi"])
        self.assertIn("keranjang kuning", n["segmen"][5]["narasi"])
        self.assertEqual([s["bahan"] for s in n["segmen"][:3]], ["g1", "v1", "g1"])
        for s in n["segmen"]:
            self.assertFalse(A.periksa_klaim(s["narasi"]), s["narasi"])
        self.assertIn("#tiktokshop", n["terbit"]["tagar"])

    def test_gaya_masalah_tanpa_target_jatuh_ke_fitur_dan_tanpa_harga(self):
        p = A.produk_bersih({"nama": "Botol", "fitur": ["Tahan panas"]})
        n = A.naskah_lokal(p, ["g1"], "masalah")
        self.assertEqual([s["jenis"] for s in n["segmen"]], ["hook", "fitur", "ajakan"])
        self.assertIn("checkout", n["segmen"][0]["narasi"])


class NaskahAi(unittest.TestCase):
    def test_tempelan_claude_dibaca_dari_blok_json(self):
        balasan = "Siap!\n```json\n{\"hook\": {\"teks_layar\": \"HP lowbat terus?\", \"narasi\": \"x\"}}\n```"
        self.assertEqual(A.uraikan_tempel(balasan)["hook"]["teks_layar"], "HP lowbat terus?")
        with self.assertRaises(A.GagalAffiliate):
            A.uraikan_tempel("maaf, saya tidak bisa")

    def test_klaim_harga_asing_dan_bahan_asing_dibersihkan(self):
        data = {
            "hook": {"teks_layar": "HP sering lowbat?", "narasi": "HP kamu sering lowbat pas di jalan?",
                     "bahan": "zzz"},
            "fitur": [
                {"teks_layar": "Dua HP sekaligus", "narasi": "Aku udah coba buat dua HP. Bisa isi dua HP sekaligus.",
                 "bahan": "v1"},
                {"teks_layar": "Murah", "narasi": "Cuma Rp49.000 aja!", "bahan": "g1"},
            ],
            "harga_narasi": "Sekarang cuma Rp79.000!",
            "ajakan_narasi": "Langsung cek keranjang kuning ya.",
            "terbit": {"judul": "Powerbank seukuran kartu", "caption": "Kecil tapi bisa dua HP.",
                       "tagar": ["powerbank", "#Racun TikTok", ""]},
        }
        n, peringatan = A.bersihkan_naskah(data, PRODUK, ["g1", "v1"])
        seg = n["segmen"]
        self.assertEqual(seg[0]["bahan"], "g1")                           # bahan asing diganti
        self.assertEqual(seg[1]["narasi"], "Bisa isi dua HP sekaligus.")  # kalimat testimoni dibuang
        self.assertNotIn("49.000", seg[2]["narasi"])                     # angka harga di luar adegan harga
        harga = next(s for s in seg if s["jenis"] == "harga")
        self.assertIn("Rp89.000", harga["narasi"])                        # angka AI beda -> lokal
        self.assertEqual(seg[-1]["narasi"], "Langsung cek keranjang kuning ya.")
        self.assertEqual(n["terbit"]["tagar"], ["#powerbank", "#racuntiktok"])
        self.assertTrue(any("testimoni" in p for p in peringatan))
        self.assertTrue(any("harga" in p for p in peringatan))

    def test_bagian_kosong_diisi_lokal(self):
        n, _ = A.bersihkan_naskah({}, PRODUK, ["g1"])
        self.assertEqual([s["jenis"] for s in n["segmen"]], ["hook", "fitur", "fitur", "fitur", "harga", "ajakan"])
        self.assertTrue(n["terbit"]["judul"].startswith("Powerbank"))


class Operasi(unittest.TestCase):
    def test_foto_mengisi_seluruh_adegan_dengan_zoom(self):
        ops = A.isi_visual(30, 90, "g1", [FOTO], {}, 30, 0)
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0]["durasi"], 90)
        self.assertEqual(ops[0]["keyframe"]["skala"][-1], {"t": 90, "v": A.ZOOM, "kurva": "linear"})

    def test_video_pendek_disambung_bahan_berikutnya_dan_dilanjutkan(self):
        posisi = {}
        ops = A.isi_visual(0, 180, "v1", [PERSONA, FOTO], posisi, 30, 1)
        self.assertEqual([(o["bahan"]["id"], o["durasi"]) for o in ops], [("v1", 120), ("g1", 60)])
        self.assertEqual(posisi["v1"], 120)
        ops2 = A.isi_visual(180, 30, "v1", [PERSONA, FOTO], posisi, 30, 2)
        self.assertEqual(ops2[0]["potong_awal"], 0)     # sisa < setengah detik: kembali dari awal
        posisi["v1"] = 30
        ops3 = A.isi_visual(210, 30, "v1", [PERSONA, FOTO], posisi, 30, 3)
        self.assertEqual(ops3[0]["potong_awal"], 30)

    def test_susunan_lengkap_dan_berurutan(self):
        n = A.naskah_lokal(PRODUK, ["g1", "v1"], "fitur")
        nar = {0: {"id": "n0", "jenis": "audio", "nama": "n", "durasi": 3.0, "ada_suara": True}}
        ops = A.susun_operasi(DOK, n, [FOTO, PERSONA], PRODUK, narasi_bahan=nar, suara="edge:gadis")
        kelompok = list(dict.fromkeys(o["kelompok"] for o in ops))
        self.assertEqual(kelompok, ["Hook", "Fitur 1", "Fitur 2", "Fitur 3", "Harga", "Ajakan", "Label AI"])
        hook = [o for o in ops if o["kelompok"] == "Hook"]
        self.assertEqual(hook[0]["durasi"], round(3.35 * 30))            # narasi 3 dtk + jeda
        self.assertEqual({o["jenis"] for o in hook}, {"klip", "animasi", "audio"})
        harga = next(o for o in ops if o.get("komponen") == "ko_kartu_harga")
        self.assertEqual(harga["props"]["harga"], "Rp89.000")
        self.assertEqual(harga["props"]["coret"], "Rp129.000")
        klip = [o for o in ops if o["jenis"] == "klip"]
        for a, b in zip(klip, klip[1:]):
            self.assertEqual(a["mulai"] + a["durasi"], b["mulai"])        # lajur video tanpa celah
        label = ops[-1]
        self.assertEqual(label["komponen"], "ko_label_ai")
        self.assertEqual(label["durasi"], klip[-1]["mulai"] + klip[-1]["durasi"])
        self.assertEqual(len({o["id"] for o in ops}), len(ops))

    def test_tanpa_label_ai(self):
        n = A.naskah_lokal(PRODUK, ["g1"], "fitur")
        ops = A.susun_operasi(DOK, n, [FOTO], PRODUK, label_ai=False)
        self.assertFalse(any(o.get("komponen") == "ko_label_ai" for o in ops))


class VarianHook(unittest.TestCase):
    def test_varian_lokal_dari_tiga_gaya_tanpa_ganda(self):
        v = A.varian_lokal(PRODUK, "alasan")
        self.assertEqual(len(v), 3)
        self.assertIn("3 alasan", v[0]["teks_layar"])
        self.assertEqual(len({x["teks_layar"] for x in v}), 3)
        tanpa_target = A.produk_bersih({"nama": "Botol", "fitur": ["Tahan panas"]})
        self.assertEqual(len(A.varian_lokal(tanpa_target, "fitur")), 2)

    def test_hook_alternatif_ai_dibersihkan_dan_ditambal_lokal(self):
        data = {"hook": {"teks_layar": "HP sering lowbat?", "narasi": "HP kamu sering lowbat?"},
                "hook_alternatif": [
                    {"teks_layar": "Aku nyesel telat beli", "narasi": "Aku nyesel telat beli ini."},
                    {"teks_layar": "Seukuran kartu ATM", "narasi": "Powerbank ini cuma seukuran kartu ATM."},
                ], "fitur": [], "terbit": {}}
        n, _ = A.bersihkan_naskah(data, PRODUK, ["g1"])
        layar = [v["teks_layar"] for v in n["hook_varian"]]
        self.assertEqual(layar[:2], ["HP sering lowbat?", "Seukuran kartu ATM"])
        self.assertEqual(len(layar), 3)                     # ditambal dari varian lokal
        self.assertNotIn("Aku nyesel telat beli", layar)    # klaim pengalaman dibuang

    def test_ganti_hook_stabil_walau_naskah_dikirim_ulang(self):
        n = A.naskah_lokal(PRODUK, ["g1"], "fitur")
        b = A.pakai_hook(n, 2)
        self.assertEqual(b["segmen"][0]["teks_layar"], n["hook_varian"][2]["teks_layar"])
        self.assertEqual(b["segmen"][1:], n["segmen"][1:])
        ulang, _ = A.bersihkan_naskah(A.ke_bentuk_ai(b), PRODUK, ["g1"])
        self.assertEqual([v["teks_layar"] for v in ulang["hook_varian"]],
                         [v["teks_layar"] for v in n["hook_varian"]])
        self.assertEqual(A.pakai_hook(ulang, 1)["segmen"][0]["teks_layar"], n["hook_varian"][1]["teks_layar"])


MUSIK = {"id": "m1", "jenis": "audio", "nama": "lagu santai", "durasi": 10.0, "ada_suara": True}


class Musik(unittest.TestCase):
    def test_redam_saat_narasi_dan_selang_dekat_digabung(self):
        k = A.keyframe_redam([(60, 120), (125, 200), (400, 450)], 600, 30)
        nilai = {t["t"]: t["v"] for t in k}
        self.assertEqual(k[0], {"t": 0, "v": A.MUSIK_DASAR})
        self.assertEqual(nilai[60], A.MUSIK_REDAM)
        self.assertEqual(nilai[200], A.MUSIK_REDAM)          # 120..125 digabung, tidak naik
        self.assertNotIn(120, nilai)
        self.assertEqual(nilai[208], A.MUSIK_DASAR)          # naik seperempat detik sesudahnya
        self.assertEqual(nilai[400], A.MUSIK_REDAM)
        self.assertEqual([t["t"] for t in k], sorted({t["t"] for t in k}))   # waktu naik terus, tanpa ganda

    def test_narasi_sejak_detik_nol(self):
        k = A.keyframe_redam([(0, 90)], 300, 30)
        self.assertEqual(k[0], {"t": 0, "v": A.MUSIK_REDAM})

    def test_musik_pendek_diulang_dan_dipangkas(self):
        ops = A.operasi_musik(MUSIK, 30, 750, [(30, 120)], 30)   # video 25 dtk, musik 10 dtk
        self.assertEqual([(o["mulai"], o["durasi"]) for o in ops], [(30, 300), (330, 300), (630, 150)])
        self.assertEqual(ops[0]["fade_masuk"], 15)
        self.assertEqual((ops[0]["fade_keluar"], ops[-1]["fade_keluar"]), (0, 30))
        self.assertEqual(ops[0]["keyframe"]["volume"][1]["v"], A.MUSIK_REDAM)   # narasi di awal: langsung redam
        self.assertEqual(ops[1]["keyframe"]["volume"], [{"t": 0, "v": A.MUSIK_DASAR}])


class Subtitle(unittest.TestCase):
    def test_subtitle_dari_teks_narasi_sepanjang_suaranya(self):
        seg = [{"jenis": "hook", "narasi": "HP kamu sering lowbat pas lagi di jalan?"},
               {"jenis": "fitur", "narasi": "Bisa isi dua HP sekaligus."}]
        nar = {0: {"durasi": 3.0}, 1: {"durasi": 2.0}}
        pot = A.potongan_subtitle(seg, nar, [0, 100], 30)
        teks = " ".join(p["teks"] for p in pot)
        self.assertEqual(teks, "HP kamu sering lowbat pas lagi di jalan? Bisa isi dua HP sekaligus.")
        self.assertTrue(all(len(p["teks"].split()) <= 5 for p in pot))
        kedua = next(p for p in pot if p["teks"].startswith("Bisa"))
        self.assertEqual(kedua["mulai"], 100)                 # kalimat adegan berikut mulai bersama adegannya
        self.assertLessEqual(max(p["mulai"] + p["durasi"] for p in pot if p["mulai"] < 100), 100)

    def test_susun_dengan_musik_dan_subtitle(self):
        n = A.naskah_lokal(PRODUK, ["g1"], "fitur")
        nar = {k: {"id": f"n{k}", "jenis": "audio", "nama": "n", "durasi": 2.0, "ada_suara": True}
               for k in range(len(n["segmen"]))}
        ops = A.susun_operasi(DOK, n, [FOTO], PRODUK, narasi_bahan=nar, musik=MUSIK, subtitle=True)
        musik = [o for o in ops if o["kelompok"] == "Musik"]
        self.assertTrue(musik and all(o["jenis"] == "audio" and "keyframe" in o for o in musik))
        sub = [o for o in ops if o["jenis"] == "subtitle"]
        self.assertEqual(len(sub), 1)
        self.assertTrue(sub[0]["potongan"])
        total = max(o["mulai"] + o["durasi"] for o in ops if o["jenis"] == "klip")
        self.assertEqual(sum(o["durasi"] for o in musik), total)


HALAMAN = """Beranda > Elektronik > Powerbank
🔥 Powerbank Mini 10000mAh Fast Charging 22.5W Ultra Slim
4.9 ★ 2,1RB Penilaian 10RB+ Terjual
Rp129.000
Rp89.000
-31%
Gratis Ongkir ke seluruh Indonesia
Dikirim dari Jakarta Barat
Deskripsi Produk
✅ Bisa isi dua HP sekaligus
✅ Ukuran seukuran kartu ATM, muat di saku
• Ada lampu senter kecil
- Dijamin ampuh 100% awet selamanya
Kapasitas: 10000mAh
Berat: 180 gram
Chat penjual via WA 081234567890
"""


class BacaTeksProduk(unittest.TestCase):
    def test_baca_lokal_dari_halaman_toko(self):
        p = A.baca_teks_lokal(HALAMAN)
        self.assertEqual(p["nama"], "Powerbank Mini 10000mAh Fast Charging 22.5W Ultra Slim")
        self.assertEqual((p["harga"], p["harga_coret"]), (89000, 129000))
        self.assertEqual(p["fitur"][:3], ["Bisa isi dua HP sekaligus", "Ukuran seukuran kartu ATM, muat di saku",
                                          "Ada lampu senter kecil"])
        self.assertIn("Kapasitas 10000mAh", p["fitur"])
        teks = " ".join(p["fitur"])
        self.assertNotIn("Dijamin", teks)                   # klaim penjual tidak dibawa
        self.assertNotIn("0812", teks)                      # nomor kontak tidak dibawa
        self.assertNotIn("Ongkir", teks)

    def test_harga_ribuan_dan_satuan_rb(self):
        self.assertEqual(A.harga_di_teks("Rp 45.000 atau Rp45rb, coret Rp 1,2jt"), [45000, 1200000])

    def test_harga_ai_yang_tidak_tertulis_diganti(self):
        jawab = {"nama": "Powerbank Mini 10000mAh", "harga": 79000, "harga_coret": 129000,
                 "fitur": ["Isi dua HP sekaligus", "Dijamin awet selamanya"], "untuk_siapa": "anak kos"}
        with mock.patch("app.services.penyedia_ai.ada_ai", return_value=True), \
             mock.patch("app.services.penyedia_ai.tanya", return_value=(jawab, "m", {})):
            p, sumber, catatan = A.baca_teks_produk(HALAMAN)
        self.assertEqual(sumber, "ai")
        self.assertEqual((p["harga"], p["harga_coret"]), (89000, 129000))
        self.assertEqual(p["fitur"], ["Isi dua HP sekaligus"])
        self.assertEqual(p["untuk_siapa"], "anak kos")
        self.assertTrue(catatan)


class BatasKata(unittest.TestCase):
    def test_waktu_dari_suara_microsoft_bila_jumlah_kata_cocok(self):
        seg = [{"jenis": "hook", "narasi": "Bisa isi dua HP."}]
        batas = {0: [{"w": "Bisa", "s": 0.1, "e": 0.3}, {"w": "isi", "s": 0.35, "e": 0.5},
                     {"w": "dua", "s": 0.9, "e": 1.1}, {"w": "HP", "s": 1.2, "e": 1.6}]}
        pot = A.potongan_subtitle(seg, {0: {"durasi": 2.0}}, [30], 30, batas)
        kata = pot[0]["kata"]
        self.assertEqual(pot[0]["mulai"], 30 + 3)               # 0,1 dtk -> bingkai 3 sesudah adegan
        self.assertEqual([k["w"] for k in kata], ["Bisa", "isi", "dua", "HP."])   # tanda baca naskah tetap
        self.assertEqual(kata[2]["t"], 27 - 3)                  # 0,9 dtk = bingkai 27, relatif ke awal potongan

    def test_jumlah_tidak_cocok_jatuh_ke_perkiraan(self):
        w = A._waktu_kata(["a", "bb", "c."], [{"s": 0, "e": 1}], 3.0)
        self.assertEqual(len(w), 3)
        self.assertAlmostEqual(w[-1][1], 3.0)


class GayaToko(unittest.TestCase):
    def test_warna_tidak_sah_diganti_bawaan(self):
        g = A.gaya_dari_payload({"warna_harga": "#00aa00", "warna_ajakan": "merah", "lain": "x"})
        self.assertEqual(g["warna_harga"], "#00AA00")
        self.assertEqual(g["warna_ajakan"], A.WARNA_AJAKAN)
        self.assertNotIn("lain", g)

    def test_simpan_timpa_dan_hapus_per_profil(self):
        simpanan = {}
        with mock.patch("app.repos.settings.get", side_effect=lambda k, d="": simpanan.get(k, d)), \
             mock.patch("app.repos.settings.set_value", side_effect=lambda k, v: simpanan.__setitem__(k, v)):
            A.simpan_gaya(1, {"nama": "Toko Ceria", "warna_harga": "#123456"})
            A.simpan_gaya(1, {"nama": "toko ceria", "warna_harga": "#654321", "platform": "shopee"})
            A.simpan_gaya(2, {"nama": "Lain"})
            self.assertEqual([(g["nama"], g["warna_harga"], g["platform"]) for g in A.daftar_gaya(1)],
                             [("toko ceria", "#654321", "shopee")])
            self.assertEqual(A.hapus_gaya(1, "TOKO CERIA"), [])
            self.assertEqual(len(A.daftar_gaya(2)), 1)
            with self.assertRaises(A.GagalAffiliate):
                A.simpan_gaya(1, {"nama": " "})

    def test_warna_toko_dipakai_di_animasi(self):
        n = A.naskah_lokal(PRODUK, ["g1"], "fitur")
        gv = A.gaya_dari_payload({"warna_harga": "#111111", "warna_ajakan": "#222222", "warna_sorot": "#333333"})
        ops = {o.get("komponen"): o for o in A.susun_operasi(DOK, n, [FOTO], PRODUK, gaya_visual=gv)}
        self.assertEqual(ops["ko_kartu_harga"]["props"]["warna"], "#111111")
        self.assertEqual(ops["ko_ajakan_beli"]["props"]["warna"], "#222222")
        self.assertEqual(ops["ko_judul_kinetik"]["props"]["sorot"], "#333333")


LOGO = {"id": "lg", "jenis": "gambar", "nama": "logo toko", "durasi": None, "lebar": 500, "tinggi": 500,
        "fps": None, "ada_suara": False}


class Logo(unittest.TestCase):
    def test_logo_di_pojok_kanan_atas_dalam_kanvas(self):
        u = A.ubah_logo({"lebar": 1080, "tinggi": 1920}, LOGO)
        # kotak dasar 1080x1080 di tengah; logo 16% lebar = 172,8 px
        self.assertAlmostEqual(u["skala"], 0.16, places=3)
        fw = 1080 * u["skala"]
        kanan = 540 + u["x"] + fw / 2
        atas = 960 + u["y"] - fw / 2
        self.assertAlmostEqual(kanan, 1080 - 0.04 * 1080, delta=1)
        self.assertAlmostEqual(atas, 0.08 * 1920, delta=1)

    def test_susun_dengan_logo(self):
        n = A.naskah_lokal(PRODUK, ["g1"], "fitur")
        ops = A.susun_operasi(DOK, n, [FOTO], PRODUK, logo=LOGO)
        logo = next(o for o in ops if o["jenis"] == "logo")
        total = max(o["mulai"] + o["durasi"] for o in ops if o["jenis"] == "klip")
        self.assertEqual((logo["mulai"], logo["durasi"], logo["bahan"]), (0, total, "lg"))


class UjiAb(unittest.TestCase):
    def test_catat_isi_tangan_dan_ringkasan_juara(self):
        simpanan = {}
        with mock.patch("app.repos.settings.get", side_effect=lambda k, d="": simpanan.get(k, d)), \
             mock.patch("app.repos.settings.set_value", side_effect=lambda k, v: simpanan.__setitem__(k, v)):
            A.catat_uji(1, {"proyek_id": "mt_a", "produk": "Powerbank", "varian": "A", "hook": "Cek dulu"})
            A.catat_uji(1, {"proyek_id": "mt_b", "produk": "Powerbank", "varian": "B", "hook": "3 alasan"})
            A.catat_uji(1, {"proyek_id": "mt_a", "tayangan": 1200, "tanggal_unggah": "2026-12-26"})
            A.catat_uji(1, {"proyek_id": "mt_b", "tayangan": 3400, "tanggal_unggah": "kemarin"})
            d = A.daftar_uji(1)
            a = next(x for x in d if x["proyek_id"] == "mt_a")
            self.assertEqual((a["hook"], a["tayangan"], a["tanggal_unggah"]), ("Cek dulu", 1200, "2026-12-26"))
            self.assertEqual(next(x for x in d if x["proyek_id"] == "mt_b")["tanggal_unggah"], "")
            r = A.ringkas_uji(d)
            self.assertEqual(r[0]["juara"], {"varian": "B", "hook": "3 alasan", "tayangan": 3400})
            self.assertEqual(A.hapus_uji(1, "mt_a")[0]["proyek_id"], "mt_b")
            self.assertEqual(A.daftar_uji(2), [])


class Pekerjaan(unittest.TestCase):
    def _jalankan(self, payload=None, ai=None):
        ctx = mock.Mock(cancelled=False, payload={
            "proyek_id": "mt_x", "profil_id": 1, "bahan": ["g1", "v1"], "narasi": False,
            "produk": {"nama": "Powerbank Mini", "harga": 89000, "fitur": ["Bisa isi dua HP"]},
            **(payload or {})})
        bahan = {"g1": FOTO, "v1": PERSONA, "m1": MUSIK, "lg": LOGO}
        with mock.patch.object(A.repo, "ambil_proyek", return_value={"dokumen": DOK}), \
             mock.patch.object(A.repo, "ambil_bahan", side_effect=lambda pid, bid: bahan.get(bid)), \
             mock.patch("app.services.penyedia_ai.ada_ai", return_value=ai is not None), \
             mock.patch("app.montase.komponen.setelan_koneksi", return_value=""), \
             mock.patch.object(A, "naskah_ai", side_effect=ai or AssertionError):
            return A.run_affiliate(ctx)

    def test_tanpa_ai_templat_lokal(self):
        h = self._jalankan()
        self.assertEqual(h["sumber"], "lokal")
        self.assertTrue(h["operasi"])
        self.assertTrue(any("harga" in p for p in h["peringatan"]))

    def test_ai_gagal_tetap_ada_draf(self):
        h = self._jalankan(ai=RuntimeError("kuota habis"))
        self.assertEqual(h["sumber"], "lokal")
        self.assertTrue(any("AI tidak menjawab" in p for p in h["peringatan"]))

    def test_tempelan_claude_dipakai(self):
        tempel = '```json\n{"hook": {"teks_layar": "Lowbat lagi?", "narasi": "HP lowbat lagi?"}, "fitur": []}\n```'
        h = self._jalankan({"naskah_tempel": tempel})
        self.assertEqual(h["model"], "Claude.ai")
        self.assertEqual(h["naskah"]["segmen"][0]["teks_layar"], "Lowbat lagi?")

    def test_musik_bukan_suara_dilewati_dengan_peringatan(self):
        h = self._jalankan({"musik": "g1"})
        self.assertFalse(any(o["kelompok"] == "Musik" for o in h["operasi"]))
        self.assertTrue(any("Musik latar" in p for p in h["peringatan"]))
        h = self._jalankan({"musik": "m1", "subtitle": True})
        self.assertTrue(any(o["kelompok"] == "Musik" for o in h["operasi"]))
        self.assertTrue(any("Subtitle dibuat dari narasi" in p for p in h["peringatan"]))   # narasi mati

    def test_logo_dari_gaya_visual(self):
        h = self._jalankan({"gaya_visual": {"warna_harga": "#123456", "logo": "lg"}})
        self.assertTrue(any(o["jenis"] == "logo" for o in h["operasi"]))
        h = self._jalankan({"logo": "v1"})
        self.assertTrue(any("Logo toko" in p for p in h["peringatan"]))

    def test_naskah_lama_dan_hook_ke_tanpa_ai(self):
        awal = self._jalankan()
        h = self._jalankan({"naskah": awal["naskah"], "hook_ke": 1}, ai=AssertionError("tidak boleh dipanggil"))
        self.assertEqual(h["naskah"]["segmen"][0]["teks_layar"], awal["hook_varian"][1]["teks_layar"])
        self.assertEqual(h["hook_ke"], 1)


if __name__ == "__main__":
    unittest.main()
