# JOB-6: Video affiliate gratis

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

## Variasi hook untuk uji A/B

Setiap naskah membawa sampai tiga hook (`hook_varian`): dari AI (hook utama +
`hook_alternatif`, dibersihkan dari klaim) dan ditambal templat lokal dari gaya
lain. Di panel, "Variasi hook" menukar pembuka tanpa menulis ulang naskah:
naskah dikirim balik (`naskah` + `hook_ke`) dan diperiksa ulang
`bersihkan_naskah`. Varian A selalu di depan (`ke_bentuk_ai`), jadi `hook_ke`
menunjuk varian yang sama walau naskah sudah pernah ditukar.

## Pabrik dari kode (tools/pabrik_affiliate.py)

Satu `produk.json` berisi banyak produk -> proyek Montase dan MP4 per produk
per varian hook, lewat server lokal yang sedang jalan. Operasi diterapkan
dengan `model/usulan.js` editor lewat Node (`tools/terapkan_usulan.mjs`), bukan
salinan logikanya. Contoh berkas: `tools/contoh_produk_affiliate.json`.
Judul/caption/tagar ditulis ke `hasil-affiliate/<produk>-<A|B|C>.txt`, ringkasan
ke `ringkasan.json`. Tidak mengunggah apa pun.

    ./start-backend.sh
    python3 tools/pabrik_affiliate.py produk.json            # susun + render
    python3 tools/pabrik_affiliate.py produk.json --tanpa-render

Butuh repo (bukan aplikasi exe) karena memakai `frontend/src` dan Node.

## Musik latar, subtitle, dan tanda visual AI (24 Des 2026)

- **Musik latar**: pilih berkas suara dari Bahan saya (panel) atau `"musik"` di
  produk.json. Volume dasar 0,3, turun ke 0,1 selama narasi dengan ramp 0,25
  detik (keyframe `volume`, `keyframe_redam`); selang narasi yang berdekatan
  digabung; musik pendek diulang, fade masuk 0,5 dan keluar 1 detik. Operasi
  `audio` kini membawa `durasi`, `potong_awal`, `volume`, `keyframe`, `fade_*`.
- **Subtitle dari narasi**: dari TEKS narasi, bukan Whisper (teksnya sudah
  diketahui). Waktu kata sebanding panjang huruf di sepanjang berkas suaranya,
  dipotong dengan `subtitle.potong`. Operasi baru `subtitle {potongan}` memakai
  `pasangSubtitle` editor. Bawaan menyala di panel dan batch.
- **Tanda visual AI**: klip dari Hugging Face mendapat penanda `asal_ai.json`
  di folder turunan bahannya; sidecar ekspor mencatat `visual_sintetis`, dan
  `unggah.label_sintetis` menyalakan label konten sintetis YouTube untuk itu,
  sama seperti suara TTS.

## Isi otomatis dari halaman toko (24 Des 2026)

"Isi otomatis dari halaman toko" di tab Affiliate dan `"teks_halaman"` di
produk.json: teks yang disalin dari halaman produk Shopee/TikTok Shop menjadi
nama, harga, harga coret, fitur, dan target pembeli (`baca_teks_produk`).
AI dipakai bila ada, tetapi harganya harus tertulis di teks; tanpa AI dibaca
lokal (poin daftar dan baris "Kunci: nilai", harga termurah dan termahal).
Baris jualan (terjual, ongkir, kontak, remah halaman) dan klaim penjual
("dijamin", "100%", "terbaik") tidak dibawa. Hanya mengisi form; isian yang
sudah diketik tidak ditimpa.

## Waktu subtitle, lencana AI, gaya toko (24 Des 2026)

- **Waktu subtitle dari suara Microsoft**: `tts._synthesize_edge` kini meminta
  batas kata (`boundary="WordBoundary"`) dan menyimpannya di
  `narasi_<kunci>.kata.json` di samping WAV. Subtitle narasi memakai waktu itu
  bila jumlah katanya cocok dengan naskah (teks naskah yang tampil, termasuk
  tanda baca); selain itu, dan untuk Piper, tetap perkiraan. Berkas batas kata
  ikut terhapus bersama narasinya.
- **Lencana di Klip jadi**: "Visual AI" (klip memakai video Hugging Face) atau
  "Suara AI" (narasi TTS), dengan keterangan bahwa label konten sintetis
  menyala saat diunggah.
- **Gaya visual per toko**: warna harga, ajakan, sorot hook, dan teks hook
  disimpan dengan nama toko (`affiliate.gaya.<profil>` di setelan, paling
  banyak 30). Di panel: "Gaya visual toko"; di batch: `"toko": "<nama>"` atau
  `"gaya_visual": {...}`. Warna yang tidak sah diganti bawaan.

## Logo toko dan catatan uji A/B (24 Des 2026)

- **Logo toko**: gambar dari Bahan saya dipilih di "Gaya visual toko" dan
  ikut tersimpan bersama gayanya. Susun menambah lajur video sendiri berisi
  logo di pojok kanan atas (lebar 16% kanvas, tepi 4%, 8% dari atas supaya
  tidak tertutup ikon aplikasi, opasitas 0,92), sepanjang video. Di batch:
  `"logo": "logo/toko.png"` per produk atau di setelan umum. Bahan yang bukan
  gambar dilewati dengan peringatan.
