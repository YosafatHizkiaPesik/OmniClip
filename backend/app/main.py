"""Aplikasi FastAPI OmniClip: lifespan, middleware, dan pendaftaran router."""

import logging
import time
from contextlib import asynccontextmanager

# Overlay pustaka dipasang SEBELUM impor apa pun yang memakainya.
#
# Sekali sebuah modul masuk ke `sys.modules`, mengubah `sys.path` tidak lagi
# berpengaruh — jadi baris ini tidak bisa dipindahkan ke bawah, dan tidak bisa
# ditaruh di dalam lifespan. Lihat services/pustaka.py.
from .services import pustaka as _pustaka

_PUSTAKA_AKTIF = _pustaka.aktifkan()
_pustaka.periksa_kesehatan()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response

from .config import ALLOWED_ORIGINS, FRONTEND_DIST, HOST, require_ffmpeg
from .db import run_migrations
from .errors import NotFound, register_exception_handlers
from .routers import aset as aset_router
from .routers import komentar as komentar_router
from .routers import channel as channel_router
from .routers import auth as auth_router
from .routers import clips as clips_router
from .routers import jobs as jobs_router
from .routers import judul as judul_router
from .routers import media as media_router
from .routers import profil as profil_router
from .routers import projects as projects_router
from .routers import settings as settings_router
from .routers import update as update_router
from .routers import uploads as uploads_router
from .routers import videos as videos_router
from .montase import router as montase_router
from .montase.cors import CorsBertoken
from .services import auth, cf_access
from .services.events import broker
from .services.jobs import queue
from .services.updater import pasang as run_update
from .version import __version__
from .services.pipeline import (
    run_auto_clip, run_diarize, run_download, run_render, run_retitle,
    run_tts_voice, run_upload,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("omniclip")


def _log_ke_berkas() -> None:
    """
    Catatan juga ke `logs/omniclip.log` (bergilir, 3 x 2 MB).

    Sampai 28 Oktober 2026 semua catatan hanya ke konsol, dan pada aplikasi
    terpasang konsol itu hilang begitu aplikasi ditutup. Akibatnya galat
    seperti "Error -3 while decompressing data: incorrect header check" (dua
    pekerjaan pemiliknya, 19 Oktober 2026) tidak bisa ditelusuri sama sekali:
    traceback-nya pernah ditulis, tapi tidak ke mana pun yang tersisa.
    """
    from logging.handlers import RotatingFileHandler
    from .config import LOGS_DIR
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(LOGS_DIR / "omniclip.log", maxBytes=2 * 1024 * 1024,
                                backupCount=2, encoding="utf-8", delay=True)
    except OSError:
        return
    h.setLevel(logging.INFO)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                                     datefmt="%Y-%m-%d %H:%M:%S"))
    logging.getLogger().addHandler(h)


_log_ke_berkas()


def _demo_job(ctx):
    """Job sintetis untuk memverifikasi antrean, progress, SSE, dan pembatalan."""
    steps = int(ctx.payload.get("steps", 20))
    delay = float(ctx.payload.get("delay", 0.25))
    for i in range(steps):
        ctx.check_cancelled()
        time.sleep(delay)
        ctx.progress((i + 1) / steps, stage="demo",
                     message=f"Langkah {i + 1} dari {steps}")
    return {"steps": steps}


