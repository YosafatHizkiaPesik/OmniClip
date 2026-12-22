"""
Merapikan waktu kata transkrip terhadap suaranya sendiri.

Subtitle karaoke hanya setepat waktu katanya, dan waktu kata dari dua sumber
yang dipakai OmniClip meleset dengan cara yang khas dan bisa diukur:

1. **Caption otomatis YouTube menutup kata tepat di awal kata berikutnya.**
   Akibatnya kata terakhir sebelum jeda "menempati" seluruh jedanya: sorotan
   tertahan di kata itu selama orangnya diam, dan pemecah baris tidak pernah
   melihat jeda bicara yang sebenarnya (`peristiwa_suara` mencatat 100% waktu
   klip "ditempati" kata pada satu obrolan stand-up).
2. **Kata pertama sesudah jeda sering mulai terlalu awal**, di dalam heningnya.
   Baris baru lalu muncul sebelum orangnya membuka mulut, dan sorotannya
   mendahului ucapan.

Keduanya terlihat pada jejak kekerasan suara yang sederhana: per 20 ms, mana
yang bersuara dan mana yang hening. Yang dilakukan di sini SENGAJA terbatas
pada dua perbaikan kasar itu, bukan penyelarasan paksa kata demi kata:

- ujung kata dipotong ke akhir bunyinya bila sesudahnya ada hening panjang
  (≥ 0,25 dtk) di dalam rentang kata itu;
- awal kata digeser maju ke awal bunyi bila ia jatuh di dalam hening dan
  bunyinya datang tak lama kemudian.

Kata yang sudah jatuh di atas suara tidak disentuh. Ini penting: pada musik
latar atau tawa yang menutup ucapan, jejak kekerasan tidak bisa membedakan
ucapan dari bunyi lain, dan perbaikan yang tidak yakin lebih buruk daripada
tidak memperbaiki. Hening yang jelas adalah satu-satunya bukti yang dipakai.
"""

from __future__ import annotations

import logging
import wave
from pathlib import Path
from typing import Optional

log = logging.getLogger("omniclip.selaras")

# Resolusi jejak. 20 ms cukup untuk melihat jeda antar kata (biasanya 80-300
# ms) dan masih murah: satu jam audio = 180.000 angka.
LANGKAH = 0.02

# Hening yang dianggap jeda sungguhan, bukan sela antar suku kata. Konsonan
# letup ("p", "t", "k") memberi hening 30-80 ms di tengah kata; 0,25 detik jauh
# di atas itu dan di bawah jeda napas yang paling pendek.
JEDA_MIN = 0.25
# Bunyi sesingkat ini di awal kata tidak cukup sebagai "kata": di bawahnya
# yang tersisa biasanya klik atau napas, dan memotong ke situ menyisakan kata
# yang berkedip.
BUNYI_MIN = 0.08
# Seberapa jauh ke depan awal bunyi boleh dicari untuk kata yang mulai di
# dalam hening. Lebih dari ini dan kata itu mungkin memang salah tempat, bukan
# sekadar terlalu awal — lebih aman dibiarkan.
GESER_MAKS = 0.45
# Ekor yang disisakan sesudah bunyi terakhir. Bunyi meredup di bawah ambang
# sebelum benar-benar habis (desis "s", dengung "ng"), dan memotong tepat di
# ambang terasa menggigit kata.
EKOR = 0.06
# Kata tidak pernah dipendekkan di bawah ini oleh pemotongan.
KATA_MIN = 0.12

# Ambang bersuara, setempat per blok supaya bagian yang lebih pelan (orang
# kedua yang jauh dari mikrofon) tidak terbaca hening seluruhnya.
BLOK_DETIK = 20.0
# Ambang = lantai + sekian bagian jarak ke tingkat ucapan, minimal sekian dB di
# atas lantai. Lantai = persentil 10 (hening/derau), ucapan = persentil 80.
PORSI_AMBANG = 0.35
DB_MIN_DI_ATAS_LANTAI = 6.0
# Blok yang rentang dinamiknya sekecil ini tidak punya hening yang bisa
# dipercaya (musik terus-menerus, keramaian); di sana tidak ada yang diubah.
RENTANG_MIN_DB = 12.0


