"""
Pengaturan aplikasi.

Yang berubah sejak aplikasi ini bisa dibuka dari HP: kunci AI dan pilihan model
sekarang tinggal di basis data, bukan di `os.environ` proses. Versi lama
menuliskannya ke lingkungan proses, jadi ia hilang setiap backend dimulai ulang
dan satu-satunya penyimpanan sebenarnya adalah `backend/.env` — berkas yang
hanya bisa diedit dari terminal komputer ini.
"""

import asyncio
import logging
import re
import os
import sys
from pathlib import Path

from fastapi import APIRouter, File, Query, Request, UploadFile
from typing import List, Optional

from pydantic import BaseModel, Field

from ..config import (
    CAPTION_LANGS, GEMINI_MODELS, get_api_key, get_api_key_source, get_api_keys,
    get_caption_langs, get_model_override,
)
from ..errors import AppError, InvalidInput
from ..repos import settings as settings_repo
from ..services import subtitles

def _cookies_aktif() -> bool:
    """Apakah cookies sedang dipakai. Tidak menyentuh jaringan."""
    try:
        from ..services import cookies as ck
        return ck.aktif()
    except Exception:
        return False


log = logging.getLogger("omniclip.settings")
router = APIRouter(prefix="/api/settings", tags=["settings"])

# Penyedia yang benar-benar punya jalur di dalam kode. Daftar ini sengaja bukan
# teks bebas: menyimpan "openai" di sini tidak akan membuat OmniClip memanggil
# OpenAI, dan pengaturan yang berpura-pura berlaku lebih buruk daripada
# pengaturan yang tidak ada.
PROVIDERS = {
    "gemini": {
        "id": "gemini",
        "label": "Google Gemini",
        "key_url": "https://aistudio.google.com/app/apikey",
        "note": "Tingkat gratis tersedia. Dipakai untuk memilih klip dan menulis judul.",
    },
}


class ApiKeyRequest(BaseModel):
    api_key: str = Field(min_length=8, max_length=400)
    provider: str = "gemini"


class ModelRequest(BaseModel):
    model: str = Field(default="", max_length=120)


@router.get("")
async def get_settings():
    key = get_api_key()
    return {
        "providers": list(PROVIDERS.values()),
        "ai_provider": settings_repo.get("ai.provider", "gemini"),
        # Kunci YouTube Data API: yang dikirim hanya ADA atau TIDAK, tidak
        # pernah kuncinya sendiri. Sama seperti kunci lain di halaman ini.
        "youtube_api_key_set": bool((settings_repo.get("youtube.api_key") or "").strip()),
        # Hanya 4 karakter terakhir: cukup untuk mengenali kunci, tidak cukup
        # untuk membocorkannya. Versi lama mengembalikan 8 karakter PERTAMA.
        "gemini_api_key_set": bool(key),
        "gemini_api_key_last4": key[-4:] if len(key) >= 4 else "",
        # Berapa kunci yang dipakai bergantian. Kuota Gemini per project, jadi
        # angka ini menjelaskan berapa kali lipat jatah hariannya.
        "gemini_api_key_count": len(get_api_keys()),
        # Kunci yang datang dari .env tidak bisa dihapus lewat antarmuka, dan
        # antarmuka harus mengatakannya alih-alih menyediakan tombol yang diam-
        # diam tidak berpengaruh.
        "gemini_api_key_source": get_api_key_source(),
        "ai_model": get_model_override(),
        "cookies_aktif": _cookies_aktif(),
        "gemini_models": GEMINI_MODELS,
        "render_suara": (settings_repo.get("render.suara") or "seimbang"),
        # "sumber" (bawaan) atau "30". Lihat `render.laju_render`.
        "render_fps": (settings_repo.get("render.fps") or "sumber"),
        "warna_penutur": subtitles.warna_penutur_aktif(),
        "pemanasan_bingkai": _pemanasan_bingkai(),
        "sensor_kata_kasar": _sensor_kata_kasar(),
        "buang_gumam": (settings_repo.get("subtitle.buang_gumam") or "1").strip() != "0",
        # Peningkatan klip 22-24 Desember 2026; ketiganya bawaannya menyala.
        **{nama: (settings_repo.get(kunci) or "1").strip() != "0"
           for nama, kunci in SAKELAR_KLIP.items()},
        "kamus_koreksi": _kamus_koreksi(),
        **_openrouter_ringkas(),
    }


def _kamus_koreksi() -> list[dict]:
    from ..services import kamus_koreksi
    return kamus_koreksi.muat()


# --- OpenRouter: cadangan saat kuota Gemini habis -----------------------------
def _openrouter_ringkas() -> dict:
    from ..services import openrouter
    from ..services.pipeline import bingkai_otomatis
    k = openrouter.kunci()
    return {"openrouter_key_set": bool(k),
            "openrouter_key_last4": k[-4:] if len(k) >= 4 else "",
            "openrouter_model": openrouter.model_pilihan(),
            "bingkai_otomatis": bingkai_otomatis()}


@router.get("/openrouter-models")
async def openrouter_models():
    """
    Model OpenRouter gratis yang bisa menonton klip.

    Bukan daftar tetap: model gratis datang dan pergi tiap beberapa minggu, dan
    daftar tangan akan menunjuk model yang sudah tidak ada.
    """
    from ..services import openrouter
    # Tanpa kunci, tidak ada yang perlu dipilih. Daftarnya dulu tetap diambil
    # dan ditampilkan, dan itu dua kesalahan sekaligus: memanggil openrouter.ai
    # setiap kali halaman Pengaturan dibuka meski tak satu pun model bisa
    # dipakai, dan menawarkan menu yang tidak mengubah apa pun.
    if not openrouter.kunci():
        return {"tersedia": [], **_openrouter_ringkas()}
    try:
        semua = await asyncio.to_thread(openrouter.daftar)
    except Exception as e:
        return {"tersedia": [], "galat": str(e)[:200], **_openrouter_ringkas()}
    urut = await asyncio.to_thread(openrouter.rantai, None)
    pilihan = [{"id": m["id"], "nama": m["nama"], "video": m["video"],
                "suara": m["suara"], "json": m["json"]}
               for m in openrouter.urutkan(semua)]
    return {"tersedia": pilihan, "terkuat": (urut or [{}])[0].get("id"),
            **_openrouter_ringkas()}


class KunciYoutubeRequest(BaseModel):
    # Kosong berarti MENGHAPUS kuncinya; itu satu-satunya cara mencabutnya
    # lewat antarmuka, jadi panjang minimumnya nol.
    api_key: str = Field("", max_length=200)


@router.post("/youtube-key")
async def set_youtube_key(req: KunciYoutubeRequest):
    """
    Kunci YouTube Data API, untuk membaca tayangan klip yang sudah diunggah.

    Bukan kunci OAuth dan bukan pengganti izin akun: ia hanya membaca angka
    video PUBLIK, dan tidak bisa mengunggah, mengubah, atau membaca apa pun
    yang privat. Itu sebabnya ia dipilih — menambah izin baca ke akun akan
    menuntut setiap akun yang sudah tersambung menyambung ulang.

    Diuji sebelum disimpan. Kunci yang salah ketik akan terlihat sebagai
    "tayangan tidak terbaca" berbulan-bulan kemudian, di tempat yang jauh dari
    sini, dan tidak ada yang akan menghubungkannya dengan kolom ini.
    """
    import asyncio

    from ..services import statistik as stat_svc

    key = req.api_key.strip()
    if not key:
        settings_repo.set_value("youtube.api_key", "")
        return {"status": "ok", "terpasang": False}
    if any(c.isspace() for c in key):
        raise AppError("Kunci tidak boleh memuat spasi atau baris baru.",
                       code="YT_KEY_INVALID", status=422)

    # Satu video publik yang pasti ada: video pertama YouTube. Yang diuji
    # kuncinya, bukan videonya.
    terbaca = await asyncio.to_thread(stat_svc.tayangan, ["jNQXAC9IVRw"], kunci=key)
    if not terbaca:
        raise AppError(
            "Kunci itu tidak bisa membaca YouTube Data API. Periksa apakah "
            "YouTube Data API v3 sudah dinyalakan di project yang sama, dan "
            "kunci ini tidak dibatasi ke API lain.",
            code="YT_KEY_INVALID", status=422)
    settings_repo.set_value("youtube.api_key", key)
    return {"status": "ok", "terpasang": True}