def _log_reframe_status() -> None:
    from .services.reframe import MODEL_PATH
    try:
        import cv2  # noqa: F401
    except ImportError:
        log.warning("Smart reframe nonaktif: opencv-python-headless belum terpasang. "
                    "Klip 9:16 akan memakai bilah kabur.")
        return
    if not MODEL_PATH.is_file():
        log.warning("Smart reframe nonaktif: model YuNet tidak ada di %s. "
                    "Lihat requirements.txt untuk perintah unduhnya.", MODEL_PATH)
        return
    from .services.reframe import SFACE_PATH
    if SFACE_PATH.is_file():
        log.info("Smart reframe siap (YuNet + pengenal wajah SFace)")
    else:
        # Bukan peringatan: berkasnya diambil sendiri saat pertama dibutuhkan,
        # dan bila unduhannya gagal penomoran orang jatuh ke tempat duduk —
        # lebih buruk di bidikan dekat, tapi tetap bekerja.
        log.info("Smart reframe siap (YuNet). Pengenal wajah (37 MB) akan "
                 "diunduh sendiri saat klip pertama dianalisis.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio

    require_ffmpeg()
    run_migrations()
    auth.check_startup_policy()
    # Audio tersimpan yang videonya sudah dihapus pengguna — lihat services/suara.py.
    from .services import suara
    await asyncio.to_thread(suara.bersihkan_yatim)

    # Riwayat pekerjaan yang sudah lama selesai. Tiap barisnya membawa daftar
    # klip satu video, jadi tabel yang tidak pernah dibersihkan tumbuh terus.
    from .repos import jobs as _jobs_repo
    try:
        dibuang = await asyncio.to_thread(_jobs_repo.buang_yang_lama)
        if dibuang:
            log.info("Riwayat pekerjaan lama dibuang: %d baris", dibuang)
    except Exception as e:                           # noqa: BLE001
        log.warning("Riwayat pekerjaan lama tidak bisa dibuang: %s", str(e)[:140])

    broker.bind_loop(asyncio.get_running_loop())
    queue.register("demo", _demo_job, lane="cpu")
    queue.register("download", run_download, lane="net")
    queue.register("render", run_render, lane="cpu")
    queue.register("auto_clip", run_auto_clip, lane="klip")
    queue.register("diarize", run_diarize, lane="cpu")
    queue.register("upload", run_upload, lane="upload")
    queue.register("tts_voice", run_tts_voice, lane="net")
    queue.register("retitle", run_retitle, lane="net")
    queue.register("update", run_update, lane="net")
    # AI lokal: unduhan mesin llama.cpp dan model GGUF (gigabita), lajur net.
    from .services.ai_lokal import run_pasang as run_ai_lokal
    queue.register("ai_lokal_pasang", run_ai_lokal, lane="net")
    # Montase (JOB-4): unduhan Node/Chrome di lajur net, render di lajur cpu.
    from .montase import pekerjaan as montase_kerja
    queue.register("montase_siapkan", montase_kerja.run_siapkan, lane="net")
    queue.register("montase_uji_render", montase_kerja.run_uji_render, lane="cpu")
    from .montase import bahan as montase_bahan
    queue.register("montase_bahan", montase_bahan.run_siapkan, lane="latar")
    from .montase import ekspor as montase_ekspor
    queue.register("montase_render", montase_ekspor.run_ekspor, lane="cpu")
    from .montase import subtitle as montase_subtitle
    queue.register("montase_subtitle", montase_subtitle.run_subtitle, lane="cpu")
    from .montase import komponen as montase_komponen
    queue.register("montase_motion", montase_komponen.run_motion, lane="net")
    # Lajur cpu: Whisper (bila transkripnya belum ada) dan pendengar momen
    # lebih berat daripada menunggu AI.
    from .montase import asisten_ai as montase_asisten
    queue.register("montase_asisten", montase_asisten.run_asisten, lane="cpu")
    from .montase import affiliate as montase_affiliate
    queue.register("montase_affiliate", montase_affiliate.run_affiliate, lane="cpu")
    # Lajur jaringan: waktunya habis menunggu antrean GPU di Hugging Face.
    from .montase import video_ai as montase_video_ai
    queue.register("montase_video_ai", montase_video_ai.run_video_ai, lane="net")
    from .montase import jeda as montase_jeda
    queue.register("montase_jeda", montase_jeda.run_jeda, lane="cpu")
    from .montase import bingkai as montase_bingkai
    queue.register("montase_bingkai", montase_bingkai.run_bingkai, lane="cpu")
    # Lajur jaringan: sebagian besar waktunya menunggu model menonton klip, dan
    # di lajur cpu itu menahan render yang tidak ada hubungannya.
    from .services.sutradara_ai import run_sutradara
    queue.register("sutradara", run_sutradara, lane="net")
    # Memindahkan puluhan gigabita di lajur cpu: selama berkasnya berpindah,
    # tidak ada render atau unduhan yang menulis ke folder yang sama.
    from .services.pindah_folder import run_pindah_folder
    queue.register("pindah_folder", run_pindah_folder, lane="cpu")
    # Menghitung jejak wajah tiap klip sebelum ada yang membukanya. Prioritas
    # terendah: tidak ada yang menunggunya.
    from .services.bingkai_awal import run_bingkai_awal
    # Lajur `latar`, bukan `cpu`: tidak ada yang menunggu pemanasan bingkai,
    # jadi ia tidak boleh berdiri di antrean yang sama dengan Render.
    queue.register("bingkai_awal", run_bingkai_awal, lane="latar")
    queue.start()

    # Smart reframe bersifat opsional dan gagal dengan anggun, jadi ketiadaannya
    # tidak akan terlihat sebagai error di mana pun — hanya sebagai klip yang
    # diam-diam selalu memakai bilah kabur. Karena itu statusnya dilaporkan
    # sekali saat startup.
    _log_reframe_status()

    if _PUSTAKA_AKTIF:
        log.info("Pustaka hasil pembaruan dipakai: %s", ", ".join(_PUSTAKA_AKTIF))
    # Di latar belakang, dan hanya sekali per dua belas jam. Yang diperbarui
    # berlaku pada jalannya aplikasi BERIKUTNYA — modul yang sudah diimpor
    # tidak bisa ditukar di tengah jalan, dan berpura-pura bisa akan
    # menghasilkan kegagalan yang jauh lebih sulit dilacak.
    _pustaka.periksa_di_latar()

    # Runtime JS dan server PO Token untuk yt-dlp — diunduh sekali, lalu
    # dinyalakan tiap startup. Di latar: tanpanya yt-dlp tetap berjalan.
    from .services import alat_yt
    alat_yt.siapkan_di_latar()
    # Cookies: keadaannya DIPERIKSA, tidak diputuskan.
    #
    # Sebelum ini, pemasangan baru berjalan tanpa cookies sampai orangnya
    # menemukan sendiri setelannya di Pengaturan, dan seorang pengguna Windows
    # mengklip sebulan penuh tanpa pernah membukanya sampai YouTube menandainya
    # bot. Jawabannya bukan memilih sendiri diam-diam: membaca cookie browser
    # berarti memegang sesi Google seseorang. Jadi Beranda yang bertanya, dan
    # yang di sini cuma memanaskan pemeriksaannya. Lihat `cookies.periksa_awal`.
    from .services import cookies as _cookies
    _cookies.periksa_awal_di_latar()

    # Folder versi lama dibuang begitu versi baru terbukti berjalan.
    #
    # Sebelum ini pembuangnya cuma dipanggil saat kartu Pembaruan dibuka, jadi
    # yang tidak pernah membuka halaman itu menumpuk satu salinan 300 MB tiap
    # kali memperbarui. `bersihkan=False` penting: kabar berhasil atau gagalnya
    # DIBIARKAN supaya kartu Pembaruan masih bisa melaporkannya ke orangnya.
    def _bereskan_pembaruan():
        try:
            from .services import updater
            updater.hasil_pemasangan(bersihkan=False)
            updater.bersihkan_sisa()
        except Exception as e:                       # noqa: BLE001
            log.info("Sisa pembaruan tidak bisa dibereskan: %s", str(e)[:140])

    import threading as _th2
    _th2.Thread(target=_bereskan_pembaruan, name="sisa-pembaruan",
                daemon=True).start()

    # Sampah yang tidak mungkin berguna lagi: berkas sementara penyalinan yang
    # terputus, pecahan unduhan, sisa pemasangan. Hanya kelompok yang tidak
    # mungkin keliru; sisanya menunggu tombol di Pengaturan, karena melihat
    # dulu apa yang akan hilang adalah hak yang pantas diberikan.
    from .services import sampah as _sampah
    _sampah.bersihkan_di_latar()
    # Video mentah dan klip jadi yang lama tidak disentuh (diminta pemiliknya
    # 28 Oktober 2026). Ditunda 10 menit dan bisa dimatikan; lihat modulnya.
    from .services import bersih_otomatis as _bersih
    _bersih.jalankan_di_latar()
    # Encoder GPU diuji di latar, supaya render pertama tidak menunggunya.
    from .services import enkoder
    enkoder.siapkan_di_latar()
    # Pecahan unduhan yang terputus, di latar (folder bisa di hardisk lambat).
    import threading as _th
    from .services.ytdlp import bersihkan_sisa_unduhan
    _th.Thread(target=bersihkan_sisa_unduhan, name="sisa-unduhan", daemon=True).start()
    # Video impor dari versi lama tinggal di local_downloads; dipindah ke
    # folder impor supaya tidak muncul lagi di halaman Unduhan.
    from .services.paths import pindahkan_impor_lama
    from .services.paths import bersihkan_impor_yatim

    def _impor():
        pindahkan_impor_lama()
        bersihkan_impor_yatim()
    _th.Thread(target=_impor, name="impor-lama", daemon=True).start()

    # Penjaga memori: melepas model Whisper yang sudah lama tidak dipakai.
    #
    # `whisper.unload_if_idle` sudah ada sejak lama, dengan komentar "dipanggil
    # janitor di lifespan" — tapi janitornya tidak pernah dibuat, jadi model
    # itu menetap di RAM sampai aplikasi ditutup. Pada laptop pemiliknya
    # (RAM 7,6 GB dengan swap 2 GB yang sudah terpakai 1,8 GB) ratusan megabita
    # yang tidak dipakai adalah selisih antara mesin yang lancar dan mesin yang
    # menukar halaman memori terus-menerus, dan itulah yang terasa sebagai
    # "freeze".
    async def _penjaga_memori():
        from .services import whisper as _whisper
        while True:
            await asyncio.sleep(60)
            try:
                if await asyncio.to_thread(_whisper.unload_if_idle):
                    log.info("Model ucapan dilepas; RAM dikembalikan ke sistem.")
            except asyncio.CancelledError:
                raise
            except Exception as e:                   # noqa: BLE001
                log.info("Penjaga memori melewati satu putaran: %s", str(e)[:120])

    penjaga = asyncio.create_task(_penjaga_memori())

    log.info("OmniClip %s siap", __version__)

    try:
        yield
    finally:
        penjaga.cancel()
        queue.stop()
        alat_yt.hentikan()
        log.info("OmniClip backend berhenti")


app = FastAPI(
    title="OmniClip AI Backend Engine",
    version=__version__,
    description="Backend lokal untuk pencarian & unduhan YouTube, auto-clipping, dan render FFmpeg",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

register_exception_handlers(app)

app.include_router(aset_router.router)
app.include_router(komentar_router.router)
app.include_router(channel_router.router)
app.include_router(auth_router.router)
app.include_router(jobs_router.router)
app.include_router(judul_router.router)
app.include_router(settings_router.router)
app.include_router(videos_router.router)
app.include_router(clips_router.router)
app.include_router(media_router.router)
app.include_router(projects_router.router)
app.include_router(profil_router.router)
app.include_router(uploads_router.router)
app.include_router(update_router.router)
app.include_router(montase_router.router)


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": "OmniClip AI Engine", "versi": __version__}


# --- Gerbang -------------------------------------------------------------------

async def _terjemahkan_respons(response, kode: str):
    """JSON keluar dengan pesan-pesan server dalam bahasa `kode` (bahasa.py)."""
    import json as _json

    from . import bahasa as _bahasa
    tubuh = b"".join([b async for b in response.body_iterator])
    try:
        data = _json.loads(tubuh)
    except ValueError:
        data = None
    if data is not None:
        tubuh = _json.dumps(_bahasa.terjemahkan(data, kode), ensure_ascii=False).encode("utf-8")
    kepala = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
    return Response(content=tubuh, status_code=response.status_code, headers=kepala,
                    media_type="application/json")


@app.middleware("http")
async def gerbang(request: Request, call_next):
    """
    Satu pemeriksaan di depan seluruh API.

    Sengaja middleware, bukan `Depends` per-router: dependency yang harus
    diingat untuk dipasang di setiap router baru adalah dependency yang suatu
    hari lupa dipasang, dan router yang terlupa itu persis router yang membuka
    segalanya. Di sini bawaannya tertutup — jalur yang terbuka harus disebut
    namanya satu per satu di auth.OPEN_PATHS.

    Berkas frontend (HTML/JS/CSS) tidak ikut dijaga: isinya sama untuk semua
    orang dan tidak memuat data apa pun. Yang dijaga adalah /api, dan tanpa itu
    aplikasinya hanya menampilkan layar masuk.
    """
    path = request.url.path
    if (path.startswith("/api/")
            and path not in auth.OPEN_PATHS
            and not path.startswith(auth.OPEN_PREFIXES)
            and auth.auth_required()
            and not auth.valid_session(request.cookies.get(auth.COOKIE_NAME))):
        # Cloudflare Access sudah meminta Anda masuk dengan Google sebelum
        # permintaan sampai ke sini. Bila buktinya sah, itu diterima sebagai
        # sesi — masuk dua kali untuk membuka satu aplikasi adalah pintu kedua
        # yang cepat atau lambat dimatikan orang.
        email, _ = await cf_access.verify(request)
        if not email:
            from . import bahasa as _bahasa_auth
            kode = _bahasa_auth.dari_permintaan(request.query_params.get("lang"),
                                                request.headers.get("accept-language"))
            return JSONResponse(
                status_code=401,
                content={"code": "AUTH_REQUIRED",
                         "message": _bahasa_auth.teks("Sesi berakhir. Masuk lagi dengan kata sandi.",
                                                      kode)},
            )

    # Profil aktif untuk permintaan ini — lihat services/profil.py. Diset di
    # sini supaya setiap router dan setiap job yang dibuatnya membacanya dari
    # satu tempat, tanpa parameter tambahan di puluhan fungsi.
    from .services import profil as _profil
    token = _profil.setel(_profil.dari_header(request.headers.get(_profil.HEADER))
                          if path.startswith("/api/") else _profil.UTAMA)
    # Bahasa antarmuka permintaan ini (JOB-3 J3-11): `?lang=` untuk aliran
    # SSE yang tidak bisa membawa header, selain itu Accept-Language yang
    # dikirim frontend. Lihat bahasa.py.
    from . import bahasa as _bahasa
    kode_bahasa = _bahasa.dari_permintaan(request.query_params.get("lang"),
                                          request.headers.get("accept-language"))
    token_bahasa = _bahasa.setel(kode_bahasa)
    try:
        response = await call_next(request)
    finally:
        _profil.pulihkan(token)
        _bahasa.pulihkan(token_bahasa)
    if (kode_bahasa != _bahasa.BAWAAN and path.startswith("/api/")
            and response.headers.get("content-type", "").startswith("application/json")):
        response = await _terjemahkan_respons(response, kode_bahasa)
    # Aplikasi ini tidak pernah pantas muncul di hasil pencarian, dan begitu ia
    # punya alamat publik, tidak diindeks adalah bagian dari tidak ditemukan.
    response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# Dipasang SESUDAH gerbang dan CORSMiddleware supaya menjadi lapisan terluar:
# preflight jalur bertoken Montase harus dijawab sebelum CORSMiddleware
# menolaknya. Lihat app/montase/cors.py.
app.add_middleware(CorsBertoken)


@app.get("/robots.txt", include_in_schema=False)
async def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


# --- Frontend hasil build ------------------------------------------------------
#
# Bila `frontend/dist` ada, seluruh aplikasi hidup di satu port: satu asal, satu
# terowongan, dan CORS tidak lagi ikut bermain. Bila tidak ada, backend tetap
# berjalan seperti biasa dan UI dilayani Vite di port 5173 seperti selama ini.

if FRONTEND_DIST.is_dir():
    _INDEX = FRONTEND_DIST / "index.html"

    # Sidik jari build yang sedang disajikan.
    #
    # Ada karena satu kelas kebingungan yang terus berulang dan selalu terlihat
    # seperti "perbaikannya tidak dikerjakan": peramban memegang bundel lama,
    # aplikasi berjalan dengan kode lama, dan tidak ada apa pun di layar yang
    # memberi tahu. index.html memang disajikan `no-cache`, tapi itu hanya
    # mengatur permintaan BERIKUTNYA — halaman yang sudah terbuka sejak sebelum
    # build baru tidak pernah menanyakannya lagi.
    #
    # Yang dipakai sebagai sidik jari adalah nama berkas aset ber-hash di dalam
    # index.html: ia berubah persis ketika isinya berubah, dan tidak berubah
    # saat backend sekadar dijalankan ulang.
    @app.get("/api/build", include_in_schema=False)
    async def build_stamp():
        import re as _re

        try:
            teks = _INDEX.read_text(encoding="utf-8")
        except OSError:
            return {"build": ""}
        cocok = _re.search(r'assets/([^"\']+\.js)', teks)
        return {"build": cocok.group(1) if cocok else "", "versi": __version__}

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith("api/"):
            raise NotFound("Endpoint tidak dikenali.")
        if full_path:
            candidate = (FRONTEND_DIST / full_path).resolve()
            # Tanpa pemeriksaan ini, "../../backend/.env" adalah jalur yang sah
            # menuju API key.
            if (candidate.is_file()
                    and candidate.is_relative_to(FRONTEND_DIST.resolve())):
                cache = ("public, max-age=31536000, immutable"
                         if full_path.startswith("assets/") else "no-cache")
                kepala = {"Cache-Control": cache}
                # Iframe kotak pasir pratinjau Montase beralamat `null`, dan
                # skrip modulnya dimuat dengan CORS. Isi assets/ sama untuk
                # semua orang dan tidak memuat data apa pun, jadi izin `*` di
                # sini tidak membuka apa-apa (JOB-4.md bagian 20).
                if full_path.startswith("assets/"):
                    kepala["Access-Control-Allow-Origin"] = "*"
                return FileResponse(candidate, headers=kepala)
        # Rute React (/studio/xxx, /watch/xxx) bukan berkas: kembalikan shell-nya
        # dan biarkan router di peramban yang memutuskan.
        return FileResponse(_INDEX, headers={"Cache-Control": "no-cache"})

    log.info("Frontend hasil build disajikan dari %s", FRONTEND_DIST)
else:
    log.info("frontend/dist belum ada: UI dilayani Vite (npm run dev). "
             "Untuk akses jarak jauh, jalankan `npm run build` lebih dulu.")

if HOST not in ("127.0.0.1", "::1", "localhost"):
    log.warning("Backend mendengar di %s, bukan hanya komputer ini. "
                "Pastikan kata sandi sudah dipasang.", HOST)
