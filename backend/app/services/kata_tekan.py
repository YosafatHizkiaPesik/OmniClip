"""
Kata penting di subtitle: satu kata per baris yang diberi warna dan ukuran lain.

Inilah ciri paling mudah dikenali dari klip yang disunting tangan: di antara
kata putih ada SATU kata kuning yang sedikit lebih besar — angkanya, kata
yang mengejutkan, atau kata yang ditekankan pembicaranya. Mata penonton
melompat ke kata itu dulu, dan dari situ menangkap inti barisnya walau tidak
membaca seluruhnya. Sorotan karaoke tidak melakukannya: ia berpindah ke setiap
kata tanpa membedakan mana yang penting.

Seperti fitur otomatis lain di OmniClip, hasilnya USULAN: tanda `tekan` pada
kata, yang tampil di Studio dan bisa dinyalakan atau dimatikan per kata.
Penandanya disimpan di kata itu sendiri (`{"w", "s", "e", "tekan": True}`),
jadi ia ikut ke mana pun katanya pergi — pemangkasan baris, sensor, dan
penyelarasan teks hasil suntingan (`subtitles.reconcile_words` mempertahankan
kunci lain saat jumlah katanya sama).

Pemilihannya dari bukti di kalimat itu sendiri, tanpa model bahasa:

- **angka dan uang** ("10 juta", "Rp", "persen"): hampir selalu inti barisnya;
- **kata kuat** dari daftar kecil yang dipakai pembuat klip Indonesia
  (gila, parah, rahasia, gratis, bangkrut, ...) dan padanannya dalam bahasa
  Inggris;
- **kata yang sedang ditekankan**: kata sesudah "paling"/"sangat"/"super",
  atau sebelum "banget" — penekanan yang diucapkan, bukan ditebak;
- **lonjakan suara** pada kata itu bila jejak energinya tersedia;
- kata isi yang panjang sebagai penentu seri.

Paling banyak satu kata per baris (dua untuk baris panjang), dan tidak lebih
dari separuh baris klip. Bila semua baris punya kata berwarna, tidak ada lagi
yang menonjol — kata penting yang terlalu banyak sama saja dengan tidak ada.
"""

from __future__ import annotations

import re
from typing import Optional

# Ambang skor untuk ditandai. Satu bukti kuat (angka, kata kuat) cukup; kata
# yang hanya panjang tidak pernah lolos sendirian.
AMBANG = 2.0
# Porsi baris yang paling banyak boleh punya kata penting.
PORSI_BARIS_MAKS = 0.5
# Baris sepanjang ini boleh punya dua kata penting.
KATA_BARIS_DUA = 7

_PINGGIR = " \t.,!?;:…\"'`“”‘’()[]{}-–—"

# Kata fungsi: tidak pernah penting, betapa pun panjang atau kerasnya.
STOP = {
    # Indonesia
    "yang", "dan", "di", "ke", "dari", "untuk", "dengan", "ini", "itu", "ada",
    "aku", "saya", "gue", "gua", "gw", "lu", "lo", "loe", "kamu", "kita", "kami",
    "mereka", "dia", "ia", "nya", "juga", "aja", "saja", "sih", "dong", "deh",
    "kok", "lah", "kan", "ya", "iya", "nah", "oh", "ah", "eh", "tuh", "nih",
    "terus", "trus", "lalu", "jadi", "tapi", "tetapi", "atau", "kalau", "kalo",
    "karena", "soalnya", "gitu", "begitu", "kayak", "seperti", "sama", "buat",
    "pada", "dalam", "akan", "udah", "sudah", "lagi", "masih", "bisa", "mau",
    "harus", "punya", "pas", "waktu", "kapan", "mana", "apa", "siapa", "gimana",
    "bagaimana", "kenapa", "mengapa", "adalah", "ialah", "yaitu", "bahwa",
    "emang", "memang", "banget", "sangat", "paling", "super", "sekali", "amat",
    "tadi", "nanti", "kemarin", "sekarang", "pokoknya", "intinya", "kayaknya",
    "orang", "hal", "sesuatu", "semua", "setiap", "tiap", "cuma", "hanya",
    "nggak", "enggak", "gak", "ga", "tidak", "tak", "bukan", "belum",
    # Inggris
    "the", "a", "an", "and", "or", "but", "to", "of", "in", "on", "at", "for",
    "with", "is", "are", "was", "were", "be", "been", "it", "this", "that",
    "i", "you", "he", "she", "we", "they", "my", "your", "so", "like", "just",
    "very", "really", "do", "did", "does", "have", "has", "had", "not", "no",
}

# Kata yang membuat kata SESUDAHNYA ditekankan, dan yang membuat kata
# SEBELUMNYA ditekankan.
PENEKAN_SESUDAH = {"paling", "sangat", "super", "amat", "begitu", "terlalu", "so", "very", "most"}
PENEKAN_SEBELUM = {"banget", "bgt", "sekali", "parah", "abis"}