@router.post("/openrouter-key")
async def set_openrouter_key(req: ApiKeyRequest):
    """
    Kunci diuji ke OpenRouter sebelum disimpan, sama seperti kunci Gemini.

    Yang ditanyakan `/api/v1/key`: ia mengembalikan sisa jatah kunci ini tanpa
    memakai satu pun permintaan model, jadi menguji kunci tidak berbiaya.
    """
    import json
    import urllib.error
    import urllib.request

    from ..services import openrouter

    key = req.api_key.strip()
    if any(c.isspace() for c in key):
        raise AppError("Kunci tidak boleh memuat spasi atau baris baru.",
                       code="AI_KEY_INVALID", status=422)

    def _uji() -> str | None:
        permintaan = urllib.request.Request(
            f"{openrouter.ALAMAT}/key", headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(permintaan, timeout=25) as r:
                json.loads(r.read().decode("utf-8"))
            return None
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return ("OpenRouter tidak mengenali kunci ini. Periksa apakah "
                        "seluruhnya tersalin, tanpa spasi di ujung.")
            return f"OpenRouter menolak kunci ini (kode {e.code})."
        except Exception as e:
            # Tanpa kode status: jaringan, bukan kuncinya. Sama seperti Gemini,
            # wifi yang sedang mati tidak boleh membatalkan penyimpanan.
            log.warning("Kunci OpenRouter tidak bisa diuji: %s", str(e)[:200])
            return None

    galat = await asyncio.to_thread(_uji)
    if galat:
        raise AppError(galat, code="AI_KEY_INVALID", status=422)
    settings_repo.set_value(openrouter.NAMA_KUNCI, key)
    log.info("Kunci OpenRouter dipasang (berakhiran %s).", key[-4:])
    return {"status": "ok", **_openrouter_ringkas(),
            "message": "Kunci OpenRouter tersimpan. Dipakai saat kuota Gemini habis."}


@router.delete("/openrouter-key")
async def delete_openrouter_key():
    from ..services import openrouter
    if not settings_repo.get(openrouter.NAMA_KUNCI) and openrouter.kunci():
        raise AppError(
            "Kunci ini datang dari variabel lingkungan OPENROUTER_API_KEY, jadi "
            "tidak bisa dihapus dari sini.", code="AI_KEY_FROM_ENV", status=409)
    settings_repo.delete(openrouter.NAMA_KUNCI)
    return {"status": "ok", **_openrouter_ringkas()}


class SakelarRequest(BaseModel):
    aktif: bool


@router.post("/bingkai-otomatis")
async def set_bingkai_otomatis(req: SakelarRequest):
    """
    Sutradara bingkai berjalan sendiri sesudah auto-klip.

    Bawaannya mati, dan itu disengaja: tiap klip berarti satu panggilan model,
    dan kuota harian yang sama dipakai untuk MEMILIH klip video berikutnya.
    Menyalakannya adalah pertukaran yang harus dilakukan pemiliknya sendiri,
    bukan diam-diam oleh program.
    """
    from ..services.pipeline import NAMA_BINGKAI_OTOMATIS
    settings_repo.set_value(NAMA_BINGKAI_OTOMATIS, "1" if req.aktif else "0")
    return {"status": "ok", "aktif": req.aktif}


def _sensor_kata_kasar() -> bool:
    try:
        from ..services.subtitles import sensor_aktif
        return sensor_aktif()
    except Exception:                                # noqa: BLE001
        return True


def _pemanasan_bingkai() -> bool:
    try:
        from ..services.pipeline import pemanasan_bingkai
        return pemanasan_bingkai()
    except Exception:                                # noqa: BLE001
        return True


class PemanasanRequest(SakelarRequest):
    # Video yang sedang dibuka orangnya, kalau ada. Dipakai untuk melanjutkan
    # penyiapan begitu sakelarnya dinyalakan lagi.
    video_id: Optional[str] = None


@router.post("/pemanasan-bingkai")
async def set_pemanasan_bingkai(req: PemanasanRequest):
    """
    Bingkai semua klip dihitung lebih dulu sesudah auto-klip, atau tidak.

    Menyala secara bawaan. Yang mematikannya membayar dengan menunggu beberapa
    detik tiap kali membuka klip baru, dan mendapat CPU yang tidak dipakai di
    latar sebagai gantinya. Pertukaran itu milik pemiliknya, bukan milik kode.

    Sakelarnya BERLAKU SEKARANG, bukan mulai video berikutnya. Dimatikan saat
    penyiapan sedang berjalan berarti penyiapan itu berhenti; kalau tidak,
    sakelar "matikan pemakaian CPU di latar" justru tidak mematikan pemakaian
    CPU yang sedang berlangsung, dan itu satu-satunya saat orang menekannya.

    Dinyalakan lagi berarti melanjutkan. Melanjutkan hampir gratis: klip yang
    sudah terhitung ada di simpanan, jadi yang dikerjakan ulang hanya sisanya.
    """
    from ..services.pipeline import setel_pemanasan_bingkai
    setel_pemanasan_bingkai(req.aktif)

    dibatalkan, dilanjutkan = 0, 0
    if not req.aktif:
        dibatalkan = _hentikan_pemanasan()
    elif req.video_id:
        dilanjutkan = _lanjutkan_pemanasan(req.video_id)
    return {"status": "ok", "aktif": req.aktif,
            "dihentikan": dibatalkan, "dilanjutkan": dilanjutkan}


def _hentikan_pemanasan() -> int:
    """Membatalkan semua penyiapan bingkai yang sedang antre atau berjalan."""
    from ..repos import jobs as jobs_repo
    from ..services.jobs import queue
    n = 0
    try:
        for j in jobs_repo.active():
            if j.get("type") == "bingkai_awal" and queue.cancel(j["id"]):
                n += 1
    except Exception as e:                           # noqa: BLE001
        log.warning("Penyiapan bingkai tidak bisa dihentikan: %s", str(e)[:160])
    return n


def _lanjutkan_pemanasan(video_id: str) -> int:
    """
    Mengantrekan lagi penyiapan bingkai video ini. 0 = tidak ada yang perlu.

    Jalur yang SAMA dengan tombol "Siapkan bingkai video ini sekarang", jadi
    melanjutkan dan memulai dari tombol tidak bisa berbeda perilakunya. Klip
    yang sudah terhitung ada di simpanan, jadi yang benar-benar dikerjakan
    ulang hanya sisanya — itulah yang membuat "lanjut" terasa seperti lanjut.
    """
    try:
        from ..repos import analyses as analyses_repo
        from ..services.pipeline import _jadwalkan_jejak_sekarang
        cached = analyses_repo.latest_for_video(video_id)
        hasil = (cached or {}).get("result") or {}
        klip = hasil.get("clips") or []
        if not klip:
            return 0
        return 1 if _jadwalkan_jejak_sekarang(
            video_id, klip, hasil.get("aspect_ratio")) else 0
    except Exception as e:                           # noqa: BLE001
        log.warning("Penyiapan bingkai tidak bisa dilanjutkan: %s", str(e)[:160])
        return 0


@router.post("/sensor-kata-kasar")
async def set_sensor_kata_kasar(req: SakelarRequest):
    """
    Menyensor kata kasar di subtitle, untuk seluruh aplikasi.

    Berlaku pada teks yang terbakar ke MP4 dan pada pratinjaunya, tidak pada
    suaranya. Bawaannya menyala; lihat `subtitles.sensor_aktif`.
    """
    from ..services.subtitles import setel_sensor
    setel_sensor(req.aktif)
    return {"status": "ok", "aktif": req.aktif}


@router.post("/warna-penutur")
async def set_warna_penutur(req: SakelarRequest):
    """
    Warna subtitle berbeda per penutur, untuk seluruh aplikasi.

    Mati sejak 24 September 2026 karena hasil pengukurannya, bukan karena
    selera. Pada podcast tiga orang, penambatan wajah benar menemukan tiga
    orang, tapi model suara yang dilatih dari bukti itu hanya benar 62% pada
    potongan yang tidak dilatihkan, dan menambah bukti justru menurunkannya.
    Empat dari sepuluh kalimat berwarna salah lebih mengganggu daripada satu
    warna yang tidak pernah salah, jadi pewarnaannya menunggu sampai
    pemisahannya bisa dipercaya.
    """
    subtitles.setel_warna_penutur(req.aktif)
    return {"status": "ok", "aktif": req.aktif}


@router.post("/openrouter-model")
async def set_openrouter_model(req: ModelRequest):
    from ..services import openrouter
    nilai = req.model.strip()
    if nilai:
        settings_repo.set_value(openrouter.NAMA_MODEL, nilai)
    else:
        settings_repo.delete(openrouter.NAMA_MODEL)
    return {"status": "ok", "model": nilai}


@router.get("/models")
async def list_models():
    """
    Model Gemini yang benar-benar bisa dipakai oleh API key ini.

    Bukan daftar tetap: model dipensiunkan tanpa pemberitahuan, dan itulah yang
    membuat seluruh penajaman AI diam-diam gagal — dua model yang di-pin sudah
    menjawab 404 selama berminggu-minggu sementara UI tetap menulis "Gemini".
    """
    import asyncio

    key = get_api_key()
    if not key:
        return {"available": [], "configured": False, "default": GEMINI_MODELS}

    def _fetch() -> list[str]:
        from google import genai
        client = genai.Client(api_key=key)
        names = []
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" not in actions:
                continue
            name = m.name.replace("models/", "")
            # Hanya model teks serba guna. Varian gambar/suara/TTS tidak bisa
            # mengerjakan tugas ini dan hanya membuat daftarnya sulit dibaca.
            if any(x in name for x in ("image", "tts", "embedding", "robotics",
                                       "computer-use", "lyria", "banana",
                                       "transcribe", "omni")):
                continue
            names.append(name)
        return sorted(names)

    try:
        available = await asyncio.to_thread(_fetch)
    except Exception as e:
        return {"available": [], "configured": True, "error": str(e)[:200],
                "default": GEMINI_MODELS}
    # `cocok`: yang layak memilih klip, dari yang terkuat. Agen (deep-research,
    # antigravity), Gemma, dan varian lite ikut terdaftar di kunci tapi tidak
    # sanggup membaca transkrip sejam lalu menjawab dalam JSON yang benar.
    # `terkuat`: yang akan dicoba pertama bila pengguna memilih "Otomatis" —
    # sudah melewati model yang kuotanya nol untuk kunci ini.
    from ..services.peringkat_model import (detik_ke_putaran, habis_harian,
                                             rantai, tanpa_kuota, urutkan)
    cocok = urutkan(available)
    try:
        urutan = await asyncio.to_thread(rantai, key)
    except Exception:
        urutan = cocok
    # `habis_harian` terpisah dari `tanpa_kuota` karena artinya berbeda dan
    # antarmuka pernah mencampurnya: "tidak tersedia untuk kunci ini" itu
    # permanen sampai kunci mendapat akses, sedangkan "jatah hari ini habis"
    # pulih sendiri beberapa jam lagi. Menyebut keduanya sama membuat pengguna
    # mengira model terkuatnya hilang, padahal ia kembali nanti malam.
    return {"available": available, "configured": True, "default": GEMINI_MODELS,
            "cocok": cocok, "terkuat": (urutan or [None])[0],
            "tanpa_kuota": [m for m in cocok if tanpa_kuota(m)],
            "habis_harian": [m for m in cocok if habis_harian(m)],
            "jam_ke_putaran": round(detik_ke_putaran() / 3600, 1)}


@router.post("/api-key")
async def set_api_key(req: ApiKeyRequest):
    provider = req.provider.strip().lower() or "gemini"
    if provider not in PROVIDERS:
        raise AppError(f"Penyedia AI '{provider}' belum didukung.",
                       code="AI_PROVIDER_UNKNOWN", status=422)

    # Boleh lebih dari satu kunci, dipisah baris baru atau koma.
    #
    # Kuota Gemini dihitung per PROJECT Google: lima permintaan per menit dan
    # sejumlah permintaan per hari, masing-masing per project. Satu kunci kedua
    # dari project kedua menggandakan jatah itu dan memberi jalan keluar saat
    # satu project sedang tidak bisa dipakai. Menolak baris baru di sini dulu
    # berarti satu-satunya cara memakai dua kunci adalah tidak memakainya.
    from ..config import _pecah_kunci

    daftar_kunci = _pecah_kunci(req.api_key)
    if not daftar_kunci:
        raise AppError("API key kosong.", code="AI_KEY_INVALID", status=422)
    key = daftar_kunci[0]

    # Kuncinya DICOBA, bukan ditebak bentuknya.
    #
    # Versi pertama menolak apa pun yang tidak diawali "AIza", karena itulah
    # bentuk kunci AI Studio yang saya kenal. Google menerbitkan format lain —
    # ada kunci sah yang diawali "AQ." — dan pemeriksaan itu menolaknya mentah
    # mentah sambil menuduh penggunanya salah menempel. Menebak bentuk rahasia
    # milik layanan lain memang selalu menua buruk: bentuknya bisa berubah kapan
    # saja tanpa memberi tahu siapa pun.
    #
    # Yang benar adalah bertanya kepada Google. Sekali panggilan daftar model
    # sudah cukup, dan bonusnya: kunci yang sah tapi kuotanya mati atau API-nya
    # belum diaktifkan ikut ketahuan di sini, bukan nanti saat analisis pertama.
    # Tiap kunci diuji sendiri. Satu kunci yang salah tempel di antara tiga
    # kunci benar harus disebut nomornya, bukan membuat semuanya ditolak tanpa
    # petunjuk mana yang bermasalah.
    for nomor, k in enumerate(daftar_kunci, 1):
        galat = await _uji_kunci(k)
        if galat:
            awalan = f"Kunci ke-{nomor}: " if len(daftar_kunci) > 1 else ""
            raise AppError(awalan + galat, code="AI_KEY_INVALID", status=422)

    settings_repo.set_value("ai.provider", provider)
    settings_repo.set_value("ai.api_key", "\n".join(daftar_kunci))
    log.info("%d API key %s dipasang (yang pertama berakhiran %s).",
             len(daftar_kunci), provider, key[-4:])
    return {"status": "ok", "jumlah": len(daftar_kunci),
            "message": (f"{len(daftar_kunci)} kunci diuji ke Google dan tersimpan."
                        if len(daftar_kunci) > 1 else
                        "API key diuji ke Google dan tersimpan.")
                       + " Tetap ada setelah aplikasi ditutup."}


async def _uji_kunci(key: str) -> str | None:
    """
    Menanyakan kunci ini ke Google. None berarti dipakai.

    Diklasifikasi dari KODE STATUS, bukan dari teks galatnya. Versi pertama
    mencocokkan teks, dan itu langsung meleset: kunci "AIza" yang keliru dijawab
    Google dengan 400 "API key not valid", sedangkan kunci "AQ." yang keliru
    dijawab 401 "invalid authentication credentials" — kalimat yang sama sekali
    berbeda untuk kesalahan yang sama. Kunci palsu pun lolos tersimpan.

    Kegagalan tanpa kode status sengaja TIDAK menolak kunci. Aplikasi ini
    berjalan di komputer orang, sering tanpa sambungan yang bisa diandalkan,
    dan menolak menyimpan kunci yang benar hanya karena wifi sedang mati adalah
    kegagalan yang lebih menjengkelkan daripada kunci keliru yang baru ketahuan
    saat analisis pertama.
    """
    import asyncio

    def _coba() -> str | None:
        from google import genai
        # Klien dipegang di variabel selama pemanggilan: dilepas terlalu cepat,
        # ia menutup dirinya sendiri dan galatnya menyamar jadi "client closed".
        client = genai.Client(api_key=key)
        next(iter(client.models.list()), None)
        return None

    try:
        return await asyncio.to_thread(_coba)
    except Exception as e:
        kode = getattr(e, "code", None)
        if kode in (400, 401):
            return ("Google tidak mengenali kunci ini. Periksa apakah seluruhnya "
                    "tersalin, tanpa spasi atau baris terpotong di ujung.")
        if kode == 403:
            return ("Kunci ini dikenali Google tapi belum diizinkan memakai "
                    "Gemini API. Buka aistudio.google.com dan pastikan kuncinya "
                    "dibuat untuk Generative Language API.")
        if kode == 429:
            return ("Kunci ini sah tapi kuotanya sedang habis. Coba lagi nanti, "
                    "atau pakai kunci lain.")
        if kode is not None:
            return f"Google menolak kunci ini (kode {kode}). Coba lagi sebentar lagi."
        # Tidak ada kode status sama sekali: jaringan, DNS, proxy, sertifikat.
        # Bukan urusan kuncinya.
        log.warning("Kunci tidak bisa diuji, tidak ada kode status dari Google: %s",
                    str(e)[:200])
        return None


# --- Koneksi AI universal (17 Oktober 2026) -------------------------------------

class KoneksiBaru(BaseModel):
    penyedia: str = Field(..., min_length=2, max_length=20)
    api_key: str = Field("", max_length=400)
    nama: str = Field("", max_length=60)
    model: str = Field("", max_length=120)
    alamat: str = Field("", max_length=300)


class KoneksiUbah(BaseModel):
    nama: Optional[str] = Field(None, max_length=60)
    model: Optional[str] = Field(None, max_length=120)
    alamat: Optional[str] = Field(None, max_length=300)
    aktif: Optional[bool] = None


class KoneksiUrutan(BaseModel):
    ids: List[str] = Field(default_factory=list)


async def _daftar_koneksi() -> dict:
    from ..services import koneksi_ai
    return {"koneksi": await asyncio.to_thread(koneksi_ai.daftar_publik),
            "penyedia": koneksi_ai.penyedia_publik()}


@router.get("/koneksi-ai")
async def daftar_koneksi_ai():
    return await _daftar_koneksi()


@router.post("/koneksi-ai")
async def tambah_koneksi_ai(req: KoneksiBaru):
    """Menguji koneksi dengan permintaan sungguhan, lalu menambahkannya."""
    from ..services import koneksi_ai
    try:
        hasil = await asyncio.to_thread(koneksi_ai.tambah, req.penyedia, req.api_key,
                                        req.nama, req.model, req.alamat)
    except ValueError as e:
        raise AppError(str(e), code="AI_KEY_INVALID", status=422) from e
    return {**hasil, **(await _daftar_koneksi())}


@router.post("/koneksi-ai/{kid}/uji")
async def uji_koneksi_ai(kid: str):
    from ..services import koneksi_ai
    try:
        hasil = await asyncio.to_thread(koneksi_ai.uji, kid)
    except KeyError as e:
        raise AppError("Koneksi tidak ditemukan.", code="AI_KEY_UNKNOWN", status=404) from e
    return {"uji": hasil, **(await _daftar_koneksi())}


@router.put("/koneksi-ai/{kid}")
async def ubah_koneksi_ai(kid: str, req: KoneksiUbah):
    from ..services import koneksi_ai
    try:
        await asyncio.to_thread(koneksi_ai.ubah, kid, **req.model_dump())
    except KeyError as e:
        raise AppError("Koneksi tidak ditemukan.", code="AI_KEY_UNKNOWN", status=404) from e
    return await _daftar_koneksi()


@router.post("/koneksi-ai/{kid}/utama")
async def utama_koneksi_ai(kid: str):
    from ..services import koneksi_ai
    try:
        await asyncio.to_thread(koneksi_ai.jadikan_utama, kid)
    except KeyError as e:
        raise AppError("Koneksi tidak ditemukan.", code="AI_KEY_UNKNOWN", status=404) from e
    return await _daftar_koneksi()


@router.put("/koneksi-ai-urutan")
async def urutan_koneksi_ai(req: KoneksiUrutan):
    from ..services import koneksi_ai
    await asyncio.to_thread(koneksi_ai.urutkan, req.ids)
    return await _daftar_koneksi()


@router.delete("/koneksi-ai/{kid}")
async def hapus_koneksi_ai(kid: str):
    from ..services import koneksi_ai
    try:
        await asyncio.to_thread(koneksi_ai.hapus, kid)
    except PermissionError as e:
        raise AppError(
            "Kunci ini datang dari backend/.env, jadi tidak bisa dihapus dari sini. "
            "Nonaktifkan saja, atau hapus barisnya di berkas itu lalu mulai ulang backend.",
            code="AI_KEY_FROM_ENV", status=409) from e
    except KeyError as e:
        raise AppError("Koneksi tidak ditemukan.", code="AI_KEY_UNKNOWN", status=404) from e
    return await _daftar_koneksi()


class AiLokalPasang(BaseModel):
    model: str = Field("", max_length=40)


@router.get("/ai-lokal")
async def status_ai_lokal():
    from ..services import ai_lokal
    return await asyncio.to_thread(ai_lokal.status)


@router.post("/ai-lokal/pasang")
async def pasang_ai_lokal(req: AiLokalPasang):
    """Memasang mesin + model sebagai pekerjaan antrean (kemajuan lewat SSE)."""
    from ..services import ai_lokal
    from ..services.jobs import queue as _queue
    model = req.model or ai_lokal.MODEL_BAWAAN
    if model not in ai_lokal.MODEL:
        raise AppError("Model AI lokal tidak dikenal.", code="AI_LOKAL_MODEL", status=422)
    job_id, created = _queue.enqueue("ai_lokal_pasang", {"model": model},
                                     dedupe_key=f"ai_lokal_pasang:{model}")
    return {"job_id": job_id, "created": created}


class AiLokalKustom(BaseModel):
    url: str = Field(..., min_length=10, max_length=500)


@router.post("/ai-lokal/kustom")
async def tambah_model_kustom(req: AiLokalKustom):
    """Model GGUF lain dari tautan Hugging Face (ukuran + sha256 dibaca dari sana)."""
    from ..services import ai_lokal
    try:
        await asyncio.to_thread(ai_lokal.tambah_kustom, req.url)
    except ValueError as e:
        raise AppError(str(e), code="AI_LOKAL_MODEL", status=422) from e
    return await asyncio.to_thread(ai_lokal.status)


@router.delete("/ai-lokal/model/{model}")
async def hapus_model_ai_lokal(model: str):
    from ..services import ai_lokal
    try:
        await asyncio.to_thread(ai_lokal.hapus_model, model)
    except ValueError as e:
        raise AppError(str(e), code="AI_LOKAL_MODEL", status=422) from e
    return await asyncio.to_thread(ai_lokal.status)


@router.delete("/api-key")
async def delete_api_key():
    if get_api_key_source() == "env":
        raise AppError(
            "Kunci ini datang dari backend/.env, jadi tidak bisa dihapus dari sini. "
            "Hapus barisnya di berkas itu lalu mulai ulang backend.",
            code="AI_KEY_FROM_ENV", status=409)
    settings_repo.delete("ai.api_key")
    log.info("API key dihapus; pemilihan klip kembali ke heuristik lokal.")
    return {"status": "ok", "message": "API key dihapus. Mode heuristik lokal aktif."}


@router.post("/model")
async def set_model(req: ModelRequest):
    """
    Model pilihan, disimpan di server.

    Dulu ini hanya ada di localStorage peramban — yang berarti memilih model di
    laptop tidak berpengaruh apa pun saat aplikasi yang sama dibuka dari HP.
    """
    value = req.model.strip()
    if value:
        settings_repo.set_value("ai.model", value)
    else:
        settings_repo.delete("ai.model")
    return {"status": "ok", "model": value}


# --- Bahasa subtitle ----------------------------------------------------------

# Yang dipajang di antarmuka. Bukan daftar tertutup — kolom isian bebas ada di
# bawahnya, dan apa pun yang tidak ada di sini tetap bisa diketik.
BAHASA_UMUM = [
    ("id", "Indonesia"), ("en", "Inggris"), ("ms", "Melayu"),
    ("ja", "Jepang"), ("ko", "Korea"), ("zh", "Mandarin"),
    ("ar", "Arab"), ("es", "Spanyol"), ("pt", "Portugis"),
    ("fr", "Prancis"), ("de", "Jerman"), ("hi", "Hindi"),
    ("th", "Thai"), ("vi", "Vietnam"), ("tr", "Turki"), ("ru", "Rusia"),
]

_KODE = re.compile(r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})?$")


