"""
Teaser di awal klip: kalimat terkuat di dalam klip diputar lebih dulu.

Cara paling umum editor manusia membuat tiga detik pertama tidak bisa
dilewati: kalimat paling menarik di TENGAH klip ("ternyata dia rugi sepuluh
juta") dicuplik dan diputar di depan, lalu klipnya dimulai dari awal. Penonton
mendengar puncaknya dulu, dan bertahan untuk tahu bagaimana sampai ke sana.

OmniClip sudah memilih klip yang pembukanya kuat (`heuristics._hook_score`),
tapi hanya bisa memilih di antara pembuka yang MEMANG ada di rekaman. Teaser
tidak bergantung pada itu: pembukanya dipinjam dari dalam klip itu sendiri.

Secara teknis teaser hanyalah satu segmen tambahan di depan daftar segmen
klip — bentuk yang sudah dipakai klip bersambung — jadi subtitle, render, dan
linimasa tidak butuh apa pun yang baru. Dan seperti fitur otomatis lain,
hasilnya USULAN: Studio menampilkannya beserta alasannya, dan pengguna yang
memasangnya; menghapusnya cukup dengan menghapus segmen pertama.

Kalimat dinilai dari bukti di kalimat itu sendiri:

- pola hook yang sama dengan pemilih klip (pertanyaan, pengakuan, peringatan,
  kejutan; `heuristics.HOOK_RE`) dan tanda tanya;
- kata penting (angka, kata kuat, kata yang ditekankan; `kata_tekan.skor`);
- suara yang lebih keras dari kebiasaan klip itu;
- TAWA sesudahnya — kalimat yang membuat orang tertawa adalah punchline, dan
  punchline adalah teaser yang paling jujur;
- denda untuk kalimat yang dibuka kata penyambung ("jadi", "terus"): ia tidak
  berdiri sendiri di luar konteksnya.
"""

from __future__ import annotations

import re
from typing import Optional

# Panjang teaser yang wajar: cukup untuk satu gagasan, cukup pendek untuk tidak
# membocorkan seluruh klip.
DURASI_MIN = 1.2
DURASI_MAKS = 4.5
# Kalimat di awal klip bukan teaser — ia memang sudah pembukanya.
LEWATI_AWAL = 3.0
# Skor minimum. Di bawah ini tidak ada kalimat yang layak dipinjam, dan teaser
# yang lemah lebih buruk daripada tanpa teaser: ia memperpanjang klip tanpa
# menambah alasan untuk menonton.
AMBANG = 0.6
# Ruang di kedua ujung kalimat, supaya kata pertama dan terakhir tidak terpotong.
EMPUK_AWAL = 0.08
EMPUK_AKHIR = 0.18
# Jeda yang memecah kalimat bila tidak ada tanda baca.
JEDA_KALIMAT = 0.55
# Teaser yang sudah terpasang: segmen pertama sependek ini yang seluruhnya ada
# di dalam segmen lain klip yang sama.
TEASER_MAKS = 6.0

_AKHIR = (".", "!", "?", "…")
PENYAMBUNG = {
    "jadi", "terus", "trus", "lalu", "kemudian", "dan", "tapi", "tetapi",
    "makanya", "soalnya", "pokoknya", "nah", "yang", "karena", "kalau", "kalo",
    "sedangkan", "padahal", "apalagi", "berarti", "artinya", "oh", "iya", "ya",
    "eh", "so", "and", "but", "because",
}


def _pola_hook():
    """Pola hook pemilih klip, atau kosong bila modulnya tak bisa dimuat."""
    try:
        from .heuristics import HOOK_RE
        return HOOK_RE
    except Exception:                       # dependensi berat tidak tersedia
        return []


def peta_waktu(segments: list[dict]) -> list[tuple[float, float, float]]:
    """[(mulai_sumber, akhir_sumber, offset_klip)] untuk tiap segmen."""
    keluar, offset = [], 0.0
    for s in segments:
        a, b = float(s["start"]), float(s["end"])
        keluar.append((a, b, offset))
        offset += max(0.0, b - a)
    return keluar