def jejak_db(wav_path: str | Path, langkah: float = LANGKAH) -> list[float]:
    """
    Kekerasan suara per `langkah` dalam dBFS, dari WAV PCM 16-bit mono.

    Dibaca mengalir per beberapa detik, bukan sekaligus: satu jam audio 16 kHz
    adalah 115 MB, dan proses ini berjalan di samping Whisper pada mesin yang
    memorinya sudah sempit (lihat services/whisper.py).
    """
    import numpy as np

    keluar: list[float] = []
    with wave.open(str(wav_path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("Hanya WAV 16-bit yang didukung")
        sr = w.getframerate()
        kanal = w.getnchannels()
        per = max(1, int(round(sr * langkah)))
        sisa = np.zeros(0, dtype=np.float32)
        while True:
            mentah = w.readframes(per * 250)       # ±5 detik sekali baca
            if not mentah:
                break
            x = np.frombuffer(mentah, dtype="<i2").astype(np.float32) / 32768.0
            if kanal > 1:
                x = x.reshape(-1, kanal).mean(axis=1)
            x = np.concatenate([sisa, x])
            n = len(x) // per
            if n:
                blok = x[: n * per].reshape(n, per)
                rms = np.sqrt(np.mean(blok * blok, axis=1) + 1e-12)
                keluar.extend((20.0 * np.log10(rms)).tolist())
            sisa = x[n * per:]
    return keluar


def topeng_bicara(db: list[float], langkah: float = LANGKAH) -> Optional[list[bool]]:
    """
    Mana yang bersuara (True) per langkah, atau None bila tidak bisa dipercaya.

    Ambangnya dihitung per blok, dari lantai derau dan tingkat ucapan blok itu
    sendiri. Blok tanpa rentang dinamik yang cukup ditandai bersuara
    seluruhnya, karena di sana "hening" tidak pernah benar-benar ada dan
    memotong kata berdasarkan tebakan adalah kesalahan yang paling terlihat.
    """
    import numpy as np

    if not db:
        return None
    x = np.asarray(db, dtype=np.float32)
    per_blok = max(1, int(round(BLOK_DETIK / langkah)))
    topeng = np.ones(len(x), dtype=bool)
    ada_jeda = False
    for a in range(0, len(x), per_blok):
        b = min(len(x), a + per_blok)
        # Blok terakhir yang pendek meminjam ambang dari jendela penuh di
        # belakangnya, supaya ekor video yang tinggal dua detik tidak dinilai
        # dari dua detik itu saja.
        a_ukur = max(0, b - per_blok)
        bag = x[a_ukur:b]
        lantai = float(np.percentile(bag, 10))
        ucap = float(np.percentile(bag, 80))
        if ucap - lantai < RENTANG_MIN_DB:
            continue
        ambang = max(lantai + DB_MIN_DI_ATAS_LANTAI,
                     lantai + PORSI_AMBANG * (ucap - lantai))
        topeng[a:b] = x[a:b] >= ambang
        ada_jeda = True
    if not ada_jeda:
        return None
    # Lubang sesingkat letupan konsonan ditutup, supaya "hening" di tengah kata
    # tidak memecahnya.
    tutup = int(round(0.10 / langkah))
    i, n = 0, len(topeng)
    while i < n:
        if not topeng[i]:
            j = i
            while j < n and not topeng[j]:
                j += 1
            if 0 < i and j < n and (j - i) <= tutup:
                topeng[i:j] = True
            i = j
        else:
            i += 1
    return topeng.tolist()


def _indeks(t: float, langkah: float, n: int) -> int:
    return max(0, min(n, int(round(t / langkah))))


def rapikan(words: list[dict], topeng: Optional[list[bool]],
            langkah: float = LANGKAH) -> tuple[list[dict], dict]:
    """
    Kata dengan waktu yang dirapikan, beserta ringkasan perubahannya.

    `words` dalam waktu yang SAMA dengan topengnya (detik sejak awal audio).
    Kata yang tidak berubah dikembalikan apa adanya; urutan dan jumlahnya
    tidak pernah berubah. Ringkasan dipakai untuk log dan tes, supaya angka
    "sekian kata digeser" bisa diperiksa, bukan dipercaya.
    """
    ringkas = {"kata": len(words or []), "ujung_dipotong": 0, "awal_digeser": 0,
               "detik_dipotong": 0.0}
    if not words or not topeng:
        return list(words or []), ringkas
    n = len(topeng)
    jeda_n = int(round(JEDA_MIN / langkah))
    bunyi_n = max(1, int(round(BUNYI_MIN / langkah)))
    geser_n = int(round(GESER_MAKS / langkah))
    keluar: list[dict] = []
    for idx, w in enumerate(words):
        try:
            s, e = float(w["s"]), float(w["e"])
        except (KeyError, TypeError, ValueError):
            keluar.append(w)
            continue
        if e <= s:
            keluar.append(w)
            continue
        a, b = _indeks(s, langkah, n), _indeks(e, langkah, n)
        if a >= n:
            keluar.append(w)
            continue
        baru_s, baru_e = s, e

        # --- Awal di dalam hening: geser maju ke awal bunyi -------------------
        if not topeng[a]:
            batas = min(n, b, a + geser_n)
            j = a
            while j < batas and not topeng[j]:
                j += 1
            # Hanya bila bunyinya memang ditemukan di dalam kata itu sendiri,
            # dan masih menyisakan kata yang cukup panjang.
            if j < batas and (b - j) * langkah >= KATA_MIN:
                baru_s = round(j * langkah, 3)
                a = j

        # --- Hening panjang di dalam kata: ujung dipotong ke akhir bunyi ------
        # Dicari hening pertama yang cukup panjang SESUDAH bunyi yang cukup.
        j = a
        while j < b and topeng[j]:
            j += 1
        if (j - a) >= bunyi_n and j < b:
            k = j
            while k < b and not topeng[k]:
                k += 1
            # Heningnya harus bertahan sampai ujung kata, atau cukup panjang
            # dengan sendirinya. Hening pendek yang diikuti bunyi lagi di dalam
            # kata yang sama adalah satu kata panjang dengan letupan, bukan
            # kata yang kebablasan.
            if (k >= b and (b - j) >= jeda_n) or (k - j) >= jeda_n * 2:
                akhir = round(min(e, j * langkah + EKOR), 3)
                if akhir - baru_s >= KATA_MIN and akhir < e - 0.01:
                    baru_e = akhir

        if baru_s != s or baru_e != e:
            if baru_s != s:
                ringkas["awal_digeser"] += 1
            if baru_e != e:
                ringkas["ujung_dipotong"] += 1
                ringkas["detik_dipotong"] += e - baru_e
            keluar.append({**w, "s": baru_s, "e": baru_e})
        else:
            keluar.append(w)
    ringkas["detik_dipotong"] = round(ringkas["detik_dipotong"], 2)
    return keluar, ringkas


NAMA_SETELAN = "subtitle.selaras_waktu"


def aktif() -> bool:
    """Sakelar di Pengaturan, bawaannya NYALA. Setelan tak terbaca = nyala."""
    try:
        from ..repos import settings as settings_repo
        return (settings_repo.get(NAMA_SETELAN) or "1").strip() != "0"
    except Exception:
        return True


def rapikan_dari_wav(words: list[dict], wav_path: str | Path) -> list[dict]:
    """
    Pintu masuk untuk pipeline: kata transkrip penuh + WAV video yang sama.

    Tidak pernah menjatuhkan analisis. Audio yang tidak terbaca, jejak tanpa
    hening yang bisa dipercaya, atau galat apa pun mengembalikan kata aslinya.
    """
    if not words or not wav_path:
        return words
    try:
        topeng = topeng_bicara(jejak_db(wav_path))
        hasil, ringkas = rapikan(words, topeng)
    except Exception as e:                       # perbaikan, bukan syarat
        log.warning("Waktu kata tidak dirapikan: %s", str(e)[:200])
        return words
    log.info("Waktu kata dirapikan: %d ujung dipotong (%.1f dtk), %d awal digeser, "
             "dari %d kata", ringkas["ujung_dipotong"], ringkas["detik_dipotong"],
             ringkas["awal_digeser"], ringkas["kata"])
    return hasil