class BahasaRequest(BaseModel):
    langs: List[str] = Field(default_factory=list)


class TerjemahOtomatisRequest(BaseModel):
    bahasa: str = Field("", max_length=12, pattern=r"^[A-Za-z-]*$")


@router.get("/terjemah-otomatis")
async def lihat_terjemah_otomatis():
    """
    Bahasa terjemahan otomatis untuk video berbahasa asing.

    `pilihan` adalah setelannya ("ikut" = bahasa aplikasi, "mati", atau kode
    bahasa); `bahasa` adalah hasilnya saat ini ("" = mati).
    """
    from ..services.terjemah import bahasa_otomatis, pilihan_otomatis
    return {"bahasa": bahasa_otomatis(), "pilihan": pilihan_otomatis()}


@router.post("/terjemah-otomatis")
async def atur_terjemah_otomatis(req: TerjemahOtomatisRequest):
    settings_repo.set_value("terjemah.otomatis", req.bahasa.strip() or "mati")
    from ..services.terjemah import bahasa_otomatis, pilihan_otomatis
    return {"bahasa": bahasa_otomatis(), "pilihan": pilihan_otomatis()}


@router.get("/languages")
async def daftar_bahasa():
    """Bahasa pilihan yang berlaku, plus daftar yang ditawarkan antarmuka."""
    return {
        "langs": list(get_caption_langs()),
        "default": list(CAPTION_LANGS),
        "common": [{"code": k, "label": v} for k, v in BAHASA_UMUM],
    }