def kalimat_klip(words: list[dict], segments: list[dict]) -> list[dict]:
    """
    Kalimat di dalam klip: {s, e (waktu sumber), t (waktu klip), teks, kata}.

    Kalimat tidak pernah melintasi batas segmen: dua potongan dari menit yang
    berbeda tidak membentuk satu kalimat.
    """
    hasil: list[dict] = []
    for a, b, off in peta_waktu(segments):
        buf: list[dict] = []

        def tutup():
            if buf:
                hasil.append({
                    "s": float(buf[0]["s"]), "e": float(buf[-1]["e"]),
                    "t": round(off + float(buf[0]["s"]) - a, 3),
                    "teks": " ".join(str(x["w"]).strip() for x in buf),
                    "kata": [str(x["w"]) for x in buf],
                })
                buf.clear()

        dalam = [w for w in words or [] if float(w["s"]) >= a - 0.01 and float(w["e"]) <= b + 0.01]
        for i, w in enumerate(dalam):
            buf.append(w)
            berikut = dalam[i + 1] if i + 1 < len(dalam) else None
            if (str(w["w"]).strip().endswith(_AKHIR) or berikut is None
                    or float(berikut["s"]) - float(w["e"]) >= JEDA_KALIMAT):
                tutup()
        tutup()
    return hasil


def _energi_z(energi_db: Optional[list[float]], langkah: float, t0: float, t1: float) -> float:
    """Kekerasan rata-rata kalimat dibanding median klip, dalam satuan 6 dB."""
    if not energi_db:
        return 0.0
    import statistics
    a, b = int(t0 / langkah), max(int(t0 / langkah) + 1, int(t1 / langkah))
    bag = energi_db[a:b]
    if not bag:
        return 0.0
    dasar = statistics.median(energi_db)
    return (sum(bag) / len(bag) - dasar) / 6.0


def nilai(kal: dict, *, energi_db: Optional[list[float]] = None, langkah: float = 0.05,
          peristiwa: Optional[list[dict]] = None, pola=None) -> tuple[float, list[str]]:
    """Skor 0..1+ sebuah kalimat sebagai teaser, beserta alasan-alasannya."""
    from .kata_tekan import AMBANG as AMBANG_TEKAN
    from .kata_tekan import skor as skor_kata

    teks = kal["teks"]
    skor, alasan = 0.0, []
    for rx, kunci in (pola if pola is not None else _pola_hook()):
        if rx.search(teks) and kunci not in alasan:
            alasan.append(kunci)
            skor += 0.35
    if "?" in teks:
        skor += 0.25
        if "hook_question" not in alasan:
            alasan.append("hook_question")
    penting = sum(1 for i in range(len(kal["kata"]))
                  if skor_kata(kal["kata"], i)[0] >= AMBANG_TEKAN)
    if penting:
        skor += min(0.45, 0.25 * penting)
        alasan.append("kata_penting")
    durasi = kal["e"] - kal["s"]
    z = _energi_z(energi_db, langkah, kal["t"], kal["t"] + durasi)
    if z > 0.3:
        skor += min(0.3, 0.25 * z)
        alasan.append("energy_peak")
    akhir_klip = kal["t"] + durasi
    if any(str(p.get("jenis")) in ("tawa", "sorak")
           and akhir_klip - 0.3 <= float(p.get("t", -99)) <= akhir_klip + 2.0
           for p in peristiwa or []):
        skor += 0.5
        alasan.append("tawa_sesudah")
    pertama = re.sub(r"[^\w-]", "", (kal["kata"][0] if kal["kata"] else "").lower())
    if pertama in PENYAMBUNG:
        skor *= 0.6
    return round(skor, 3), alasan


def sudah_ada(segments: list[dict]) -> bool:
    """Apakah segmen pertama sudah berupa teaser (cuplikan dari segmen lain)."""
    if len(segments) < 2:
        return False
    a, b = float(segments[0]["start"]), float(segments[0]["end"])
    if b - a > TEASER_MAKS:
        return False
    return any(float(s["start"]) <= a + 0.01 and b <= float(s["end"]) + 0.01
               for s in segments[1:])