KATA_KUAT = {
    # Kejutan dan penilaian
    "gila", "gilak", "parah", "anjir", "anjay", "astaga", "wow", "sumpah",
    "serius", "beneran", "ternyata", "akhirnya", "langsung", "tiba-tiba",
    "mantap", "keren", "hebat", "luar", "biasa", "sempurna", "hancur",
    "rusak", "gagal", "berhasil", "sukses", "menang", "kalah", "juara",
    # Uang dan nilai
    "uang", "duit", "cuan", "gaji", "kaya", "miskin", "bangkrut", "utang",
    "hutang", "untung", "rugi", "gratis", "mahal", "murah", "modal", "omzet",
    "juta", "jutaan", "miliar", "milyar", "triliun", "ribu", "ratus", "persen",
    # Bahaya dan rahasia
    "rahasia", "bahaya", "berbahaya", "takut", "ngeri", "seram", "mati",
    "meninggal", "kecelakaan", "penjara", "polisi", "viral", "skandal",
    "bohong", "jujur", "fakta", "salah", "benar", "wajib", "jangan", "stop",
    "dilarang", "terlarang", "pertama", "terakhir", "satu-satunya",
    "terbaik", "terburuk", "terbesar", "terkecil", "tercepat", "termahal",
    "termurah", "terkaya", "tersulit", "terparah", "terlucu",
    # Inggris
    "never", "always", "best", "worst", "crazy", "insane", "money", "secret",
    "free", "million", "millions", "billion", "biggest", "first", "last",
    "only", "dead", "die", "rich", "broke", "huge", "massive", "impossible",
    "wrong", "right", "truth", "lie", "danger", "dangerous", "illegal",
}

_ANGKA_KATA = {"satu", "dua", "tiga", "empat", "lima", "enam", "tujuh",
               "delapan", "sembilan", "sepuluh", "sebelas", "seratus",
               "seribu", "sejuta", "puluh", "belas", "ratus", "ribu", "juta",
               "miliar", "milyar", "triliun"}
_ANGKA = re.compile(r"\d")
_UANG = re.compile(r"^(rp|idr|usd|\$|€|£)", re.I)


def _dasar(token: str) -> str:
    return (token or "").strip(_PINGGIR).lower()


def skor(tokens: list[str], i: int, energi_z: Optional[float] = None) -> tuple[float, str]:
    """Skor kata ke-`i` di barisnya, dan alasan terkuatnya."""
    kata = _dasar(tokens[i])
    if not kata or kata in STOP:
        return 0.0, ""
    nilai, alasan = 0.0, ""

    def tambah(n: float, a: str) -> None:
        nonlocal nilai, alasan
        if n > 0 and (not alasan or n >= 2.0):
            alasan = alasan or a
        nilai += n

    if _ANGKA.search(kata) or _UANG.match(kata) or kata.endswith("%"):
        tambah(3.0, "angka")
    elif kata in _ANGKA_KATA:
        tambah(2.5, "angka")
    if kata in KATA_KUAT:
        tambah(2.0, "kata_kuat")
    sebelum = _dasar(tokens[i - 1]) if i > 0 else ""
    sesudah = _dasar(tokens[i + 1]) if i + 1 < len(tokens) else ""
    if sebelum in PENEKAN_SESUDAH or sesudah in PENEKAN_SEBELUM:
        tambah(2.0, "ditekankan")
    if energi_z is not None and energi_z >= 1.5:
        tambah(1.0, "suara_keras")
    if len(kata) >= 7:
        tambah(0.5, "kata_isi")
    return nilai, alasan


def _energi_di(energi: Optional[list[float]], langkah: float, s: float, e: float) -> Optional[float]:
    if not energi:
        return None
    a = max(0, int(s / langkah))
    b = min(len(energi), max(a + 1, int(e / langkah) + 1))
    if a >= len(energi):
        return None
    return max(energi[a:b])


def tandai(lines: list[dict], *, energi_z: Optional[list[float]] = None,
           langkah: float = 1.0) -> list[dict]:
    """
    Baris baru dengan kata penting bertanda `tekan: True`.

    Tanda lama dihapus lebih dulu, jadi memanggil ini berulang memberi hasil
    yang sama. `energi_z` opsional: skor-z kekerasan suara per `langkah` detik
    dalam waktu yang SAMA dengan kata-katanya.
    """
    calon: list[tuple[float, int, int]] = []      # (skor, baris, kata)
    keluar: list[dict] = []
    for bi, line in enumerate(lines or []):
        words = [{k: v for k, v in w.items() if k != "tekan"} for w in (line.get("words") or [])]
        keluar.append({**line, "words": words} if line.get("words") is not None else dict(line))
        tokens = [str(w.get("w") or "") for w in words]
        terbaik: list[tuple[float, int]] = []
        for ki in range(len(tokens)):
            ez = None
            try:
                ez = _energi_di(energi_z, langkah, float(words[ki]["s"]), float(words[ki]["e"]))
            except (KeyError, TypeError, ValueError):
                pass
            n, _ = skor(tokens, ki, ez)
            if n >= AMBANG:
                terbaik.append((n, ki))
        terbaik.sort(key=lambda x: (-x[0], x[1]))
        jatah = 2 if len(tokens) >= KATA_BARIS_DUA else 1
        for n, ki in terbaik[:jatah]:
            calon.append((n, bi, ki))

    # Batas porsi baris: yang terkuat menang.
    maks_baris = max(1, int(len(keluar) * PORSI_BARIS_MAKS + 0.5)) if keluar else 0
    dipilih_baris: set[int] = set()
    for n, bi, ki in sorted(calon, key=lambda x: (-x[0], x[1], x[2])):
        if bi not in dipilih_baris and len(dipilih_baris) >= maks_baris:
            continue
        dipilih_baris.add(bi)
        keluar[bi]["words"][ki]["tekan"] = True
    return keluar


def hapus(lines: list[dict]) -> list[dict]:
    """Semua tanda kata penting dibuang; sisanya utuh."""
    return [{**l, "words": [{k: v for k, v in w.items() if k != "tekan"}
                            for w in l["words"]]} if l.get("words") else dict(l)
            for l in (lines or [])]