@router.post("/languages")
async def set_bahasa(req: BahasaRequest):
    """
    Urutan bahasa caption yang dicoba lebih dulu.

    Kosong = kembali ke bawaan. Dan apa pun isinya, ini BUKAN batas: kalau tidak
    satu pun bahasa di daftar ini dimiliki videonya, sistem tetap memakai bahasa
    yang benar-benar ada di video itu. Daftar ini hanya menyatakan urutan pilihan.
    """
    bersih: list[str] = []
    for kode in req.langs:
        kode = (kode or "").strip()
        if not kode:
            continue
        if not _KODE.match(kode):
            raise AppError(f"Kode bahasa tidak dikenal: {kode!r}. "
                           "Contoh yang benar: id, en, ja, pt-BR.",
                           code="BAHASA_TIDAK_SAH", status=422)
        if kode not in bersih:
            bersih.append(kode)

    if bersih:
        settings_repo.set_value("transcript.langs", ",".join(bersih))
    else:
        settings_repo.delete("transcript.langs")
    return {"status": "ok", "langs": list(get_caption_langs())}


class SakelarRequest(BaseModel):
    aktif: bool


@router.post("/buang-gumam")
async def set_buang_gumam(req: SakelarRequest):
    """
    Membuang bunyi ragu ("ee", "eh", "mmm", "h") dari subtitle klip berikutnya.

    Tidak menyentuh transkrip aslinya — yang diucapkan memang itu, dan transkrip
    yang berbohong akan merusak pencarian momen. Yang disaring hanya baris yang
    ditulis ke layar.
    """
    settings_repo.set_value("subtitle.buang_gumam", "1" if req.aktif else "0")
    return {"status": "ok", "aktif": req.aktif}


