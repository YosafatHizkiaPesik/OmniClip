# JOB-5: Video affiliate gratis

Diminta pemilik 23 Desember 2026: "sistem yang bisa kita generate video
affiliate secara GRATIS". Dibangun di dalam Montase (sesuai K-1 di JOB-4),
di cabang `pabrik-affiliate`.

## Cara kerja

Tab **Affiliate** di panel Bahan Montase:

1. Pemilik mengisi nama produk, harga, harga coret, fitur (satu per baris),
   target pembeli, platform (TikTok Shop, Shopee, lainnya), dan teks ajakan.
2. Pemilik memilih foto produk dan klip persona (dari Flow, diimpor biasa) di
   Bahan saya.
3. Naskah: koneksi AI yang ada (Gemini berkuota gratis, OpenRouter gratis),
   atau salin-tempel ke Claude.ai, atau templat lokal tanpa AI.
4. Narasi dibacakan Piper atau suara Microsoft (`narasi.py`), keduanya gratis.
5. Hasilnya operasi usulan, sama dengan asisten penyunting: foto produk
   dengan zoom pelan, klip persona yang dilanjutkan dari titik terakhir, teks
   layar per fitur, judul kinetik untuk hook, kartu harga, ajakan beli, dan
   label "Dibuat dengan AI". Ditambah judul, caption, dan tagar siap salin.

Berkas: `backend/app/montase/affiliate.py`, `routers` di `montase/router.py`
(`POST /proyek/{id}/affiliate`, `POST /affiliate/permintaan-claude`),
`frontend/src/features/montase/editor/PanelAffiliate.jsx`, animasi bawaan
`KartuHarga.jsx`, `AjakanBeli.jsx`, `LabelAi.jsx`.

## Klip video AI gratis (montase/video_ai.py)

Di tab Affiliate ada bagian "Klip AI gratis dari foto": satu foto produk +
gerakan (memutar, mendekat, melayang, tangan mengambil) -> klip 1-5 detik lewat
Space ZeroGPU Hugging Face (`zerogpu-aoti/wan2-2-fp8da-aoti-faster`, Wan 2.2
cepat). Hasilnya masuk Bahan saya bernama "Video AI - ...".

- Kuota GPU harian (dokumentasi Hugging Face, diperiksa 23 Des 2026): 2 menit
  tanpa akun, 5 menit dengan token akun gratis, 40 menit PRO.
- Token disimpan di setelan `video_ai.hf_token` atau dibaca dari `HF_TOKEN`.
- Space bisa mati atau berubah; daftar Space ada di `PENYEDIA`, satu entri per
  Space. Galat kuota, antrean, Space mati, dan token ditolak diterjemahkan ke
  pesan yang jelas.
- Belum pernah dipanggil sungguhan: jaringan lingkungan pengembangan tidak
  menjangkau Hugging Face. Tes memakai klien tiruan.

## Pagar yang sengaja dipasang

- Kalimat testimoni palsu ("aku sudah coba", "jerawatku hilang") dan janji
  hasil ("dijamin ampuh", "turun 5 kg") dibuang dari naskah AI, dan pemilik
  diberi tahu (`periksa_klaim`).
- Angka harga hanya dari isian pemilik. Narasi atau caption AI yang menyebut
  angka lain diganti versi lokal.
- Tidak ada pengikisan halaman marketplace dan tidak ada unggah otomatis.

## Status

| Bagian | Status |
|---|---|
| Naskah lokal, AI, salin-tempel Claude.ai | ✅ 16 tes backend lulus (23 Des 2026) |
| Operasi usulan dan zoom foto | ✅ teruji di backend |
| Panel Affiliate, animasi baru, kamus id/en | ✅ 135 tes frontend lulus, lint bersih untuk berkas baru, build berhasil (23 Des 2026) |
| Uji ujung ke ujung di server lokal | ✅ impor 2 foto + 1 klip, naskah 6 adegan, 14 operasi, diterapkan `usulan.js` tanpa yang dilewati, dokumen 18,2 detik tersimpan |
| Klip video AI gratis | 🟨 dibangun dan teruji dengan klien tiruan; belum dipanggil ke Hugging Face sungguhan |
| Render contoh video | ⛔ Chrome Headless Shell tidak bisa diunduh di lingkungan pengembangan (host diblokir); render perlu diuji di komputer pemilik. Suara Microsoft juga tidak terjangkau di sana. |

## Berikutnya

- Jalankan `npm test`, `npm run lint`, `npm run build`, dan render satu contoh.
- Ide lanjutan: beberapa varian hook sekaligus untuk uji A/B, antrean banyak
  produk sekaligus, musik latar dari pustaka pemilik.