def cari(words: list[dict], segments: list[dict], *,
         energi_db: Optional[list[float]] = None, langkah: float = 0.05,
         peristiwa: Optional[list[dict]] = None, pola=None) -> Optional[dict]:
    """
    Teaser terbaik untuk klip ini, atau None bila tidak ada yang cukup kuat.

    {start, end (waktu sumber), t (waktu klip), teks, skor, alasan, segments}
    — `segments` adalah daftar segmen klip dengan teaser di depannya.
    """
    if not segments or sudah_ada(segments):
        return None
    batas = peta_waktu(segments)
    terbaik = None
    for kal in kalimat_klip(words, segments):
        durasi = kal["e"] - kal["s"]
        if kal["t"] < LEWATI_AWAL or not (DURASI_MIN <= durasi <= DURASI_MAKS):
            continue
        sk, alasan = nilai(kal, energi_db=energi_db, langkah=langkah,
                           peristiwa=peristiwa, pola=pola)
        if terbaik is None or sk > terbaik[0]:
            terbaik = (sk, alasan, kal)
    if terbaik is None or terbaik[0] < AMBANG:
        return None
    sk, alasan, kal = terbaik
    # Empuk di kedua ujung, tetap di dalam segmen asalnya.
    a, b = next(((x, y) for x, y, _ in batas if x - 0.01 <= kal["s"] <= y + 0.01),
                (kal["s"], kal["e"]))
    mulai = round(max(a, kal["s"] - EMPUK_AWAL), 3)
    akhir = round(min(b, kal["e"] + EMPUK_AKHIR), 3)
    return {
        "start": mulai, "end": akhir, "t": kal["t"], "teks": kal["teks"],
        "skor": sk, "alasan": alasan,
        "segments": [{"start": mulai, "end": akhir}]
                    + [{"start": float(s["start"]), "end": float(s["end"])} for s in segments],
    }


def teks_hook(teks: str, maks_kata: int = 8) -> str:
    """Kalimat teaser sebagai teks hook: huruf besar, paling banyak sekian kata."""
    kata = (teks or "").split()
    potong = " ".join(kata[:maks_kata]).strip(" ,;:-")
    return (potong + ("…" if len(kata) > maks_kata else "")).upper()


# Kalimat yang dijadikan teks hook harus bisa dibaca sekilas: di bawah tiga
# kata ia tidak berarti apa-apa sendirian, di atas dua belas ia bukan lagi
# judul melainkan paragraf.
HOOK_KATA_MIN = 3
HOOK_KATA_MAKS = 12


def hook_dari_kalimat(kalimat: list[dict], pola=None) -> str:
    """
    Teks hook dari kalimat TERKUAT di klip, atau "" bila tidak ada yang kuat.

    Teks hook lama selalu kutipan dari kalimat pembuka, dan pembuka klip
    percakapan sering cuma "Jadi gini ya" — benar, tapi tidak membuat siapa
    pun berhenti menggulir. Kalimat terkuat di mana pun di dalam klip tetap
    kutipan asli (tidak ada yang dikarang), hanya dipilih dengan lebih baik.

    `kalimat` berbentuk Sentence transkrip: {text, s, e}.
    """
    terbaik = (0.0, "")
    for k in kalimat or []:
        teks = str(k.get("text") or "").strip()
        kata = teks.split()
        if not (HOOK_KATA_MIN <= len(kata) <= HOOK_KATA_MAKS):
            continue
        kal = {"teks": teks, "kata": kata, "s": float(k.get("s") or 0.0),
               "e": float(k.get("e") or 0.0), "t": 0.0}
        sk, _ = nilai(kal, pola=pola)
        if sk > terbaik[0]:
            terbaik = (sk, teks)
    return teks_hook(terbaik[1]) if terbaik[0] >= AMBANG else ""