# Sakelar peningkatan klip. Nama di respons /settings -> kunci setelan.
#   selaras_waktu : waktu kata dirapikan ke suaranya (services/selaras_waktu.py)
#   kata_tekan    : kata penting diusulkan otomatis (services/kata_tekan.py)
#   dengar_tawa   : tawa di seluruh video ikut memilih klip (peristiwa_suara.py)
#   kosakata      : nama kanal dan judul dikirim ke Whisper (kamus_koreksi.py)
SAKELAR_KLIP = {
    "selaras_waktu": "subtitle.selaras_waktu",
    "kata_tekan": "subtitle.kata_tekan",
    "dengar_tawa": "analisis.dengar_tawa",
    "kosakata": "subtitle.kosakata",
}


class KamusKoreksiRequest(BaseModel):
    pasangan: list[dict] = Field(default_factory=list, max_length=400)


@router.post("/kamus-koreksi")
async def set_kamus_koreksi(req: KamusKoreksiRequest):
    """
    Menyimpan kamus koreksi subtitle (services/kamus_koreksi.py).

    Yang kembali adalah kamus SESUDAH dibersihkan: pasangan ganda, kosong, atau
    yang tidak mengubah apa pun dibuang, dan antarmuka menampilkan hasil itu,
    bukan yang diketik.
    """
    from ..services import kamus_koreksi
    return {"status": "ok", "pasangan": kamus_koreksi.simpan(req.pasangan)}


class SakelarKlipRequest(BaseModel):
    nama: str
    aktif: bool


@router.post("/sakelar-klip")
async def set_sakelar_klip(req: SakelarKlipRequest):
    """
    Menyalakan atau mematikan satu peningkatan klip. Berlaku untuk analisis
    dan klip BERIKUTNYA; yang sudah ada tidak diubah.
    """
    kunci = SAKELAR_KLIP.get(req.nama)
    if kunci is None:
        raise InvalidInput("Sakelar ini tidak dikenal.")
    settings_repo.set_value(kunci, "1" if req.aktif else "0")
    return {"status": "ok", "nama": req.nama, "aktif": req.aktif}


class LajuRequest(BaseModel):
    nilai: str


@router.post("/render-fps")
async def set_render_fps(req: LajuRequest):
    """
    Laju bingkai hasil render: ikut sumber, atau dipatok 30.

    Sampai 5 Oktober 2026 selalu 30, dan itu yang membuat klip gameplay 60 fps
    terlihat buruk di YouTube sementara resolusi dan bitrate-nya baik.
    """
    nilai = req.nilai.strip().lower()
    if nilai not in ("sumber", "30"):
        raise AppError("Pilihan laju bingkai harus 'sumber' atau '30'.",
                       code="FPS_TIDAK_DIKENAL", status=422)
    settings_repo.set_value("render.fps", nilai)
    return {"status": "ok", "nilai": nilai}


class SuaraRequest(BaseModel):
    nilai: str


@router.post("/suara")
async def set_suara(req: SuaraRequest):
    """Perapian suara saat render: mati, seimbang, atau bersih."""
    from ..services.render import SUARA_RANTAI
    nilai = req.nilai.strip()
    if nilai not in SUARA_RANTAI:
        raise AppError(f"Pilihan suara '{nilai}' tidak dikenali.",
                       code="SUARA_TIDAK_DIKENAL", status=422)
    settings_repo.set_value("render.suara", nilai)
    return {"status": "ok", "nilai": nilai}


@router.post("/mati")
async def matikan(request: Request):
    """
    Mematikan OmniClip.

    Hanya dari komputer yang menjalankannya. OmniClip bisa dibuka dari HP lewat
    jaringan, dan tombol mati yang bisa ditekan dari sana berarti siapa pun di
    jaringan yang sama bisa menghentikan render orang lain.
    """
    from ..services.hidup import berhenti
    asal = (request.client.host if request.client else "") or ""
    if asal not in ("127.0.0.1", "::1", "localhost"):
        raise AppError("OmniClip hanya bisa dimatikan dari komputer yang menjalankannya.",
                       code="MATI_BUKAN_LOKAL", status=403)
    berhenti()
    return {"status": "ok", "pesan": "OmniClip berhenti. Tab ini boleh ditutup."}


# --- Pemakaian AI ---------------------------------------------------------------
@router.get("/pemakaian-ai")
async def pemakaian_ai(hari: int = Query(7, ge=1, le=30)):
    """
    Berapa panggilan dan token AI yang terpakai, dan sisa jatah hari ini.

    Jatah gratis Gemini 20 permintaan per model per project per hari, jadi
    "masih sisa berapa" bukan rasa ingin tahu melainkan syarat untuk bisa
    merencanakan hari.
    """
    from ..services.pemakaian_ai import ringkas
    return await asyncio.to_thread(ringkas, hari)


# --- Kesehatan sistem -----------------------------------------------------------
@router.get("/kesehatan")
async def kesehatan():
    """
    Satu layar untuk "apakah semuanya baik-baik saja".

    Sebelum ini, semua yang dilaporkan di sini hanya terlihat di log: encoder
    mana yang dipakai, apakah server PO Token menyala, cookies masih hidup atau
    tidak. Artinya satu-satunya cara pemiliknya tahu ada yang rusak adalah
    dengan menemukan hasil yang salah — dan itu selalu terjadi di tengah
    pekerjaan.

    Tiap baris menyebut keadaan DAN akibatnya bila ia mati, karena "POT: mati"
    tidak berarti apa-apa bagi yang tidak menulis kodenya.
    """
    import asyncio

    from ..services import cookies as ck
    from ..services import alat_yt, enkoder, fonts, google_upload
    from ..version import __version__

    def _kumpul() -> dict:
        baris = []

        enc = enkoder.pilih()
        baris.append({
            "nama": "Encoder video",
            "nilai": f"{enc['nama']} ({enc.get('ffmpeg', '')})",
            "baik": enc["nama"] != "x264",
            "akibat": "Render tetap jalan memakai prosesor, sekitar 1,6 kali lebih lambat.",
        })

        alat = dict(getattr(alat_yt, "_status", {}) or {})
        pot = str(alat.get("pot") or "belum disiapkan")
        baris.append({
            "nama": "PO Token YouTube",
            "nilai": pot,
            "baik": pot.startswith("http"),
            "akibat": "Tanpa ini YouTube bisa menolak unduhan dengan "
                      "\"Sign in to confirm you're not a bot\".",
        })
        deno = str(alat.get("deno") or "belum disiapkan")
        baris.append({
            "nama": "Runtime JavaScript (Deno)",
            "nilai": "terpasang" if deno.startswith("/") or ":\\" in deno else deno,
            "baik": deno.startswith("/") or ":\\" in deno,
            "akibat": "Sama seperti PO Token: unduhan YouTube bisa ditolak.",
        })

        # Cookies punya TIGA keadaan, bukan dua, dan menyebutnya dua membuat
        # yang paling disarankan terbaca seperti kelalaian.
        #
        # Dilaporkan pemiliknya 9 Oktober 2026: ia melihat "tidak dipakai" lalu
        # menyalakannya terus-menerus, padahal dari jaringan yang sehat cookies
        # MENGURANGI pilihan resolusi (12 format tanpa, 7 dengan). Yang benar
        # untuk kebanyakan orang adalah siaga: tersimpan, dikirim hanya saat
        # YouTube menolak. Lihat `cookies.KUNCI_SIAGA`.
        aktif = ck.aktif()
        siaga = ck.siaga()
        if aktif:
            nilai, baik = "dipakai terus", True
            akibat = ("Dari jaringan yang sehat ini justru mengurangi pilihan "
                      "resolusi. Pertimbangkan mode cadangan di Pengaturan.")
        elif siaga:
            nilai, baik = f"siaga ({siaga})", True
            akibat = ("Sesi login sudah siap dan akan dipakai sendiri begitu "
                      "YouTube menuduh bot.")
        else:
            nilai, baik = "belum disiapkan", False
            akibat = ("Begitu YouTube menandai jaringan Anda sebagai bot, "
                      "unduhan berhenti dan tidak ada sesi login untuk "
                      "menembusnya. Siapkan di Pengaturan, bagian Cookies.")
        baris.append({"nama": "Cookies YouTube", "nilai": nilai,
                      "baik": baik, "akibat": akibat})

        g = google_upload.status()
        baris.append({
            "nama": "Akun Google profil ini",
            "nilai": g.get("email") or ("tersambung" if g.get("connected") else "belum tersambung"),
            "baik": bool(g.get("connected")),
            "akibat": "Unggah ke YouTube dan Drive tidak bisa jalan.",
        })

        from ..services import koneksi_ai as _kon
        aktif_ai = _kon.rantai()
        baris.append({
            "nama": "Koneksi AI",
            "nilai": (f"{len(aktif_ai)} aktif, utama {aktif_ai[0]['nama']}" if aktif_ai
                      else "belum diisi"),
            "baik": bool(aktif_ai),
            "akibat": "Pemilihan klip dan sutradara bingkai memakai mesin lokal.",
        })

        ada_font = [f for f in fonts.terpasang() if f["ada"]]
        baris.append({
            "nama": "Font aksara non-Latin",
            "nilai": ", ".join(f["keluarga"] for f in ada_font) or "belum ada (diunduh saat dipakai)",
            "baik": True,
            "akibat": "Diunduh sendiri saat pertama kali ada subtitle Jepang, Korea, "
                      "Mandarin, atau Arab.",
        })

        import shutil as _sh
        from .. import config as cfg
        try:
            _, _, sisa = _sh.disk_usage(cfg.STORAGE_DIR)
        except OSError:
            sisa = 0
        baris.append({
            "nama": "Sisa ruang cakram",
            "nilai": f"{sisa / 1e9:.0f} GB",
            "baik": sisa > 15e9,
            "akibat": "Render dan unduhan gagal di tengah jalan bila ruangnya habis.",
        })
        return {"versi": __version__, "baris": baris}

    return await asyncio.to_thread(_kumpul)


