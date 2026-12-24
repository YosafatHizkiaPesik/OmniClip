"""
Akurasi subtitle untuk nama dan istilah: kosakata untuk Whisper, dan kamus
koreksi milik pengguna.

Kesalahan subtitle yang paling terlihat bukan kata sehari-hari, melainkan nama:
nama kanal, nama tamu, merek, istilah game. Whisper belum pernah mendengar
"Windah" atau "OmniClip", jadi ia menuliskan bunyi terdekat yang ia tahu, dan
caption otomatis YouTube berbuat sama. Kesalahan itu berulang di setiap klip
dari video yang sama, dan pengguna membetulkannya satu per satu di Studio.

Dua alat, masing-masing untuk satu sisi:

1. KOSAKATA. Sebelum menyalin, Whisper diberi daftar kata yang kemungkinan
   besar terucap: nama kanal, nama diri dan singkatan di judul video, dan kata
   benar dari kamus koreksi. faster-whisper memasukkannya sebagai `hotwords` di
   setiap jendela 30 detik (bukan `initial_prompt`, yang dengan
   `condition_on_previous_text=False` hanya sampai ke jendela pertama).
   Daftarnya sengaja pendek: kosakata panjang membuat model menyelipkan kata
   itu di tempat yang tidak mengucapkannya.

2. KAMUS KOREKSI. Pasangan "salah -> benar" dari pengguna, diterapkan pada kata
   saat subtitle klip disusun (clipmodel.rebuild_subtitles_for_segments). Jadi
   berlaku juga untuk transkrip lama dan caption YouTube, tanpa menyalin ulang,
   dan pratinjau Studio sama persis dengan hasil render karena keduanya berasal
   dari susunan yang sama.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

log = logging.getLogger("omniclip.kamus_koreksi")

NAMA_KAMUS = "subtitle.kamus_koreksi"
NAMA_KOSAKATA = "subtitle.kosakata"

MAKS_PASANGAN = 200
MAKS_PANJANG = 60          # huruf per sisi pasangan
MAKS_KATA_SALAH = 4        # frasa salah dengar paling panjang yang dicocokkan
MAKS_KOSAKATA = 24         # istilah
MAKS_HURUF_KOSAKATA = 220

_TANDA = ".,!?;:\"'()[]…“”‘’«»-"
_HURUF = re.compile(r"\w", re.UNICODE)


def _inti(kata: str) -> tuple[str, str, str]:
    """(tanda depan, inti, tanda belakang) satu token subtitle."""
    awal = len(kata) - len(kata.lstrip(_TANDA))
    akhir = len(kata.rstrip(_TANDA))
    if akhir <= awal:
        return kata, "", ""
    return kata[:awal], kata[awal:akhir], kata[akhir:]


def _normal(teks: str) -> str:
    return teks.strip(_TANDA).casefold()


def bersihkan(pasangan) -> list[dict]:
    """
    Daftar pasangan yang sah: [{salah, benar}], tanpa ganda, paling banyak
    MAKS_PASANGAN. Salah yang sama dengan benarnya dibuang (tidak mengubah apa
    pun), begitu juga sisi yang kosong atau tanpa huruf.
    """
    out: list[dict] = []
    terlihat: set[str] = set()
    for p in pasangan or []:
        if not isinstance(p, dict):
            continue
        salah = " ".join(str(p.get("salah") or "").split())[:MAKS_PANJANG]
        benar = " ".join(str(p.get("benar") or "").split())[:MAKS_PANJANG]
        kunci = " ".join(_normal(k) for k in salah.split())
        if not kunci or not benar or not _HURUF.search(kunci) or not _HURUF.search(benar):
            continue
        if len(kunci.split()) > MAKS_KATA_SALAH or kunci in terlihat or salah == benar:
            continue
        terlihat.add(kunci)
        out.append({"salah": salah, "benar": benar})
        if len(out) >= MAKS_PASANGAN:
            break
    return out


def muat() -> list[dict]:
    """Kamus tersimpan. Setelan rusak atau tak terbaca = kamus kosong."""
    try:
        from ..repos import settings as settings_repo
        mentah = settings_repo.get(NAMA_KAMUS) or "[]"
        return bersihkan(json.loads(mentah))
    except Exception:                             # noqa: BLE001
        return []


def simpan(pasangan) -> list[dict]:
    from ..repos import settings as settings_repo
    bersih = bersihkan(pasangan)
    settings_repo.set_value(NAMA_KAMUS, json.dumps(bersih, ensure_ascii=False))
    return bersih


def terapkan(words: list[dict], kamus: Optional[list[dict]]) -> list[dict]:
    """
    Kata-kata dengan salah dengar diganti, waktunya tetap.

    Frasa salah beberapa kata ("omni klip") digabung jadi satu kata pengganti
    yang membentang dari awal kata pertama sampai akhir kata terakhir, dan
    tanda baca di kedua ujungnya dipertahankan ("omni klip," -> "OmniClip,").
    Kecocokan terpanjang menang. Kata yang tidak cocok dikembalikan apa adanya
    (objek yang sama), jadi kamus kosong tidak mengubah apa pun.
    """
    if not words or not kamus:
        return words
    peta: dict[tuple[str, ...], str] = {}
    for p in kamus:
        kunci = tuple(_normal(k) for k in str(p.get("salah") or "").split())
        if kunci and all(kunci):
            peta[kunci] = str(p.get("benar") or "")
    if not peta:
        return words
    panjang = sorted({len(k) for k in peta}, reverse=True)
    inti = [_normal(str(w.get("w") or "")) for w in words]

    out: list[dict] = []
    i = 0
    while i < len(words):
        cocok = None
        for n in panjang:
            if i + n <= len(words):
                kunci = tuple(inti[i:i + n])
                if kunci in peta:
                    cocok = (n, peta[kunci])
                    break
        if cocok is None:
            out.append(words[i])
            i += 1
            continue
        n, benar = cocok
        pertama, terakhir = words[i], words[i + n - 1]
        depan, _, _ = _inti(str(pertama.get("w") or ""))
        _, _, belakang = _inti(str(terakhir.get("w") or ""))
        baru = {**pertama, "w": f"{depan}{benar}{belakang}",
                "e": terakhir.get("e", pertama.get("e"))}
        out.append(baru)
        i += n
    return out


# --- Kosakata untuk Whisper ---------------------------------------------------

_SINGKATAN = re.compile(r"^[A-Z0-9][A-Z0-9&.+-]{1,}$")
_BERCAMPUR = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[\w.+-]+$")
_KAPITAL_DALAM = re.compile(r"^[A-Za-z]+[A-Z][a-z]+\w*$")       # OmniClip, iPhone
_UMUM = {
    "the", "a", "an", "and", "or", "of", "in", "on", "to", "for", "with", "vs",
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "aku", "saya", "kamu",
    "official", "video", "full", "part", "episode", "eps", "live", "podcast",
    "shorts", "short", "ft", "feat", "new", "baru", "lagi",
}


def istilah_judul(judul: str) -> list[str]:
    """
    Nama diri dan singkatan dari judul video.

    Yang diambil: singkatan huruf besar (OKB, PUBG), kata bercampur angka (GTA5),
    kapital di tengah kata (OmniClip), dan kata berawalan kapital yang BUKAN di
    awal kalimat. Judul yang seluruhnya huruf besar tidak membedakan nama dari
    kata biasa, jadi di situ hanya kata bercampur angka yang diambil.
    """
    if not judul:
        return []
    bersih = re.sub(r"https?://\S+|#\S+|@\S+", " ", judul)
    token = [t.strip(_TANDA + "|/") for t in bersih.split()]
    token = [t for t in token if t]
    huruf = [c for c in bersih if c.isalpha()]
    semua_besar = bool(huruf) and sum(c.isupper() for c in huruf) / len(huruf) > 0.8
    out: list[str] = []
    awal_kalimat = True
    for t in token:
        dasar = t.casefold()
        if dasar in _UMUM or len(t) < 2:
            awal_kalimat = t[-1:] in ".!?"
            continue
        if _BERCAMPUR.match(t):
            out.append(t)
        elif semua_besar:
            pass
        elif _SINGKATAN.match(t) or _KAPITAL_DALAM.match(t):
            out.append(t)
        elif t[0].isupper() and not awal_kalimat:
            out.append(t)
        awal_kalimat = False
    return out


def kosakata(*, judul: str = "", kanal: str = "",
             kamus: Optional[list[dict]] = None) -> str:
    """
    Teks `hotwords` untuk Whisper, atau "" bila tidak ada yang layak.

    Urutannya: kata benar dari kamus pengguna (paling pasti), nama kanal, lalu
    istilah judul. Ganda dibuang tanpa membedakan besar kecil huruf.
    """
    calon: list[str] = []
    for p in kamus or []:
        calon.append(str(p.get("benar") or ""))
    if kanal:
        calon.append(" ".join(kanal.split()))
    calon.extend(istilah_judul(judul))
    out: list[str] = []
    terlihat: set[str] = set()
    panjang = 0
    for c in calon:
        c = c.strip()
        k = c.casefold()
        if not c or k in terlihat or k in _UMUM:
            continue
        if panjang + len(c) + 2 > MAKS_HURUF_KOSAKATA:
            break
        terlihat.add(k)
        out.append(c)
        panjang += len(c) + 2
        if len(out) >= MAKS_KOSAKATA:
            break
    return ", ".join(out)


def kosakata_aktif() -> bool:
    """Sakelar di Pengaturan, bawaannya NYALA. Setelan tak terbaca = nyala."""
    try:
        from ..repos import settings as settings_repo
        return (settings_repo.get(NAMA_KOSAKATA) or "1").strip() != "0"
    except Exception:                             # noqa: BLE001
        return True


def kosakata_video(info: Optional[dict]) -> Optional[str]:
    """Kosakata untuk satu video, atau None bila sakelarnya mati atau kosong."""
    if not kosakata_aktif():
        return None
    from .paths import KANAL_IMPOR, KANAL_TAUTAN
    info = info or {}
    kanal = str(info.get("channel") or info.get("uploader") or "")
    if kanal in (KANAL_IMPOR, KANAL_TAUTAN):
        kanal = ""            # label buatan OmniClip, bukan nama yang diucapkan
    teks = kosakata(judul=str(info.get("title") or ""), kanal=kanal, kamus=muat())
    return teks or None