- **Catatan uji A/B**: satu baris per proyek varian (produk, huruf varian,
  hook, platform), disimpan di setelan `affiliate.uji.<profil>` (paling banyak
  500). Tanggal unggah dan jumlah tayangan **diketik sendiri** oleh pemilik;
  OmniClip tidak membaca akun TikTok atau Shopee. Ringkasan menunjuk varian
  dengan tayangan terbanyak per produk, hanya dari baris yang sudah diisi. Di
  panel: tombol "Catat untuk uji A/B" sesudah susun, dan daftar lipat
  "Catatan uji A/B". Batch mencatat setiap varian yang dibuatnya.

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
| Variasi hook A/B (backend + panel) | ✅ teruji (24 Des 2026) |
| Pabrik dari kode | ✅ uji nyata di server lokal tanpa render: 2 produk -> 5 proyek (3 + 2 varian), caption .txt dan ringkasan.json; produk.json yang salah ditolak sebelum apa pun dibuat |
| Musik latar, subtitle narasi, tanda visual AI | ✅ teruji; batch nyata: musik 8 detik diulang tiga kali menutup video, dipangkas di ujung |
| Isi otomatis dari halaman toko | ✅ teruji; batch nyata dari teks halaman botol: nama, harga Rp49.000 coret Rp75.000, 4 fitur, klaim "Dijamin original" tidak terbawa |
| Waktu subtitle dari suara, lencana AI, gaya toko | ✅ teruji; batch nyata dengan gaya "Toko Ceria": warna harga, ajakan, dan sorot hook terpakai di animasi |
| Logo toko, catatan uji A/B | ✅ teruji (38 tes affiliate, 137 tes frontend); batch nyata: 2 varian dengan lajur logo di pojok kanan atas, keduanya tercatat, tayangan yang diisi menunjuk varian B sebagai juara |
| Render contoh video | ⛔ Chrome Headless Shell tidak bisa diunduh di lingkungan pengembangan (host diblokir); render perlu diuji di komputer pemilik. Suara Microsoft juga tidak terjangkau di sana. |

## Uji pemilik (di laptop, dari cabang `pabrik-affiliate`)

Nomor sendiri supaya tidak bentrok dengan UJI-LANGSUNG di cabang lain.

- **A1** Montase > proyek 9:16 > tab Affiliate: isi produk, pilih 2 foto + 1
  klip, Susun. Usulan bergaris putus muncul: hook, fitur, kartu harga, ajakan,
  label AI. Terima semua, putar pratinjau: foto bergerak pelan, kartu harga
  menampilkan coret dan persen diskon.
- **A2** Narasi terdengar (suara Microsoft butuh internet; Piper butuh dipasang
  dulu di Studio Klip).
- **A3** Ekspor: MP4 muncul di Klip jadi, durasi sekitar 15-25 detik.
- **A4** Variasi hook: tekan "Pakai" pada varian B; usulan diganti, hanya
  pembukanya yang berubah.
- **A5** Mode Claude.ai: salin permintaan, tempel di Claude.ai, tempel
  balasannya, Susun. Sumber usulan tertulis AI.
- **A6** Klip AI gratis: pilih foto, Buat klip AI. Tunggu antrean Hugging Face;
  klip "Video AI - ..." muncul di Bahan saya. Ulangi sampai jatah habis: pesan
  jatah GPU habis harus jelas.
- **A8** Pilih musik latar dan centang subtitle, Susun, putar: musik mengecil
  saat narasi, subtitle muncul mengikuti narasi.
- **A9** Ekspor video yang memakai klip AI, lalu unggah ke YouTube (privat):
  label "konten diubah atau sintetis" menyala.
- **A10** Salin teks halaman produk sungguhan dari Shopee atau TikTok Shop, tempel
  di "Isi otomatis", periksa nama, harga, dan fitur yang terisi.
- **A11** Simpan gaya toko dengan warna sendiri, susun lagi: kartu harga,
  tombol ajakan, dan sorot hook memakai warnanya. Di Klip jadi, video yang
  memakai klip AI berlencana "Visual AI".
- **A12** Pilih logo toko di "Gaya visual toko", simpan, susun: logo kecil
  di pojok kanan atas sepanjang video, tidak tertutup ikon TikTok.
- **A13** Sesudah susun, tekan "Catat untuk uji A/B". Gandakan proyek, pakai
  varian B, catat lagi. Isi tanggal dan tayangan di "Catatan uji A/B": varian
  dengan tayangan terbanyak disebut sebagai juara.
- **A7** `python3 tools/pabrik_affiliate.py tools/contoh_produk_affiliate.json`
  dengan foto sendiri: MP4 per varian di Klip jadi, caption di hasil-affiliate.

## Bentrok dengan cabang lain (diperiksa 24 Des 2026, `git merge-tree`)

- `peningkatan-klip`: tidak bentrok.
- `claude/ecstatic-davinci-scqbbm` (JOB-5, PR #13): dua bentrok kecil. `CLAUDE.md`
  (dua baris peta dokumen, pakai keduanya) dan `model/usulan.js` kasus `klip`:
  di sana ada pembantu `letak(op)` yang sudah meneruskan `keyframe`; pakai
  `...letak(op)` di kasus `klip` dan buang baris `if (op.keyframe)` dari cabang ini. Daftar impor dari `suntingan.js` digabung (cabang ini menambah `pasangSubtitle` dan `tambahLajur` untuk logo, di sana `tambahLajur`, `tambahPenanda`, `ubahLajur`). `services/unggah.py` tergabung otomatis.

## Berikutnya

- Jalankan `npm test`, `npm run lint`, `npm run build`, dan render satu contoh.
- Ide lanjutan: pengingat jadwal unggah per varian; ekspor catatan uji A/B ke
  CSV; menyarankan gaya hook dari varian yang paling sering menang.