# --- Ruang cakram dan cadangan --------------------------------------------------
class BuangRequest(BaseModel):
    folder: str
    berkas: List[str]


class PulihRequest(BaseModel):
    berkas: str


@router.get("/ruang")
async def ruang():
    """Pemakaian cakram per folder, dan video sumber terbesar."""
    from ..services.pemeliharaan import rinci
    return await asyncio.to_thread(rinci)


@router.post("/ruang/buang")
async def ruang_buang(req: BuangRequest):
    from ..services.pemeliharaan import buang
    return await asyncio.to_thread(buang, req.folder, req.berkas)


class BersihOtomatisRequest(BaseModel):
    aktif: Optional[bool] = None
    sumber: Optional[bool] = None
    klip: Optional[bool] = None
    hari: Optional[int] = Field(None, ge=7, le=365)
    selesai_hari: Optional[int] = Field(None, ge=1, le=365)


@router.get("/bersih-otomatis")
async def bersih_otomatis_lihat():
    """Setelan pembersihan otomatis dan daftar yang akan dibuang menurutnya."""
    from ..services import bersih_otomatis as bo
    r = await asyncio.to_thread(bo.rencana)
    for k in r["klip"]:
        k.pop("path", None)
    return r


@router.post("/bersih-otomatis")
async def bersih_otomatis_atur(req: BersihOtomatisRequest):
    from ..services import bersih_otomatis as bo
    return await asyncio.to_thread(bo.atur, **req.model_dump())


@router.post("/bersih-otomatis/jalankan")
async def bersih_otomatis_jalankan():
    """Membuang daftar `rencana` sekarang juga (tombol "Bersihkan sekarang")."""
    from ..services import bersih_otomatis as bo
    return await asyncio.to_thread(bo.jalankan, paksa=True)


@router.get("/cadangan")
async def cadangan_daftar():
    from ..services.pemeliharaan import daftar_cadangan
    return {"cadangan": await asyncio.to_thread(daftar_cadangan)}


@router.post("/cadangan")
async def cadangan_buat():
    from ..services.pemeliharaan import cadangkan
    return await asyncio.to_thread(cadangkan)


@router.post("/cadangan/pulihkan")
async def cadangan_pulihkan(req: PulihRequest):
    from ..services.pemeliharaan import siapkan_pulih
    return await asyncio.to_thread(siapkan_pulih, req.berkas)


@router.delete("/cadangan/pulihkan")
async def cadangan_batal():
    from ..services.pemeliharaan import batalkan_pulih
    batalkan_pulih()
    return {"status": "ok"}


# --- Lokasi penyimpanan -------------------------------------------------------

class PenyimpananRequest(BaseModel):
    folder: str = Field(..., description="Folder tujuan penyimpanan")


def _ringkas_penyimpanan() -> dict:
    import shutil as _sh
    from .. import config as cfg

    sekarang = cfg.STORAGE_DIR
    try:
        _, _, sisa = _sh.disk_usage(sekarang)
    except OSError:
        sisa = 0

    # Saran hanya diberikan saat terbungkus: dari kode sumber, penyimpanan
    # memang sudah berada di dalam repositori dan tidak ada yang perlu pindah.
    saran = ""
    if cfg.FROZEN:
        calon = Path(sys.executable).resolve().parent.parent / "OmniClip-Data"
        if calon.resolve() != sekarang.resolve():
            saran = str(calon)

    def _isi(d: Path) -> dict:
        """
        Ukuran dan jumlah berkas satu folder, supaya membersihkannya jadi
        keputusan dan bukan tebakan.

        Subfolder ikut dihitung: klip jadi disimpan per profil, jadi hitungan
        yang berhenti di tingkat teratas menunjukkan nol pada folder yang
        isinya puluhan gigabita.
        """
        total = jumlah = 0
        try:
            for f in d.rglob("*"):
                if f.is_file():
                    jumlah += 1
                    total += f.stat().st_size
        except OSError:
            pass
        return {"folder": str(d), "ukuran": total, "jumlah": jumlah}

    return {
        "folder": str(sekarang),
        "sisa_ruang": sisa,
        "dari_sumber": not cfg.FROZEN,
        "saran": saran,
        "dikunci_env": bool(os.getenv("OMNICLIP_STORAGE", "").strip()),
        "menunggu_pindah": (cfg._user_data_dir() / "pindah-dari.txt").is_file(),
        # Dua folder yang isinya paling besar dan paling sering dibuka sendiri.
        "unduhan": _isi(cfg.DOWNLOAD_DIR),
        "klip": _isi(cfg.CLIPS_DIR),
    }


@router.get("/penyimpanan")
async def lihat_penyimpanan():
    """Di mana klip dan unduhan disimpan sekarang."""
    return await asyncio.to_thread(_ringkas_penyimpanan)


@router.post("/penyimpanan")
async def pindah_penyimpanan(req: PenyimpananRequest):
    """
    Menunjuk folder penyimpanan yang baru.

    Pemindahannya TIDAK dikerjakan di sini. Basis data sedang terbuka oleh
    proses ini, dan memindahkan berkas SQLite yang sedang dipakai adalah cara
    yang rapi untuk merusaknya. Yang ditulis di sini hanya dua berkas penunjuk;
    perpindahannya terjadi saat aplikasi dijalankan berikutnya, sebelum satu
    koneksi pun dibuka.
    """
    from .. import config as cfg

    if os.getenv("OMNICLIP_STORAGE", "").strip():
        raise AppError("Lokasi penyimpanan sedang dipaksa lewat OMNICLIP_STORAGE.",
                       code="STORAGE_LOCKED", status=409)
    if not cfg.FROZEN:
        raise AppError("Dijalankan dari kode sumber, penyimpanan mengikuti folder proyek.",
                       code="STORAGE_FROM_SOURCE", status=409)

    tujuan = Path(req.folder.strip()).expanduser()
    if not str(tujuan).strip():
        raise AppError("Folder tujuan kosong.", code="STORAGE_EMPTY", status=422)
    if not cfg._bisa_ditulis(tujuan):
        raise AppError(f"Folder {tujuan} tidak bisa ditulis.",
                       code="STORAGE_NOT_WRITABLE", status=422)
    if tujuan.resolve() == cfg.STORAGE_DIR.resolve():
        return {"status": "ok", "folder": str(tujuan), "perlu_restart": False}

    data = cfg._user_data_dir()
    data.mkdir(parents=True, exist_ok=True)
    (data / "lokasi-penyimpanan.txt").write_text(str(tujuan.resolve()), encoding="utf-8")
    (data / "pindah-dari.txt").write_text(str(cfg.STORAGE_DIR.resolve()), encoding="utf-8")
    log.info("Penyimpanan akan dipindahkan ke %s saat aplikasi dijalankan lagi.", tujuan)
    return {"status": "ok", "folder": str(tujuan.resolve()), "perlu_restart": True}


@router.post("/penyimpanan/buka")
async def buka_penyimpanan():
    """Membuka folder penyimpanan di pengelola berkas sistem."""
    import subprocess
    from .. import config as cfg

    folder = str(cfg.STORAGE_DIR)
    try:
        if sys.platform == "win32":
            os.startfile(folder)                     # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder], close_fds=True)
        else:
            subprocess.Popen(["xdg-open", folder], close_fds=True)
    except OSError as e:
        raise AppError(f"Tidak bisa membuka folder: {e}",
                       code="STORAGE_OPEN_FAILED", status=500) from e
    return {"status": "ok", "folder": folder}


class FolderRequest(BaseModel):
    jenis: str = Field(..., description="unduhan | klip")
    folder: str = Field("", description="Kosongkan untuk kembali ke bawaan")
    pindahkan: bool = Field(True, description="Ikut memindahkan berkas yang sudah ada")


_JENIS = {"unduhan", "klip"}


@router.post("/penyimpanan/folder")
async def atur_folder(req: FolderRequest):
    """
    Memindahkan folder unduhan atau klip jadi ke tempat lain.

    Berkas yang sudah ada IKUT pindah, sebagai pekerjaan berlatar dengan
    persentase dan tombol batal. Versi sebelumnya hanya menulis penunjuk
    foldernya dan meninggalkan berkasnya di tempat lama, dan dari luar itu
    tidak bisa dibedakan dari tombol yang rusak: foldernya tetap terlihat
    seperti semula dan tidak ada satu pun tanda bahwa sesuatu sedang terjadi.

    `pindahkan=False` mempertahankan perilaku lama, untuk folder yang isinya
    memang ingin ditinggal di tempatnya.
    """
    from .. import config as cfg
    from ..services.jobs import queue

    if req.jenis not in _JENIS:
        raise AppError("Jenis folder tidak dikenal.", code="FOLDER_UNKNOWN", status=422)

    data = cfg._user_data_dir()
    data.mkdir(parents=True, exist_ok=True)
    penunjuk = data / f"lokasi-{req.jenis}.txt"
    sekarang = (cfg.DOWNLOAD_DIR if req.jenis == "unduhan" else cfg.CLIPS_DIR).resolve()

    pilihan = req.folder.strip()
    if not pilihan:
        bawaan = (cfg.STORAGE_DIR /
                  ("local_downloads" if req.jenis == "unduhan" else "edited_clips"))
        tujuan = bawaan.resolve()
    else:
        tujuan = Path(pilihan).expanduser()
        if not cfg._bisa_ditulis(tujuan):
            raise AppError(f"Folder {tujuan} tidak bisa ditulis.",
                           code="FOLDER_NOT_WRITABLE", status=422)
        tujuan = tujuan.resolve()

    if tujuan == sekarang:
        return {"status": "ok", "folder": str(tujuan), "job_id": None,
                "perlu_restart": False, "sudah_di_sana": True}
    if tujuan.is_relative_to(sekarang):
        raise AppError("Folder tujuan berada di dalam folder asalnya.",
                       code="FOLDER_NESTED", status=422)

    if not req.pindahkan:
        if pilihan:
            penunjuk.write_text(str(tujuan), encoding="utf-8")
        else:
            penunjuk.unlink(missing_ok=True)
        log.info("Folder %s diarahkan ke %s tanpa memindahkan berkas", req.jenis, tujuan)
        return {"status": "ok", "folder": str(tujuan), "job_id": None,
                "perlu_restart": True, "kembali_ke_bawaan": not pilihan}

    job_id, _ = queue.enqueue("pindah_folder",
                              {"jenis": req.jenis, "tujuan": str(tujuan)},
                              lane="cpu")
    log.info("Folder %s dipindahkan ke %s (job %s)", req.jenis, tujuan, job_id)
    return {"status": "ok", "folder": str(tujuan), "job_id": job_id,
            "perlu_restart": False, "kembali_ke_bawaan": not pilihan}


@router.post("/penyimpanan/folder/buka")
async def buka_folder(req: FolderRequest):
    """Membuka salah satu folder di pengelola berkas sistem."""
    import subprocess
    from .. import config as cfg

    if req.jenis not in _JENIS:
        raise AppError("Jenis folder tidak dikenal.", code="FOLDER_UNKNOWN", status=422)
    folder = str(cfg.DOWNLOAD_DIR if req.jenis == "unduhan" else cfg.CLIPS_DIR)
    try:
        if sys.platform == "win32":
            os.startfile(folder)                     # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder], close_fds=True)
        else:
            subprocess.Popen(["xdg-open", folder], close_fds=True)
    except OSError as e:
        raise AppError(f"Tidak bisa membuka folder: {e}",
                       code="FOLDER_OPEN_FAILED", status=500) from e
    return {"status": "ok", "folder": folder}


# ---------------------------------------------------------------------------
# Cookies YouTube
#
# Diletakkan di sini dan bukan di variabel lingkungan karena pesan yang
# meminta cookies muncul di dalam aplikasi, sementara `OMNICLIP_COOKIES_FILE`
# hanya bisa disetel SEBELUM aplikasi dijalankan. Untuk exe yang diklik dua
# kali, saran itu tidak bisa dituruti sama sekali.
# ---------------------------------------------------------------------------
class CookiesRequest(BaseModel):
    mode: str = Field("mati", description="mati | browser | berkas")
    browser: str = ""
    profil: str = ""


@router.get("/sampah")
async def lihat_sampah():
    """
    Berkas yang tidak mungkin berguna lagi, beserta alasannya satu per satu.

    Murah: hanya nama, ukuran, dan waktu sentuh terakhir. Yang menuntut membuka
    isi berkas ada di `/sampah/periksa`, dan itu tidak pernah berjalan sendiri.
    """
    from ..services import sampah

    return await asyncio.to_thread(sampah.pindai)


@router.post("/sampah/periksa")
async def periksa_sampah_rusak():
    """
    Memeriksa isi tiap berkas media dengan ffprobe. Mahal, jadi diminta sendiri.

    Dipisah karena harganya berbeda jauh dari pemindaian biasa: ini membuka
    tiap berkas dan menunggu jawabannya.
    """
    from ..services import sampah

    return await asyncio.to_thread(sampah.periksa_rusak)


class SampahRequest(BaseModel):
    jalur: Optional[List[str]] = None


@router.post("/sampah/buang")
async def buang_sampah(req: SampahRequest | None = None):
    """
    Membuang sampah. Tanpa daftar jalur, seluruh hasil pemindaian.

    Jalur yang dikirim diperiksa dua kali di lapisan layanan: harus di dalam
    folder yang dikelola OmniClip, dan harus muncul di hasil pemindaian saat
    ini. Yang kedua membuat permintaan tidak bisa menghapus berkas apa pun yang
    kebetulan ada di sana.
    """
    from ..services import sampah

    return await asyncio.to_thread(sampah.bersihkan, (req.jalur if req else None))


@router.get("/cookies")
async def lihat_cookies(periksa: bool = False):
    """
    Pilihan cookies yang berlaku, plus browser yang ada di komputer ini.

    `periksa=1` ikut MENGUJI tiap browser: apakah ia benar-benar bisa memberi
    sesi YouTube yang login. Itu beda penting, bukan hiasan. Di Windows,
    yt-dlp 2026.08.19 belum mengerti app-bound encryption milik Chrome dan Edge
    sejak versi 127, jadi browser itu bisa terpasang, pemakainya login, dan
    pembacaan cookie-nya tetap gagal. Daftar tanpa pengujian akan menawarkan
    pilihan yang tidak pernah bekerja.
    """
    from ..services import cookies as ck

    def baca():
        s = ck.sumber()
        if periksa:
            return {**s, "browser_tersedia": ck.cari_yang_login(),
                    "diperiksa": True, "sudah_ditanya": ck.sudah_ditanya(),
                    "siaga": ck.siaga()}
        return {**s, "browser_tersedia": ck.daftar_browser(),
                "diperiksa": False, "sudah_ditanya": ck.sudah_ditanya(),
                "siaga": ck.siaga()}

    return await asyncio.to_thread(baca)


@router.post("/cookies/siapkan")
async def siapkan_cookies(req: CookiesRequest):
    """
    Menyimpan browser sebagai cookies SIAGA: siap, tapi belum dikirim.

    Beda dari `POST /cookies` yang langsung menyalakannya. Yang dipakai kartu
    di Beranda adalah jalur ini, karena menyalakan cookies dari jaringan yang
    sehat justru merugikan: terukur 9 Oktober 2026, tanpa cookies 12 format,
    dengan cookies 7. Yang menyalakannya adalah penolakan pertama dari YouTube.
    Lihat `cookies.KUNCI_SIAGA`.
    """
    from ..services import cookies as ck

    def kerja():
        h = ck.periksa_browser(req.browser)
        if not h["login"]:
            raise ValueError(h["galat"] or "Browser ini tidak sedang login ke YouTube.")
        ck.simpan_siaga(req.browser)
        ck.tandai_ditanya()
        return {**ck.sumber(), "siaga": ck.siaga(), "sudah_ditanya": True}

    try:
        return await asyncio.to_thread(kerja)
    except ValueError as e:
        raise AppError(str(e), code="COOKIES_INVALID", status=422) from e


@router.post("/cookies/lewati")
async def lewati_pertanyaan_cookies():
    """
    "Nanti saja" pada pertanyaan di Beranda.

    Pertanyaannya tidak muncul lagi, dan cookies tetap mati. Yang dicatat
    bukan "cookies dimatikan" melainkan "sudah ditanya": keduanya dipisah
    supaya aplikasi tidak pernah bertanya dua kali hal yang sama.
    """
    from ..services import cookies as ck

    def kerja():
        ck.tandai_ditanya()
        return {**ck.sumber(), "sudah_ditanya": True, "siaga": ck.siaga()}

    return await asyncio.to_thread(kerja)


@router.post("/cookies")
async def atur_cookies(req: CookiesRequest):
    from ..services import cookies as ck

    try:
        return await asyncio.to_thread(
            ck.simpan, req.mode, browser=req.browser, profil=req.profil)
    except ValueError as e:
        raise AppError(str(e), code="COOKIES_INVALID", status=422) from e


@router.post("/cookies/berkas")
async def unggah_cookies(berkas: UploadFile = File(...)):
    """Menerima cookies.txt format Netscape."""
    from .. import config as cfg
    from ..services import cookies as ck

    isi = await berkas.read()
    if len(isi) > 8 * 1024 * 1024:
        raise AppError("Berkas cookies terlalu besar (maksimal 8 MB).",
                       code="COOKIES_TOO_BIG", status=413)
    try:
        jalur = await asyncio.to_thread(
            ck.simpan_berkas_unggahan, isi, Path(cfg.STORAGE_DIR) / "cookies")
        return await asyncio.to_thread(ck.simpan, "berkas", berkas=jalur)
    except ValueError as e:
        raise AppError(str(e), code="COOKIES_INVALID", status=422) from e


@router.post("/cookies/uji")
async def uji_cookies():
    """
    Menguji cookies dengan permintaan sungguhan ke YouTube, dan
    membandingkannya dengan permintaan tanpa cookies.

    Perbandingannya yang penting, bukan angka tunggalnya: cookies yang "bisa
    dibaca" tetap bisa menghasilkan nol format yang bisa diunduh, dan satu-
    satunya cara mengetahuinya adalah meminta keduanya berdampingan.
    """
    from ..services import cookies as ck

    return await asyncio.to_thread(ck.uji)


@router.delete("/cookies")
async def matikan_cookies():
    from ..services import cookies as ck

    return await asyncio.to_thread(ck.simpan, "mati")


# ---------------------------------------------------------------------------
# Pustaka yang memperbarui dirinya sendiri
# ---------------------------------------------------------------------------
@router.get("/pustaka")
async def lihat_pustaka():
    from ..services import pustaka as P

    def baca():
        return {
            "paket": [
                {
                    "nama": nama,
                    "versi": P.versi_terpasang(nama),
                    "dari_pembaruan": bool(P.versi_aktif(nama)),
                    "alasan": alasan,
                }
                for nama, (_, alasan) in P.OTOMATIS.items()
            ],
            "folder": str(P.folder_overlay()),
        }

    return await asyncio.to_thread(baca)


@router.post("/pustaka/periksa")
async def periksa_pustaka():
    """Memeriksa PyPI sekarang juga, melewati jeda dua belas jam."""
    from ..services import pustaka as P

    hasil = await asyncio.to_thread(P.perbarui_semua, paksa=True)
    return {"hasil": hasil,
            "perlu_restart": any(h.get("dipasang") for h in hasil)}


# ---------------------------------------------------------------------------
# Penjelajah folder
#
# Menggantikan `window.prompt` yang meminta jalur diketik penuh. Itu hampir
# mustahil dilakukan benar — jalur seperti
# "/media/ynot/744E3DDC4E3D97B6/Projek Coding/OmniClip" harus disalin dari
# tempat lain, dan satu salah ketik berarti folder yang tidak ada.
#
# Kenapa dijelajahi lewat backend, bukan dengan pemilih folder peramban:
# peramban TIDAK PERNAH memberi halaman web jalur berkas sungguhan.
# `<input webkitdirectory>` memberi nama berkas di dalam folder, bukan letak
# folder itu di cakram, dan `showDirectoryPicker()` memberi pegangan yang hanya
# berlaku di dalam peramban — ffmpeg tidak bisa memakainya. Dialog milik sistem
# operasi juga bukan jawaban: ia akan muncul di komputer yang menjalankan
# backend, bukan di perangkat yang sedang dipakai.
#
# Endpoint ini hanya mendaftar NAMA folder; isi berkas tidak pernah dibuka. Ia
# berada di balik gerbang kata sandi yang sama dengan seluruh API.
# ---------------------------------------------------------------------------
def _tempat_umum() -> list[dict]:
    """Titik awal yang masuk akal, supaya jarang perlu menyusur jauh."""
    rumah = Path.home()
    calon: list[tuple[str, Path]] = [("Home", rumah)]
    for nama, sub in (("Desktop", "Desktop"), ("Unduhan", "Downloads"),
                      ("Video", "Videos"), ("Dokumen", "Documents")):
        calon.append((nama, rumah / sub))

    # Cakram dan media yang terpasang — di situlah ruang besar biasanya berada,
    # dan justru itu yang dicari saat memindahkan folder unduhan.
    akar: list[Path] = []
    if sys.platform == "win32":
        akar = [Path(f"{huruf}:\\") for huruf in "CDEFGHIJKLMNOPQRSTUVWXYZ"]
    elif sys.platform == "darwin":
        akar = list(Path("/Volumes").glob("*"))
    else:
        akar = list(Path("/media").glob("*/*")) + list(Path("/mnt").glob("*"))
    for d in akar[:12]:
        calon.append((f"Cakram: {d.name or str(d)}", d))

    keluar = []
    terlihat = set()
    for nama, d in calon:
        try:
            if d.is_dir() and str(d) not in terlihat:
                terlihat.add(str(d))
                keluar.append({"nama": nama, "jalur": str(d)})
        except OSError:
            continue
    return keluar


_VIDEO_JELAJAH = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".mpg", ".mpeg", ".ts"}


@router.get("/jelajah")
async def jelajah(jalur: str = "", video: bool = False):
    """Isi sebuah folder: sub-folder, dan berkas video bila `video` benar."""
    def baca():
        d = Path(jalur).expanduser() if jalur.strip() else Path.home()
        try:
            d = d.resolve()
        except OSError:
            d = Path.home()
        if not d.is_dir():
            raise AppError(f"Folder tidak ditemukan: {d}",
                           code="FOLDER_NOT_FOUND", status=404)

        anak = []
        berkas = []
        try:
            for masuk in sorted(d.iterdir(), key=lambda x: x.name.lower()):
                # Folder tersembunyi disembunyikan: ia bukan tempat menaruh
                # video, dan menampilkannya membuat daftar Home tidak terbaca.
                if masuk.name.startswith("."):
                    continue
                try:
                    if masuk.is_dir():
                        anak.append({"nama": masuk.name, "jalur": str(masuk)})
                    elif video and masuk.suffix.lower() in _VIDEO_JELAJAH and masuk.is_file():
                        berkas.append({"nama": masuk.name, "jalur": str(masuk),
                                       "mb": round(masuk.stat().st_size / 1e6)})
                except OSError:
                    continue
        except PermissionError:
            raise AppError("Folder ini tidak bisa dibuka (izin ditolak).",
                           code="FOLDER_DENIED", status=403) from None

        induk = str(d.parent) if d.parent != d else ""
        return {
            "jalur": str(d),
            "induk": induk,
            "bisa_ditulis": os.access(d, os.W_OK),
            "folder": anak[:500],
            "berkas": berkas[:500],
            "tempat_umum": _tempat_umum(),
        }

    return await asyncio.to_thread(baca)


class FolderBaruRequest(BaseModel):
    induk: str
    nama: str


@router.post("/jelajah/buat")
async def buat_folder(req: FolderBaruRequest):
    """Membuat sub-folder baru dari dalam dialog pemilih."""
    def kerja():
        nama = req.nama.strip()
        # Nama yang mengandung pemisah jalur bukan "nama folder baru", melainkan
        # cara menulis di tempat lain.
        if not nama or nama in (".", "..") or "/" in nama or "\\" in nama:
            raise AppError("Nama folder tidak sah.", code="FOLDER_NAME", status=422)
        induk = Path(req.induk).expanduser().resolve()
        if not induk.is_dir():
            raise AppError("Folder induk tidak ditemukan.",
                           code="FOLDER_NOT_FOUND", status=404)
        baru = induk / nama
        try:
            baru.mkdir(exist_ok=True)
        except OSError as e:
            raise AppError(f"Tidak bisa membuat folder: {e}",
                           code="FOLDER_CREATE_FAILED", status=500) from e
        return {"jalur": str(baru)}

    return await asyncio.to_thread(kerja)
