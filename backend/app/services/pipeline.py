"""Handler job yang menyusun pekerjaan panjang jadi langkah-langkah terpantau."""

import logging
import json
import os
import re
from pathlib import Path
from typing import Optional

from ..errors import AppError, JobCancelled, RenderError
from ..repos import media as media_repo
from .jobs import JobContext
from .paths import find_local_video, url_sumber
from .ytdlp import YtdlpError, download_youtube_media, get_video_info

log = logging.getLogger("omniclip.pipeline")


def _singkirkan_audio_lain(video_id: str, audio_lang: Optional[str]):
    """
    Bila berkas lokal video ini memuat audio berbahasa LAIN dari yang diminta,
    berkas itu disingkirkan (diberi akhiran .lama) supaya unduhan baru tidak
    dilewati yt-dlp sebagai "sudah ada". Mengembalikan (lama, asli) untuk
    dipulihkan bila unduhannya gagal, atau None.
    """
    from .ytdlp import audio_cocok, bahasa_audio
    if not audio_lang:
        return None
    src = find_local_video(video_id)
    if src is None or audio_cocok(bahasa_audio(src), audio_lang):
        return None
    lama = src.with_name(src.name + ".lama")
    try:
        os.replace(src, lama)
    except OSError:
        return None
    log.info("Audio %s diminta; berkas lama (%s) disingkirkan", audio_lang, bahasa_audio(lama))
    return lama, src


def _selesaikan_singkiran(singkiran, berhasil: bool) -> None:
    if not singkiran:
        return
    lama, asli = singkiran
    try:
        if berhasil:
            lama.unlink(missing_ok=True)
        elif not asli.exists():
            os.replace(lama, asli)
    except OSError:
        pass


def run_download(ctx: JobContext) -> dict:
    """
    payload: {video_id: str, resolution: str}

    Menggantikan endpoint /api/download yang dulu memblokir request selama
    berapa pun lamanya unduhan, tanpa progress dan tanpa cara membatalkan.
    """
    video_id = ctx.payload["video_id"]
    # Sama seperti auto-clip: yang terbaik, kecuali pemintanya menyebut lain.
    from .ytdlp import RESOLUSI_BAWAAN
    resolution = ctx.payload.get("resolution") or RESOLUSI_BAWAAN
    # Jalur audio pilihan; kosong = suara asli video.
    audio_lang = ctx.payload.get("audio_lang") or None

    ctx.progress(0.02, stage="metadata", message="Mengambil informasi video…")
    try:
        info = get_video_info(video_id)
    except YtdlpError as e:
        raise AppError(e.message, code=e.code, status=502, detail=e.original) from e

    media_repo.upsert_video(info)
    title = info.get("title") or video_id
    ctx.check_cancelled()

    def on_progress(frac: float, message: str) -> None:
        # Dipanggil dari dalam yt-dlp; ini juga titik di mana pembatalan
        # menghentikan unduhan yang sedang berjalan.
        ctx.check_cancelled()
        ctx.progress(0.05 + 0.90 * frac, stage="download", message=message,
                     paksa=not message.startswith("Mengunduh"))

    ctx.progress(0.05, stage="download", message=f"Mengunduh «{title[:48]}»…")
    singkiran = _singkirkan_audio_lain(video_id, audio_lang)
    with ctx.giliran_unduh(lambda: ctx.progress(
            0.05, stage="download",
            message="Menunggu giliran mengunduh, unduhan lain sedang berjalan…",
            paksa=True)):
        try:
            result = download_youtube_media(video_id, resolution, on_progress=on_progress,
                                            audio_lang=audio_lang)
        except BaseException:
            _selesaikan_singkiran(singkiran, False)
            raise
    _selesaikan_singkiran(singkiran, bool(result.get("success")))

    if not result.get("success"):
        raise AppError(result.get("error", "Pengunduhan gagal."),
                       code=result.get("code", "DOWNLOAD_FAILED"), status=502)

    ctx.progress(0.97, stage="persist", message="Menyimpan catatan unduhan…")
    download_id = media_repo.record_download(video_id, result)

    actual = result.get("resolution")
    requested = result.get("requested_resolution")
    note = None
    if actual and requested and actual != requested and requested.lower() != "terbaik":
        # Jujur: YouTube tidak selalu punya resolusi yang diminta. "Terbaik"
        # bukan resolusi — 1080p untuknya adalah jawaban, bukan kekurangan.
        note = f"Resolusi {requested} tidak tersedia; yang diunduh {actual}."

    ctx.progress(1.0, stage="done", message=note or f"Selesai ({actual}).")
    return {
        "download_id": download_id,
        "video_id": video_id,
        "file_name": result["file_name"],
        "resolution": actual,
        "requested_resolution": requested,
        "width": result.get("width"),
        "height": result.get("height"),
        "duration": result.get("duration"),
        "file_size": result.get("file_size"),
        "note": note,
        "web_url": f"/api/media/local_downloads/{result['file_name']}",
    }


def _sane_font_size(value, default: int = 96) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return n if n >= 40 else default


def _merek_akun() -> dict:
    """Setelan identitas kanal akun yang sedang merender (JOB-2 F2-5)."""
    from . import merek, profil
    return merek.setelan(profil.kini())


def run_render(ctx: JobContext) -> dict:
    """
    payload: {video_id, segments:[{start,end}], subtitles, aspect_ratio,
              hook_text, watermark, video_filter, caption_style, frame_mode}

    Render dipisah jadi job sendiri supaya pengguna bisa meninjau klip pertama
    sementara klip berikutnya masih di-encode.
    """
    from .clipmodel import rebuild_subtitles_for_segments
    from .render import render_clip
    from .subtitles import FONT_FAMILIES, CaptionStyle, warna_penutur_aktif

    video_id = ctx.payload["video_id"]
    source = find_local_video(video_id)
    if source is None:
        raise AppError(
            "Video sumber belum diunduh. Unduh videonya dulu, lalu render klip.",
            code="SOURCE_NOT_DOWNLOADED", status=409,
        )

    segments = ctx.payload.get("segments") or []
    if not segments:
        segments = [{"start": ctx.payload.get("start_seconds", 0),
                     "end": ctx.payload.get("end_seconds", 0)}]

    subtitles = ctx.payload.get("subtitles") or []

    style_in = ctx.payload.get("caption_style") or {}
    # Gaya dibangun dari SELURUH bidang yang dikenal CaptionStyle, bukan dari
    # daftar tangan.
    #
    # Daftar tangan sebelumnya meneruskan dua puluh bidang dan diam-diam
    # membuang empat belas, termasuk `sorot`, `kotak_warna`, `kotak_teks`,
    # `bg`, dan `aktif`. Akibatnya: setiap tema berkotak, berpendar, atau
    # bergaris bawah yang dipilih di Studio DIRENDER sebagai sorotan biasa,
    # dan pratinjau berbohong tentang hasilnya. Terlapor 25 September 2026
    # sesudah sebuah klip terunggah: kotak kuning di belakang kata ada di
    # pratinjau dan tidak ada di videonya.
    #
    # Bidang baru sekarang ikut sendiri. Yang punya syarat, batas, atau
    # sakelar induk ditimpa di bawah, dan hanya itu yang perlu dibaca.
    from dataclasses import fields as _bidang

    dikenal = {f.name for f in _bidang(CaptionStyle)}
    nilai = {k: v for k, v in style_in.items() if k in dikenal and v is not None}
    nilai.update(
        # font_size lama berasal dari era SRT force_style (nilai khas 24) dan
        # terlalu kecil untuk kanvas 1080x1920. Nilai di bawah 40 diabaikan.
        size=int(style_in.get("size") or _sane_font_size(ctx.payload.get("font_size"))),
        position=style_in.get("position", ctx.payload.get("position", "bottom")),
        # Hanya font yang benar-benar ikut dibundel yang diteruskan. Nama lain
        # akan membuat libass jatuh diam-diam ke DejaVu Sans, dan hasilnya
        # terlihat seperti berkas subtitle, bukan seperti klip.
        font=(style_in.get("font") if style_in.get("font") in FONT_FAMILIES
              else "Montserrat"),
        margin_v=max(24, min(1400, int(style_in.get("margin_v") or 300))),
        outline_px=max(0, min(16, int(style_in.get("outline_px") or 7))),
        pos_x=max(0.0, min(100.0, float(style_in.get("pos_x", 50.0)))),
        box_w=max(20.0, min(100.0, float(style_in.get("box_w", 84.0)))),
        speaker_colors=tuple(style_in.get("speaker_colors")
                             or ("#FFFFFF", "#7CFFB2", "#FFB3C7", "#B39DFF")),
        # Sakelar induk di Pengaturan menang atas gaya klip. Tanpa itu, gaya
        # lama yang tersimpan di peramban (warna per penutur menyala) akan
        # menghidupkan kembali pewarnaan yang sudah diputuskan mati, dan
        # pengguna melihat warna yang tidak ia minta pada klip yang dirender
        # berbulan-bulan sesudahnya.
        per_speaker_colors=(bool(style_in.get("per_speaker_colors", False))
                            and warna_penutur_aktif()),
        # Tidak disetel = pakai bawaan. Dijepit ke batasnya di `jarak_kata()`,
        # jadi angka apa pun dari klien tidak bisa memecah barisnya.
        jarak_kata=(float(style_in["jarak_kata"])
                    if isinstance(style_in.get("jarak_kata"), (int, float)) else None),
        # Tanda air. Font kosong berarti ikut font subtitle — itu yang
        # diharapkan saat pengguna belum menyentuh setelan ini sama sekali.
        wm_font=(style_in.get("wm_font") if style_in.get("wm_font") in FONT_FAMILIES
                 else ""),
        wm_size=max(8, min(400, int(style_in.get("wm_size") or 34))),
        wm_color=style_in.get("wm_color") or "#FFFFFF",
        wm_opacity=max(0.0, min(1.0, float(style_in.get("wm_opacity", 0.62)))),
        wm_x=max(0.0, min(100.0, float(style_in.get("wm_x", 92.0)))),
        wm_y=max(0.0, min(100.0, float(style_in.get("wm_y", 95.0)))),
        wm_outline=max(0, min(16, int(style_in.get("wm_outline", 2)))),
    )
    style = CaptionStyle(**nilai)

    total = sum(float(s["end"]) - float(s["start"]) for s in segments)
    label = "Merender klip" if len(segments) == 1 else f"Merender {len(segments)} potongan gabungan"
    frame_mode = ctx.payload.get("frame_mode") or "smart"
    if frame_mode == "otomatis":
        # Klip yang dirender tanpa pernah dibuka di Studio: bingkainya
        # dipilih dari isinya, sama seperti saat klip itu dibuka.
        from .sutradara_ai import jenis_klip_tersimpan
        ctx.progress(0.01, stage="prepare", message="Membaca isi klip (game, wajah, atau tanpa wajah)…")
        try:
            frame_mode = jenis_klip_tersimpan(video_id, source, segments)["mode"]
        except Exception as e:
            log.warning("Jenis klip gagal dibaca, pakai ikut wajah: %s", e)
            frame_mode = "smart"

    # Pelacakan wajah berjalan sebelum encode dan memakan beberapa detik. Tanpa
    # pesan sendiri, pengguna melihat bar diam di 2% tanpa tahu sebabnya.
    if frame_mode == "smart":
        ctx.progress(0.02, stage="reframe", message="Melacak wajah pembicara…")
    elif frame_mode == "gaming":
        ctx.progress(0.02, stage="reframe", message="Mencari kamera wajah pemain…")
    elif frame_mode == "layout":
        frames = (ctx.payload.get("frame_layout") or {}).get("frames") or []
        ctx.progress(0.02, stage="prepare",
                     message=f"Menyusun {len(frames)} bingkai…")
    else:
        ctx.progress(0.02, stage="prepare", message=f"{label}…")

    def on_progress(frac: float) -> None:
        ctx.progress(0.08 + 0.90 * frac, stage="encode",
                     message=f"{label}… {int(frac * 100)}%")

    # Judul dipakai untuk menamai berkas hasilnya. Diambil dari basis data, bukan
    # dari klien: nama berkas ikut terbaca orang saat klipnya diunggah.
    video_row = media_repo.get_video(video_id) or {}

    result = render_clip(
        source_video_path=str(source),
        title=ctx.payload.get("title") or video_row.get("title") or video_id,
        hashtags=ctx.payload.get("hashtags") or [],
        clip_index=ctx.payload.get("clip_index"),
        segments=segments,
        subtitles=subtitles,
        aspect_ratio=ctx.payload.get("aspect_ratio", "9:16"),
        hook_text=ctx.payload.get("hook_text", ""),
        judul_video=ctx.payload.get("judul_video"),
        watermark=ctx.payload.get("watermark", ""),
        video_filter=ctx.payload.get("video_filter", "normal"),
        caption_style=style,
        frame_mode=frame_mode,
        # Dijepit di sini juga, bukan hanya di model permintaan: muatan job
        # bisa datang dari klip tersimpan, bukan cuma dari permintaan yang baru
        # divalidasi.
        frame_zoom=max(1.0, min(2.0, float(ctx.payload.get("frame_zoom") or 1.0))),
        frame_geser_y=max(-100.0, min(100.0, float(ctx.payload.get("frame_geser_y") or 0.0))),
        frame_layout=ctx.payload.get("frame_layout"),
        frame_keys=ctx.payload.get("frame_keys"),
        media_layers=ctx.payload.get("media_layers"),
        subtitle_kedua=ctx.payload.get("subtitle_kedua"),
        komentar=ctx.payload.get("komentar"),
        transisi=str(ctx.payload.get("transisi") or "potong"),
        punch_in=ctx.payload.get("punch_in"),
        bilah_progres=ctx.payload.get("bilah_progres"),
        # Intro/outro kanal milik akun ini, kecuali Studio mematikannya untuk
        # klip ini (JOB-2 F2-5).
        merek=(_merek_akun() if ctx.payload.get("pakai_merek", True) else None),
        lock_person=ctx.payload.get("lock_person"),
        person_keys=ctx.payload.get("person_keys"),
        title_card=ctx.payload.get("title_card"),
        video_id=video_id,
        on_progress=on_progress,
        should_cancel=lambda: ctx.cancelled,
    )

    ctx.check_cancelled()
    if not result.get("success"):
        raise RenderError(detail=str(result.get("error", ""))[:2000])

    # Unggah otomatis sesuai setelan profil (atau pilihan Studio untuk render
    # ini). Dijalankan di sini, bukan di browser: pemiliknya boleh sudah
    # menutup halaman saat render selesai.
    unggahan = []
    try:
        from .unggah import setelah_render
        unggahan = setelah_render(
            clip_name=result["clip_name"],
            judul=(ctx.payload.get("title") or "").strip() or result["clip_name"].rsplit(".", 1)[0],
            hashtag=ctx.payload.get("hashtags") or [],
            minta=ctx.payload.get("unggah"))
    except Exception as e:
        log.warning("Unggah otomatis tidak bisa diantrekan: %s", e)
        unggahan = [{"target": "-", "galat": str(e)[:200]}]

    pesan = "Klip selesai dirender."
    antre = [u["target"] for u in unggahan if u.get("job_id")]
    if antre:
        pesan += " Diantrekan untuk diunggah ke " + " dan ".join(
            "YouTube" if t == "youtube" else "Google Drive" for t in antre) + "."
    # Gerbang tinjau menurunkannya ke private (JOB-2 F0-4): dikatakan di sini
    # juga, bukan hanya di log, supaya orangnya tahu klip itu belum publik.
    turun = [u for u in unggahan if u.get("gerbang")]
    if turun:
        pesan += (" Diunggah sebagai PRIVATE, belum lolos tinjau: "
                  + " ".join(turun[0]["gerbang"]))
    ctx.progress(1.0, stage="done", message=pesan)
    return {
        "unggahan": unggahan,
        "video_id": video_id,
        "clip_name": result["clip_name"],
        "duration": result["duration"],
        "file_size": result.get("file_size"),
        "segments": segments,
        "frame_mode": result.get("frame_mode"),
        "face_coverage": result.get("face_coverage"),
        "web_url": f"/api/media/{result.get('kategori') or 'edited_clips'}/{result['clip_name']}",
    }


# --- Pipeline auto-clip -------------------------------------------------------
# Bobot tiap tahap terhadap progres keseluruhan. Angkanya tetap, tetapi tahap
# transcribe melaporkan kemajuan aslinya, jadi ETA-nya nyata. Ketika video sudah
# punya caption, tahap whisper dilewati dan bar melompat dari 0.55 ke 0.80 —
# itu jujur, dan sekaligus memberi tahu pengguna video mana yang cepat.
STAGES = {
    "resolve":    (0.00, 0.05),
    "download":   (0.05, 0.45),
    "captions":   (0.45, 0.55),
    "transcribe": (0.55, 0.80),
    "analyze":    (0.80, 0.92),
    "gemini":     (0.92, 0.98),
    "persist":    (0.98, 1.00),
}


def _stage_progress(ctx: JobContext, stage: str, frac: float, message: str,
                    paksa: bool = False) -> None:
    lo, hi = STAGES[stage]
    nilai = lo + (hi - lo) * max(0.0, min(1.0, frac))
    # Bar kemajuan tidak pernah mundur. Langkah bantu yang dipakai lebih dari
    # satu tahap — menyiapkan audio dipakai transkripsi DAN perkiraan
    # narasumber — pernah melaporkan dirinya sebagai tahap yang sudah lewat,
    # dan bar melompat dari 82% ke 56%. Bagi yang menunggu, itu terbaca
    # sebagai "prosesnya mengulang dari awal".
    nilai = max(nilai, getattr(ctx, "_puncak", 0.0))
    ctx._puncak = nilai
    ctx.progress(nilai, stage=stage, message=message, paksa=paksa)


# Berapa klip pertama yang bingkainya disusun AI secara otomatis. Bukan semua:
# tiap klip berarti satu panggilan model, dan kuota harian yang sama dipakai
# untuk MEMILIH klip video berikutnya — pekerjaan yang lebih penting daripada
# bingkai klip yang mungkin tidak jadi dirender.
MAKS_BINGKAI_OTOMATIS = 6
NAMA_BINGKAI_OTOMATIS = "ai.bingkai_otomatis"


def bingkai_otomatis() -> bool:
    """Apakah bingkai disusun AI sendiri sesudah auto-klip. Bawaannya mati."""
    from ..repos import settings as settings_repo
    try:
        return (settings_repo.get(NAMA_BINGKAI_OTOMATIS) or "").strip() == "1"
    except Exception:
        return False


def _jadwalkan_bingkai(video_id: str, clips: list[dict], aspect_ratio: str | None) -> int:
    """
    Mengantrekan sutradara bingkai untuk klip yang baru jadi.

    Prioritasnya sengaja paling rendah: pemilik yang menekan "Clip" pada video
    berikutnya harus didahulukan, karena ia sedang menunggu di depan layar
    sementara pekerjaan ini tidak ditunggu siapa pun. Hasilnya dituliskan
    langsung ke klipnya (`terapkan`), jadi saat Studio dibuka bingkainya sudah
    ada — bukan menunggu tombol ditekan satu per satu.
    """
    if not clips or not bingkai_otomatis():
        return 0
    from .jobs import queue

    n = 0
    for c in clips[:MAKS_BINGKAI_OTOMATIS]:
        segmen = [{"start": round(float(s["start"]), 3), "end": round(float(s["end"]), 3)}
                  for s in (c.get("segments") or []) if float(s["end"]) - float(s["start"]) > 0.2]
        if not segmen or not c.get("clip_id"):
            continue
        try:
            queue.enqueue(
                "sutradara",
                {"video_id": video_id, "segments": segmen,
                 "subtitles": c.get("subtitles") or [],
                 "aspect_ratio": aspect_ratio or "9:16", "mesin": "ai",
                 "clip_id": c["clip_id"], "terapkan": True},
                video_id=video_id, priority=900,
                dedupe_key=f"sutradara-oto:{video_id}:{c['clip_id']}")
            n += 1
        except Exception as e:      # satu klip gagal diantre bukan alasan berhenti
            log.warning("Bingkai otomatis tidak bisa diantrekan: %s", str(e)[:200])
    if n:
        log.info("Bingkai AI diantrekan untuk %d klip video %s", n, video_id)
    return n


NAMA_PEMANASAN_BINGKAI = "bingkai.pemanasan"


def pemanasan_bingkai() -> bool:
    """
    Apakah bingkai semua klip dihitung lebih dulu sesudah auto-klip.

    Bawaannya MATI sejak 27 September 2026, atas permintaan pemiliknya sesudah
    memakainya di laptopnya sendiri: "sistem saat ini sangat sangat berat bahkan
    bisa membuat laptop saya freeze... saya rasa tidak harus semua klip kita
    lihat yang hanya kita lihat skor yang tertinggi".

    Dulu menyala, dan alasannya juga datang dari pemiliknya: "karena malas
    menunggu untuk tiap klip, saya ingin tiap klip yang sudah direkomendasikan
    sudah tersusun bingkainya". Keduanya benar, dan yang berubah adalah
    harganya: menghitung bingkai SEMUA klip berarti mendekode hampir seluruh
    video, dan pada laptop 4 inti hemat daya dengan RAM 8 GB itu memakai mesin
    sampai habis untuk klip yang sebagian besar tidak pernah dibuka.

    Yang menyalakannya tetap mendapat perilaku lama, dan klip yang dibuka satu
    per satu tetap menghitung bingkainya sendiri saat itu juga, lalu
    menyimpannya. Jadi yang hilang saat mati bukan kemampuannya, hanya
    pengerjaannya di muka.
    """
    from ..repos import settings as settings_repo
    try:
        nilai = (settings_repo.get(NAMA_PEMANASAN_BINGKAI) or "").strip()
        return nilai == "1"
    except Exception:                               # noqa: BLE001
        return False


def setel_pemanasan_bingkai(aktif: bool) -> None:
    from ..repos import settings as settings_repo
    settings_repo.set_value(NAMA_PEMANASAN_BINGKAI, "1" if aktif else "0")


def _jadwalkan_jejak(video_id: str, clips: list[dict], aspect_ratio: str | None) -> None:
    """
    Mengantrekan perhitungan jejak wajah untuk semua klip yang baru jadi.

    Berbeda dari `_jadwalkan_bingkai` di atas, ini TIDAK memakai AI: ia cuma
    memindahkan pekerjaan yang pasti terjadi ke waktu yang tidak ditunggu siapa
    pun. Tanpa ini, klip pertama terasa langsung jadi dan klip keenam membuat
    orang menunggu di depan layar, padahal dari luar keduanya terlihat
    sama-sama "sudah selesai".

    Bisa dimatikan sejak 25 September 2026, lewat sakelar di panel Bingkai.
    Alasannya sah: pemanasan ini memakai CPU di latar, dan pada mesin yang
    pas-pasan itu terasa saat pemiliknya sedang mengerjakan hal lain. Yang
    mematikannya membayar dengan menunggu beberapa detik tiap kali membuka
    klip baru, dan itu pertukaran yang boleh ia ambil sendiri.
    """
    if not clips or not pemanasan_bingkai():
        return
    _jadwalkan_jejak_sekarang(video_id, clips, aspect_ratio)


def _sidik_klip(ringkas: list[dict]) -> str:
    """
    Sidik jari daftar klip: potongan waktunya plus giliran penuturnya.

    Keduanya yang menentukan hasil pemanasan. Judul dan jenis klip boleh
    berubah tanpa membuat bingkai yang sudah dihitung jadi salah, jadi keduanya
    tidak ikut — kalau ikut, mengganti judul satu klip akan memanaskan ulang
    seluruh video.
    """
    import hashlib
    bagian = []
    for c in ringkas:
        seg = ";".join(f"{float(x['start']):.3f}-{float(x['end']):.3f}"
                       for x in (c.get("segments") or []))
        pen = ";".join(f"{float(l['start']):.3f}-{float(l['end']):.3f}-{l['speaker']}"
                       for l in (c.get("subtitles") or [])
                       if l.get("speaker") is not None and l.get("end") is not None)
        bagian.append(seg + "|" + pen)
    return hashlib.sha1("\n".join(bagian).encode()).hexdigest()[:24]


def _sudah_dipanaskan(video_id: str, ringkas: list[dict]) -> bool:
    """
    Apakah pemanasan daftar klip ini sudah selesai DAN hasilnya masih ada.

    Riwayat pekerjaan saja tidak cukup. Simpanan rencana bingkai bisa hilang
    sesudah pekerjaannya selesai — dibersihkan, dipindahkan, atau dihapus —
    dan bila yang diperiksa hanya riwayatnya, pemanasan tidak pernah berjalan
    lagi untuk video yang hasilnya sudah tidak ada. Terjadi sungguhan pada
    26 September 2026: dua video punya pekerjaan "selesai" sementara seluruh
    basis data hanya menyisakan 13 rencana bingkai, dan membuka proyeknya tidak
    memicu apa pun. Terlapor pemiliknya: "satu video bingkainya tidak tersusun
    semua tapi saat membuka video tersebut auto bingkai tidak diproses".

    Karena itu hasilnya ikut diperiksa. Tiga klip yang diambil merata sudah
    cukup: pemanasan mengerjakan seluruh daftar dalam satu pekerjaan, jadi
    hilangnya sebagian hampir selalu berarti hilangnya semua.
    """
    try:
        from ..repos import jobs as jobs_repo
        sidik = _sidik_klip(ringkas)
        selesai = any(
            j.get("type") == "bingkai_awal" and j.get("video_id") == video_id
            and j.get("status") == "done"
            and (j.get("result") or {}).get("sidik") == sidik
            for j in jobs_repo.recent(60))
        if not selesai:
            return False
        return _hasilnya_masih_ada(video_id, ringkas)
    except Exception as e:                           # noqa: BLE001
        log.info("Riwayat pemanasan tidak terbaca: %s", str(e)[:140])
    return False


def _hasilnya_masih_ada(video_id: str, ringkas: list[dict]) -> bool:
    """Contoh tiga klip: rencana bingkainya masih tersimpan atau tidak."""
    from ..routers.clips import rencana_tersimpan

    dapat = [c for c in ringkas if c.get("segments")]
    if not dapat:
        return True
    contoh = [dapat[0], dapat[len(dapat) // 2], dapat[-1]]
    for c in contoh:
        segmen = [{"start": round(float(s["start"]), 3),
                   "end": round(float(s["end"]), 3)} for s in c["segments"]]
        # Giliran yang sama dengan yang dipakai pemanasan, bukan dihitung ulang
        # dengan cara lain. Kunci yang sedikit berbeda menjawab "tidak ada"
        # untuk rencana yang sebenarnya ada, dan penjadwalnya lalu mengantre
        # pekerjaan yang sama berulang-ulang.
        turns = tuple(tuple(t) for t in (c.get("turns") or []))
        # Salah satu dari ketiga jejak yang mungkin diminta klip ini cukup:
        # klip gameplay tidak punya rencana bingkai sama sekali, dan itu bukan
        # tanda hasilnya hilang.
        if not any(rencana_tersimpan(video_id=video_id, segments=segmen,
                                     turns=turns, subjek=sj)
                   for sj in ("wajah", "gerak")):
            from ..routers.clips import _facecam_tersimpan
            simpanan = _facecam_tersimpan(video_id, segmen)
            if simpanan is None or "posisi" not in simpanan:
                log.info("Pemanasan %s dijalankan lagi: hasilnya sudah tidak ada",
                         video_id)
                return False
    return True


def _jadwalkan_jejak_sekarang(video_id: str, clips: list[dict],
                              aspect_ratio: str | None, *, paksa: bool = False) -> str:
    """
    Isi `_jadwalkan_jejak`, tanpa memeriksa sakelarnya.

    Dipisah supaya tombol "Siapkan bingkai sekarang" bisa memakainya: yang
    menekan tombol sudah menyatakan maunya, dan sakelar yang mematikan
    pemanasan otomatis tidak boleh ikut mematikan permintaan langsung.

    Mengembalikan id pekerjaannya, atau teks kosong bila tidak jadi diantrekan.
    """
    if not clips:
        return ""
    from .jobs import queue

    # Giliran bicara dihitung DI SINI, lalu dibawa apa adanya.
    #
    # Ini koreksi 9 Oktober 2026, dan kesalahannya milik saya. Muatan pekerjaan
    # hanya membawa start/end/speaker tiap baris, tanpa teks, karena teks itu
    # yang membuat muatannya membengkak sampai ratusan kilobita. Tapi
    # `baris_siap_pakai` MEMBUANG baris yang tidak punya teks, jadi pemanasan
    # menghitung NOL giliran untuk setiap klip sementara Studio mengirim 23, 18,
    # dan 11. Terukur pada video 20 klip pemiliknya: 20 dari 20 klip memakai
    # kunci simpanan yang berbeda, jadi seluruh pemanasannya terbuang dan
    # penjadwalnya mengantre lagi tiap kali proyeknya dibuka. Yang dilihat
    # orangnya: "mengapa harus muncul lagi loading bar itu jika sudah beres".
    #
    # Dihitung di sini karena di sinilah klip LENGKAP masih ada. Yang dibawa
    # hasilnya, tiga angka per baris, bukan teksnya.
    from ..repos import transcripts as _tx_repo
    from .clipmodel import baris_siap_pakai, giliran_bicara
    try:
        _tx = _tx_repo.get_best(video_id)
        _kata = _tx["words"] if _tx else []
    except Exception:                                # noqa: BLE001
        _kata = []

    def _giliran(c):
        try:
            return [[float(a), float(b), int(sp)]
                    for a, b, sp in giliran_bicara(baris_siap_pakai(c, _kata))]
        except Exception:                            # noqa: BLE001
            return []

    ringkas = [{"segments": [{"start": s["start"], "end": s["end"]}
                             for s in (c.get("segments") or [])],
                # Ikut supaya pemanasan bisa MENULISKAN bingkainya ke klip,
                # bukan cuma menghangatkan simpanan. Tidak masuk `_sidik_klip`,
                # jadi video yang sudah pernah dipanaskan tidak ikut terulang.
                "clip_id": c.get("clip_id"),
                "title": c.get("title") or c.get("hook_text") or "",
                "jenis": c.get("jenis") or "",
                "duration": sum(max(0.0, float(s["end"]) - float(s["start"]))
                                for s in (c.get("segments") or [])),
                # Hanya tiga medan, dan TANPA batas jumlah baris.
                #
                # `text` dibuang karena pemanasan tidak membacanya sama sekali;
                # ia yang membuat muatan pekerjaan membengkak sampai ratusan
                # kilobita. Batas 80 baris dibuang karena giliran penutur ikut
                # masuk KUNCI SIMPANAN rencana bingkai: klip berisi 91 baris
                # dipanaskan dengan 80 giliran, lalu Studio memintanya dengan 91
                # dan menghitungnya lagi dari nol. Dua klip podcast pemiliknya
                # persis melewati batas itu.
                "subtitles": [{"start": l.get("start"), "end": l.get("end"),
                               "speaker": l.get("speaker")}
                              for l in (c.get("subtitles") or [])],
                # Hasil jadinya, bukan bahannya. Lihat catatan di atas.
                "turns": _giliran(c)}
               for c in clips if c.get("segments")]
    if not ringkas:
        return ""

    # Sudah pernah SELESAI untuk daftar klip yang sama? Jangan diulang.
    #
    # `dedupe_key` hanya menahan pekerjaan yang masih antre atau berjalan, jadi
    # begitu satu selesai, membuka proyeknya lagi — atau berganti akun, atau
    # menyalakan ulang aplikasi — mengantrekan pekerjaan yang sama dari awal.
    # Terlihat di aplikasi live pemiliknya: satu video punya LIMA pekerjaan
    # "selesai" berisi hal yang sama persis, dan satu lagi antre di belakangnya.
    # Yang dilihat orangnya: "Menunggu giliran" selama 15 menit untuk bingkai
    # yang sebenarnya sudah jadi sejak setengah jam lalu.
    #
    # `paksa` MELEWATI penjaga ini. Yang menekan tombol "Hitung ulang dari nol"
    # tahu persis bahwa daftar klipnya sama — itu justru maksudnya: aturan
    # pembingkaiannya yang berubah, bukan klipnya. Tanpa pengecualian ini
    # tombolnya menjawab "Pemanasan bingkai sedang berjalan" dan tidak
    # mengerjakan apa pun. Dilaporkan pemiliknya 1 Oktober 2026.
    if not paksa and _sudah_dipanaskan(video_id, ringkas):
        log.info("Bingkai awal %s dilewati: daftar klip yang sama sudah pernah selesai",
                 video_id)
        return ""

    try:
        # `enqueue` mengembalikan (id, baru). `baru` False berarti sudah ada
        # pekerjaan yang sama sedang antre atau berjalan, dan id yang diberikan
        # adalah miliknya; pemanggil tetap dapat sesuatu untuk dipantau.
        job_id, _baru = queue.enqueue(
            "bingkai_awal",
            {"video_id": video_id, "klip": ringkas, "sidik": _sidik_klip(ringkas),
             "aspect_ratio": aspect_ratio or "9:16", "paksa": paksa},
            video_id=video_id, priority=950,
            dedupe_key=f"bingkai-awal:{video_id}")
        return job_id
    except Exception as e:      # pemanasan yang gagal diantre bukan kegagalan
        log.warning("Bingkai awal tidak bisa diantrekan: %s", str(e)[:200])
        return ""


# Berapa kali OmniClip mencoba sendiri sesudah Gemini menjawab "sedang sibuk",
# dan berapa lama jedanya. Dibatasi dengan sengaja: percobaan yang tidak
# berujung akan terus menjalankan analisis di latar belakang berhari-hari tanpa
# ada yang memintanya.
ULANG_MAKS = 2
ULANG_JEDA = (25 * 60, 90 * 60)


def _pilih_gemini(ctx, kunci: str, sentences, candidates, title: str, max_clips: int,
                  duration: float, video_id: str):
    """Pemilihan klip dengan SATU kunci Gemini, lalu pemeriksaan batas."""
    from ..config import MAX_TRANSCRIPT_CHARS, get_model_override
    from .gemini import rapikan_batas, refine_candidates
    from .heuristics import DURASI_MAKS
    from .peringkat_model import rantai
    # Tanpa pilihan pengguna, yang dicoba pertama adalah model TERKUAT yang
    # benar-benar bisa dipakai kunci ini.
    urutan_model = rantai(kunci, ctx.payload.get("gemini_model") or get_model_override() or None)
    hasil, model_used = refine_candidates(
        sentences=sentences, candidates=candidates, video_title=title,
        api_key=kunci, models=urutan_model, max_clips=max_clips,
        max_chars=MAX_TRANSCRIPT_CHARS, max_seconds=DURASI_MAKS,
        kabar=lambda pesan: _stage_progress(ctx, "gemini", 0.3, pesan),
        batal=ctx.check_cancelled)
    # Pemeriksaan kedua, khusus batas. Gagal di sini tidak membatalkan apa pun.
    try:
        _stage_progress(ctx, "gemini", 0.75, "Memeriksa awal dan akhir tiap klip…")
        diubah = rapikan_batas(
            sentences=sentences, candidates=hasil, api_key=kunci,
            models=[model_used] + [m for m in urutan_model if m != model_used],
            max_seconds=DURASI_MAKS,
            kabar=lambda pesan: _stage_progress(ctx, "gemini", 0.75, pesan),
            batal=ctx.check_cancelled)
        log.info("Pemeriksaan batas: %d dari %d klip dirapikan", diubah, len(hasil))
    except JobCancelled:
        raise
    except Exception as e:
        log.warning("Pemeriksaan batas dilewati: %s", str(e)[:200])
    return hasil, model_used


def alasan_ai(galat_gemini: list[str], galat_lain: list[str]) -> str:
    """Alasan semua koneksi AI gagal, yang paling berguna lebih dulu."""
    for g in galat_lain:
        if "RAM bebas" in g:
            return g.split(". ")[0]
        if "belum dipasang" in g:
            return "AI lokal belum dipasang"
    if galat_gemini:
        return alasan_gemini(galat_gemini)
    return "AI gagal"


def alasan_gemini(galat: list[str]) -> str:
    """
    Alasan Gemini gagal yang bisa dimengerti dan ditindaklanjuti pemiliknya.

    Sebelumnya kartu Partitur hanya menulis "Gemini gagal". Ditanyakan pemilik
    15 Oktober 2026 ("apakah ada masalah dengan gemini?"); di log ternyata
    kunci pertama 429 (kuota harian habis) dan kunci kedua 403 "Your project
    has been denied access" (proyek Google-nya diblokir). Keduanya tidak bisa
    diperbaiki dengan menunggu sebentar, dan keduanya perlu tindakan berbeda.
    """
    def jenis(g: str) -> str:
        if "PERMISSION_DENIED" in g or "denied access" in g:
            return "ditolak"
        if "RESOURCE_EXHAUSTED" in g or "429" in g or "quota" in g.lower():
            return "kuota"
        if "API_KEY_INVALID" in g or "API key not valid" in g or "API key expired" in g:
            return "tidak_sah"
        if any(x in g for x in ("503", "UNAVAILABLE", "overloaded", "timeout",
                                "timed out", "batas waktu", "504", "DEADLINE")):
            return "sibuk"
        return "lain"

    semua = {jenis(g) for g in galat} or {"lain"}
    if semua == {"kuota"}:
        return "Kuota harian Gemini habis"
    if semua == {"ditolak"}:
        return "Kunci Gemini ditolak Google (proyeknya diblokir)"
    if semua == {"kuota", "ditolak"}:
        return "Kuota Gemini habis dan kunci lainnya ditolak Google"
    if semua == {"tidak_sah"}:
        return "Kunci Gemini tidak sah"
    if "sibuk" in semua:
        return "Gemini sedang sibuk atau tidak menjawab"
    return "Gemini gagal"


def _jadwalkan_coba_lagi(ctx, video_id: str, galat: str) -> str:
    """
    Mengantrekan satu percobaan ulang untuk nanti; mengembalikan kapan, atau "".

    503 dari Gemini berarti "servernya sedang penuh, coba lagi nanti", dan
    kalimat itu adalah petunjuk yang bisa dikerjakan mesin. Sebelum ini
    petunjuk tersebut berakhir di layar sebagai saran kepada ORANG: buka
    editor, tekan Cari ulang, dan tebak sendiri kapan waktunya tepat.

    Yang diulang hanya pemilihan klipnya. Unduhan dan transkrip sudah ada dan
    tidak disentuh, jadi percobaan kedua jauh lebih murah daripada yang pertama.
    """
    sibuk = any(x in galat for x in ("503", "UNAVAILABLE", "overloaded",
                                     "high demand", "timed out", "timeout",
                                     "504", "DEADLINE", "batas waktu"))
    if not sibuk:
        return ""
    ke = int(ctx.payload.get("ulang_otomatis") or 0) + 1
    if ke > ULANG_MAKS:
        return ""

    import time as _t
    from .jobs import queue

    jeda = ULANG_JEDA[min(ke, len(ULANG_JEDA)) - 1]
    payload = {**ctx.payload, "video_id": video_id, "ulang": True,
               "use_gemini": True, "ulang_otomatis": ke}
    payload.pop("api_key", None)
    try:
        queue.enqueue("auto_clip", payload, video_id=video_id, priority=800,
                      mulai_setelah=_t.time() + jeda,
                      dedupe_key=f"auto_clip_ulang:{video_id}:{ke}")
    except Exception as e:
        log.warning("Percobaan ulang tidak bisa diantrekan: %s", str(e)[:200])
        return ""
    log.info("Gemini sibuk; percobaan ulang %d untuk %s dijadwalkan %d menit lagi",
             ke, video_id, jeda // 60)
    return f"{jeda // 60} menit lagi"


def _sudah_disunting(video_id: str) -> bool:
    """Apakah proyek ini disentuh tangan sesudah analisis terakhirnya."""
    try:
        from ..db import get_conn
        row = get_conn().execute(
            """SELECT p.updated_at AS p_at,
                      (SELECT MAX(created_at) FROM analyses WHERE video_id = ?) AS a_at
                 FROM projects p WHERE p.video_id = ?""",
            (video_id, video_id),
        ).fetchone()
    except Exception:
        return False
    if not row or row["p_at"] is None:
        return False
    return float(row["p_at"]) > float(row["a_at"] or 0)


def run_auto_clip(ctx: JobContext) -> dict:
    """
    payload: {video_id, quality, whisper_model, max_clips, use_gemini}

    Satu job yang bisa ditonton pengguna dari awal sampai akhir:
    metadata -> unduh -> transkrip -> pemilihan momen -> simpan.
    """
    import tempfile
    from pathlib import Path

    from ..config import (
        MAX_TRANSCRIPT_CHARS, get_api_key, get_model_override,
    )
    from ..repos import analyses as analyses_repo
    from ..repos import transcripts as tx_repo
    from .clipmodel import build_clip_payload
    from .heuristics import generate_candidates, validate_and_snap
    from .media import energy_track, probe, zscore
    from .transcript import get_transcript, words_to_sentences

    video_id = ctx.payload["video_id"]

    # Percobaan ulang otomatis MENGALAH pada pekerjaan tangan.
    #
    # Ia dijadwalkan sebelum orangnya membuka editor, dan berjalan dua puluh
    # lima menit kemudian. Kalau dalam jeda itu proyeknya disunting, mengganti
    # daftar klipnya berarti membuang pekerjaan orang tanpa diminta, demi
    # rekomendasi yang belum tentu lebih baik. Yang dijanjikan hanya "dicoba
    # lagi", bukan "ditimpa".
    if ctx.payload.get("ulang_otomatis") and _sudah_disunting(video_id):
        ctx.progress(1.0, stage="done",
                     message="Proyek ini sudah disunting, jadi percobaan ulang "
                             "Gemini dilewati. Tekan \"Cari ulang\" kalau "
                             "memang ingin daftarnya diganti.")
        return {"video_id": video_id, "dilewati": "sudah_disunting"}

    # Auto-clip SELALU mengambil yang terbaik kecuali diminta lain.
    #
    # Bukan pilihan gaya. Keluarannya 1080x1920, dan jendela 9:16 yang dipotong
    # dari sumber 16:9 hanya selebar 9/16 tingginya — dari 720p itu berarti
    # 405x720 yang lalu diregangkan hampir tiga kali lipat. Detail yang tidak
    # pernah terekam tidak bisa dikembalikan filter apa pun, jadi resolusi
    # sumber adalah plafon kualitas seluruh klip, dan satu-satunya tempat
    # memutuskannya adalah di sini.
    from .ytdlp import RESOLUSI_BAWAAN
    quality = ctx.payload.get("quality") or RESOLUSI_BAWAAN
    whisper_model = ctx.payload.get("whisper_model", "base")
    # 0 = biarkan sistem yang menentukan dari durasi video.
    requested_clips = int(ctx.payload.get("max_clips") or 0)
    use_gemini = bool(ctx.payload.get("use_gemini", True))
    # Cari ulang klip dari Studio: video, transkrip, dan label penutur yang
    # sudah ada dipakai lagi; hanya pemilihan momen yang diulang. Analisis
    # sebelumnya dicatat supaya pengguna bisa kembali kepadanya.
    ulang = bool(ctx.payload.get("ulang"))
    sebelumnya = analyses_repo.latest_for_video(video_id) if ulang else None

    # --- 1. Metadata ---------------------------------------------------------
    _stage_progress(ctx, "resolve", 0.2, "Membaca informasi video…")
    from .paths import adalah_impor
    impor = adalah_impor(video_id)
    if impor:
        # Video dari komputer pengguna: YouTube tidak mengenalnya sama sekali.
        # Dulu metadata tetap diminta ke YouTube — "This video is unavailable"
        # — dan impor tidak pernah bisa sampai ke klip.
        berkas = find_local_video(video_id)
        baris = media_repo.get_video(video_id) or {}
        try:
            sumber_url = json.loads(baris.get("meta_json") or "{}").get("sumber_url")
        except (TypeError, ValueError):
            sumber_url = None
        if berkas is None and sumber_url:
            # Tautan dari situs lain (TikTok, Instagram, X, ...): diunduh ke
            # folder impor, lalu diperlakukan persis seperti video impor.
            from ..config import IMPOR_DIR
            from .ytdlp import unduh_tautan
            judul_tautan = (baris.get("title") or video_id)[:44]
            _stage_progress(ctx, "download", 0.0, f"Mengunduh «{judul_tautan}»…")

            def on_dl_tautan(frac: float, message: str) -> None:
                ctx.check_cancelled()
                _stage_progress(ctx, "download", frac, message,
                                paksa=not message.startswith("Mengunduh"))

            IMPOR_DIR.mkdir(parents=True, exist_ok=True)
            aman = re.sub(r"[^\w\-]+", "_", judul_tautan).strip("_")[:40] or "video"
            with ctx.giliran_unduh(lambda: _stage_progress(
                    ctx, "download", 0.0,
                    "Menunggu giliran mengunduh, unduhan lain sedang berjalan…",
                    paksa=True)):
                hasil_tautan = unduh_tautan(sumber_url, str(IMPOR_DIR), f"{aman}_{video_id}",
                                            on_progress=on_dl_tautan)
            if not hasil_tautan.get("success"):
                raise AppError(hasil_tautan.get("error", "Pengunduhan gagal."),
                               code=hasil_tautan.get("code", "DOWNLOAD_FAILED"), status=502)
            berkas = Path(hasil_tautan["file_path"])
        if berkas is None:
            raise AppError("Berkas video impor ini sudah tidak ada di penyimpanan. "
                           "Ambil lagi videonya dari komputer.", code="IMPORT_MISSING", status=404)
        info = {"id": video_id, "title": baris.get("title") or video_id,
                "duration": float(probe(berkas).get("duration") or baris.get("duration") or 0),
                "language": None, "has_captions": False}
    else:
        try:
            info = get_video_info(video_id)
        except YtdlpError as e:
            raise AppError(e.message, code=e.code, status=502, detail=e.original) from e
        media_repo.upsert_video(info)
    title = info.get("title") or video_id
    duration = float(info.get("duration") or 0)
    from .heuristics import auto_clip_count
    max_clips = requested_clips or auto_clip_count(duration)
    ctx.check_cancelled()

    # --- 2. Pastikan video ada di lokal --------------------------------------
    audio_lang = ctx.payload.get("audio_lang") or None
    singkiran = _singkirkan_audio_lain(video_id, audio_lang)
    source = find_local_video(video_id)
    if source is None:
        _stage_progress(ctx, "download", 0.0, f"Mengunduh «{title[:44]}»…")

        def on_dl(frac: float, message: str) -> None:
            ctx.check_cancelled()
            _stage_progress(ctx, "download", frac, message,
                            paksa=not message.startswith("Mengunduh"))

        # Jalur pita dibagi beberapa unduhan saja; yang menunggu di sini tidak
        # menahan pekerjaan lain yang tidak perlu mengunduh apa pun.
        with ctx.giliran_unduh(lambda: _stage_progress(
                ctx, "download", 0.0,
                "Menunggu giliran mengunduh, unduhan lain sedang berjalan…",
                paksa=True)):
            try:
                result = download_youtube_media(video_id, quality, on_progress=on_dl,
                                                audio_lang=audio_lang)
            except BaseException:
                _selesaikan_singkiran(singkiran, False)
                raise
        _selesaikan_singkiran(singkiran, bool(result.get("success")))
        if not result.get("success"):
            raise AppError(result.get("error", "Pengunduhan gagal."),
                           code=result.get("code", "DOWNLOAD_FAILED"), status=502)
        media_repo.record_download(video_id, result)
        source = Path(result["file_path"])
    else:
        _stage_progress(ctx, "download", 1.0,
                        "Video dari komputer siap dibaca." if impor
                        else "Video sudah tersedia di penyimpanan lokal.")

    # Unduhan berjalan bersamaan dengan video lain; mulai dari sini pekerjaan
    # berat (salinan analisis, Whisper, pelacakan wajah) bergiliran satu per
    # satu dengan render, seperti sebelumnya.
    def tunggu_giliran_berat() -> None:
        ctx.giliran_cpu(lambda: _stage_progress(
            ctx, "download", 1.0,
            ("Video dari komputer siap" if impor else "Video sudah terunduh")
            + ", menunggu giliran analisis (video lain sedang diproses)…",
            paksa=True))

    # "Cari klip lagi" untuk video yang transkrip dan audionya sudah tersimpan
    # TIDAK ikut antre di belakang video lain. Isinya hanya membaca transkrip,
    # mengukur energi dari audio tersimpan, dan memanggil Gemini: ringan, dan
    # tidak memakan memori seperti Whisper atau pelacakan wajah. Dilaporkan
    # pemilik 15 Oktober 2026: pencarian ulang menunggu 15 menit di "menunggu
    # giliran analisis" sementara video lain disalin Whisper. Bila ternyata
    # perlu langkah berat (transkrip harus diambil ulang, pemisahan penutur),
    # giliran tetap diambil tepat sebelum langkah itu.
    from . import suara as _suara_cek
    ringan = bool(ulang and tx_repo.get_best(video_id) and _suara_cek.tersimpan(source))
    if not ringan:
        tunggu_giliran_berat()

    # Salinan analisis dimulai SEKARANG, di latar, sementara transkrip dan
    # pemilihan klip berjalan. Begitu pengguna membuka Studio, pelacakan wajah
    # dan gerakan sudah membaca salinan 1280 px, bukan sumber 4K-nya.
    from .proksi import siapkan as _siapkan_proksi
    if not ringan:
        _siapkan_proksi(source)

    if not duration:
        duration = float(probe(source).get("duration") or 0)
    ctx.check_cancelled()

    # --- 3. Transkrip --------------------------------------------------------
    _stage_progress(ctx, "captions", 0.2, "Mencari transkrip…")

    # Audio disimpan per sumber (services/suara.py), bukan di folder sementara:
    # mengekstraknya berarti membaca seluruh berkas video, dan "Deteksi ulang"
    # nanti membutuhkan audio yang sama.
    from . import suara
    audio_path = ""
    transcript = None
    try:
        # Audio hanya diekstrak bila benar-benar dibutuhkan — ekstraksi mahal.
        def need_audio(tahap: str = "transcribe", bagian: float = 0.02) -> str:
            nonlocal audio_path
            if not audio_path:
                if not suara.ada(source):
                    _stage_progress(ctx, tahap, bagian, "Menyiapkan audio…")
                audio_path = suara.siapkan(source) or ""
                if not audio_path:
                    raise AppError("Audio video ini tidak bisa dibaca.",
                                   code="AUDIO_FAILED", status=500)
            return audio_path

        from .captions import fetch_youtube_captions
        from ..config import get_caption_langs
        tersimpan = tx_repo.get_best(video_id) if ulang else None
        # Transkrip caption tersimpan dalam bahasa yang BUKAN bahasa video
        # adalah sisa aturan lama yang meminta bahasa Indonesia lebih dulu —
        # terukur pada video MrBeast: caption Indonesia tulisan manusia untuk
        # video berbahasa Inggris. Diambil ulang, bukan dipakai lagi. Transkrip
        # Whisper tidak disentuh: ia memang menyalin suara yang ada di berkas.
        bahasa_video = (info.get("language") or "").split("-")[0].lower()
        if (tersimpan and bahasa_video
                and str(tersimpan.get("source", "")).startswith("youtube")
                and (tersimpan.get("language") or "").split("-")[0].lower() != bahasa_video):
            log.info("Transkrip tersimpan berbahasa %s, video berbahasa %s, diambil ulang",
                     tersimpan.get("language"), bahasa_video)
            tersimpan = None
        if tersimpan and tersimpan.get("words") and tersimpan.get("sentences"):
            transcript = {"words": tersimpan["words"], "source": tersimpan["source"],
                          "language": tersimpan.get("language")}
        else:
            tersimpan = None
            # Bahasa video ikut dikirim: tanpa itu caption diminta dalam
            # bahasa pilihan lebih dulu, dan YouTube menerjemahkannya sendiri.
            # Video impor tidak punya subtitle YouTube: langsung ke Whisper.
            transcript = None if impor else fetch_youtube_captions(
                video_id, get_caption_langs(), asli=info.get("language"))

        if tersimpan:
            _stage_progress(ctx, "captions", 1.0,
                            f"Memakai transkrip tersimpan ({len(transcript['words'])} kata).")
        elif transcript:
            _stage_progress(ctx, "captions", 1.0,
                            f"Transkrip ditemukan ({len(transcript['words'])} kata).")
        else:
            tunggu_giliran_berat()
            _stage_progress(ctx, "transcribe", 0.0,
                            "Video tidak punya subtitle, menyalin ucapan dengan Whisper…")
            from .whisper import deteksi_bahasa, model_untuk, transcribe_audio
            wav = need_audio()
            # Bahasa video ikut menentukan ukuran model: aksara non-Latin
            # dikerjakan buruk oleh model kecil, dan salinan yang salah
            # menular ke subtitle, judul, DAN terjemahannya. Berkas impor
            # tidak membawa keterangan bahasa sama sekali, jadi untuk itu
            # bahasanya didengarkan dulu dari satu potongan pendek.
            bahasa_dengar = bahasa_video
            if not bahasa_dengar:
                _stage_progress(ctx, "transcribe", 0.0,
                                "Mendengarkan bahasa yang dipakai…", paksa=True)
                bahasa_dengar = deteksi_bahasa(wav)
            whisper_model, alasan_model = model_untuk(bahasa_dengar, whisper_model)
            if alasan_model:
                log.info("Whisper: %s", alasan_model)
                _stage_progress(ctx, "transcribe", 0.0, alasan_model, paksa=True)
            from .kamus_koreksi import kosakata_video
            words, language = transcribe_audio(
                wav, model_size=whisper_model, kosakata=kosakata_video(info),
                on_progress=lambda f: _stage_progress(
                    ctx, "transcribe", f,
                    f"Menyalin ucapan… {int(f * duration // 60)}:{int(f * duration % 60):02d}"
                    f" dari {int(duration // 60)}:{int(duration % 60):02d}"),
                should_cancel=lambda: ctx.cancelled,
            )
            if words:
                transcript = {"words": words, "language": language, "source": "whisper"}

        ctx.check_cancelled()

        # --- 4. Pemilihan momen ---------------------------------------------
        if not transcript or not transcript["words"]:
            # Jujur: tanpa transkrip, tidak ada subtitle dan tidak ada analisis
            # isi pembicaraan. Sistem lama MENGARANG kalimat di titik ini.
            _stage_progress(ctx, "persist", 0.5, "Video ini tidak punya transkrip.")
            payload = {
                "video_id": video_id, "title": title, "duration": duration,
                "has_transcript": False, "engine": "none", "clips": [],
                "message": "Video ini tidak punya transkrip dan ucapannya tidak bisa "
                           "disalin, jadi klip otomatis tidak bisa disusun. "
                           "Anda masih bisa memotong manual di Studio.",
            }
            analyses_repo.save(video_id=video_id, transcript_id=None, engine="heuristic",
                               model=None, params={"reason": "no_transcript"}, result=payload)
            ctx.progress(1.0, stage="done", message="Selesai tanpa transkrip.")
            return payload

        # Penanda non-ucapan dibuang SEBELUM kalimat disusun, bukan hanya saat
        # subtitle dibentuk. Kalau tidak, "[Tertawa]" tetap ikut masuk ke teks
        # kalimat — dan dari sana menular ke judul otomatis klip, ke kutipan
        # yang dikirim ke Gemini, dan ke ringkasan transkrip yang tersimpan.
        from .clipmodel import strip_non_speech
        words = strip_non_speech(transcript["words"])
        if tersimpan:
            # Kalimat tersimpan, bukan disusun ulang: label penutur dan sidik
            # suara yang tersimpan dikunci pada kalimat-kalimat INI.
            sentences = tersimpan["sentences"]
            stored = tersimpan
        else:
            # Waktu kata dirapikan terhadap suaranya SEKALI, di sini, sebelum
            # disimpan: semua klip dari video ini memakai kata yang sama, dan
            # subtitle, sorotan karaoke, serta pemecah baris (yang memecah pada
            # jeda bicara) semuanya membaca waktu ini. Lihat selaras_waktu.py.
            from . import selaras_waktu
            if selaras_waktu.aktif():
                try:
                    _stage_progress(ctx, "captions", 1.0, "Merapikan waktu subtitle…")
                    words = selaras_waktu.rapikan_dari_wav(words, need_audio("captions", 1.0))
                except AppError as e:
                    log.warning("Waktu kata tidak dirapikan: %s", e)
            sentences = words_to_sentences(words)
            tx_repo.save(video_id=video_id, source=transcript["source"],
                         model=whisper_model if transcript["source"] == "whisper" else transcript["language"],
                         language=transcript["language"], words=words, sentences=sentences)
            stored = tx_repo.get_best(video_id)

        _stage_progress(ctx, "analyze", 0.15, "Mengukur energi bicara…")
        # Dari audio tersimpan bila ada: jauh lebih kecil daripada videonya.
        energy = zscore(energy_track(suara.tersimpan(source) or source,
                                     duration=duration or 600))

        # --- Perkiraan penutur ------------------------------------------------
        # Hasilnya menempel di tiap kata sebagai "sp", sehingga setiap baris
        # subtitle nanti bisa diwarnai per orang. Ini PERKIRAAN dari warna suara,
        # bukan pengenalan suara terlatih; `speaker_confident` menyatakan apakah
        # pemisahannya cukup meyakinkan untuk dipercaya.
        speaker_count, speaker_conf, speaker_score = 0, False, None
        speaker_requested = ctx.payload.get("speakers") or None
        lama = (sebelumnya or {}).get("result") or {}
        label_lama = lama.get("label_kalimat")
        if ulang and not speaker_requested:
            speaker_requested = lama.get("speaker_requested")
        if ulang and label_lama and len(label_lama) == len(sentences):
            # Label hasil deteksi (atau deteksi ulang) pengguna DIPAKAI LAGI.
            # Mengulang pemisahan suara bisa memberi nomor yang berbeda, dan
            # warna tiap orang yang sudah diatur pengguna akan tertukar.
            _stage_progress(ctx, "analyze", 0.3, "Memakai penanda narasumber sebelumnya…")
            for sent, label in zip(sentences, label_lama):
                a, b = sent["wi"]
                for w in words[a:b]:
                    w.pop("sp", None)
                    if label:
                        w["sp"] = int(label)
            speaker_count = int(lama.get("speaker_count") or 0)
            speaker_conf = lama.get("speaker_confident", False)
            speaker_score = lama.get("speaker_score")
        elif ctx.payload.get("diarize", True) and sentences:
            tunggu_giliran_berat()
            try:
                _stage_progress(ctx, "analyze", 0.3, "Memperkirakan jumlah narasumber…")
                from .diarize import analyze_speakers, label_from_evidence
                from .sutradara import perkiraan_pemain
                jumlah = speaker_requested
                if jumlah is None:
                    # Gameplay berfacecam: jumlah orang dari GAMBAR, bukan suara.
                    # Lihat catatan di sutradara.perkiraan_pemain.
                    jumlah = perkiraan_pemain(source, duration or 0)
                # Satu orang tidak perlu dipisahkan — dan tidak perlu audio.
                dia = analyze_speakers(
                    need_audio("analyze", 0.3) if jumlah != 1 else "",
                    [(x["s"], x["e"]) for x in sentences],
                    speakers=jumlah,
                )
                speaker_count = dia.speaker_count
                speaker_conf = dia.confident
                speaker_score = dia.separation
                label_akhir = list(dia.labels)
                if jumlah is None and dia.speaker_count > 1:
                    # Tanpa satu wajah pun di video (gameplay tanpa facecam,
                    # kartun), "penutur" kecil hampir pasti efek suara atau
                    # suara tokoh game. Lihat sutradara.tanpa_wajah.
                    from .sutradara import lebur_penutur_kecil, tanpa_wajah
                    if tanpa_wajah(source, duration or 0):
                        label_akhir, baru = lebur_penutur_kecil(label_akhir)
                        if baru < speaker_count:
                            log.info("Video tanpa wajah: %d penutur dilebur jadi %d",
                                     speaker_count, baru)
                            speaker_count = baru
                if speaker_count > 1:
                    for sent, label in zip(sentences, label_akhir):
                        a, b = sent["wi"]
                        for w in words[a:b]:
                            w["sp"] = int(max(0, label))
            except Exception as e:
                # Perkiraan penutur tidak pernah boleh menjatuhkan pipeline.
                log.warning("Perkiraan penutur gagal: %s", str(e)[:200])

        _stage_progress(ctx, "analyze", 0.5, "Mencari momen paling menarik…")
        from .heuristics import DURASI_MAKS
        # Tidak ada lagi preset panjang. Panjang tiap klip ditentukan isinya —
        # lihat catatan panjang di heuristics.py.
        #
        # Kandidat dibuat lebih banyak daripada jatah akhirnya. Kelebihan itu
        # dipakai dua kali: sebagai bahan pilihan yang lebih luas untuk Gemini,
        # dan sebagai cadangan bila model mengembalikan lebih sedikit dari yang
        # diminta.
        # Tawa dan sorak di seluruh video ikut menentukan pilihan klip
        # (peristiwa_suara.peristiwa_video). Gagal atau dimatikan = None, dan
        # pemilihannya persis seperti sebelumnya.
        reaksi = None
        from . import peristiwa_suara
        if peristiwa_suara.dengar_video_aktif():
            try:
                wav_reaksi = need_audio("analyze", 0.5)
                _stage_progress(ctx, "analyze", 0.5,
                                "Mendengarkan tawa dan sorak di seluruh video…")
                reaksi = peristiwa_suara.peristiwa_video(
                    wav_reaksi, should_cancel=lambda: ctx.cancelled) or None
                if reaksi:
                    log.info("Reaksi penonton: %d peristiwa di seluruh video", len(reaksi))
            except AppError as e:
                log.warning("Tawa seluruh video dilewati: %s", e)
            ctx.check_cancelled()
        candidates = validate_and_snap(
            generate_candidates(sentences, words, energy, duration=duration,
                                max_out=max_clips + 8, reaksi=reaksi),
            sentences, duration, max_duration=DURASI_MAKS,
        )
        heuristic_pool = list(candidates)
        engine = "heuristic"
        model_used = None
        ctx.check_cancelled()

        # --- 5. Penajaman oleh AI (opsional) -----------------------------------
        #
        # Koneksi AI dicoba sesuai urutan di Pengaturan > Mesin AI (services/
        # koneksi_ai.py, 17 Oktober 2026): Gemini, OpenRouter, Claude, server
        # bergaya OpenAI, atau AI lokal OmniClip. Yang pertama berhasil yang
        # dipakai; yang gagal (kuota, ditolak, sibuk, RAM kurang) membuat
        # koneksi berikutnya dicoba. Semuanya gagal = mesin lokal, seperti dulu.
        from . import koneksi_ai as _kon
        gemini_gagal = None
        galat_kunci: list[str] = []
        galat_lain: list[str] = []
        rantai_k = _kon.rantai() if use_gemini else []
        if use_gemini and ctx.payload.get("koneksi_id"):
            # Koneksi yang dipilih sendiri di Cari ulang: hanya itu yang
            # dicoba; gagal = mesin lokal, dengan alasannya.
            dipilih = [k for k in _kon.semua() if k["id"] == ctx.payload["koneksi_id"]]
            rantai_k = dipilih or rantai_k
        if use_gemini and ctx.payload.get("api_key"):
            rantai_k = [{"id": "-", "nama": "Gemini", "penyedia": "gemini",
                         "kunci": ctx.payload["api_key"], "model": ""}] + rantai_k
        if rantai_k and candidates:
            from .penyedia_ai import pekerjaan as _kerja
            berhasil = False
            for nomor, k in enumerate(rantai_k, 1):
                if len(rantai_k) > 1:
                    _stage_progress(ctx, "gemini", 0.2,
                                    f"Memakai {k['nama']} ({nomor} dari {len(rantai_k)})…")
                else:
                    _stage_progress(ctx, "gemini", 0.2, f"Memilih klip dengan {k['nama']}…")
                try:
                    with _kerja("pilih-klip", video_id):
                        if k["penyedia"] == "gemini":
                            candidates, model_used = _pilih_gemini(
                                ctx, k["kunci"], sentences, candidates, title, max_clips,
                                duration, video_id)
                        elif k["penyedia"] == "openrouter":
                            from .gemini import refine_openrouter
                            candidates, model_used = refine_openrouter(
                                sentences=sentences, candidates=heuristic_pool,
                                video_title=title, max_clips=max_clips,
                                max_chars=MAX_TRANSCRIPT_CHARS, max_seconds=DURASI_MAKS,
                                kabar=lambda pesan: _stage_progress(ctx, "gemini", 0.6, pesan),
                                batal=ctx.check_cancelled, api_key=k["kunci"],
                                model=k.get("model") or None)
                        else:
                            from .gemini import refine_koneksi
                            if k["penyedia"] == "lokal":
                                _stage_progress(ctx, "gemini", 0.3,
                                                "Menyalakan AI lokal dan menilai kandidat klip…",
                                                paksa=True)
                            candidates, model_used = refine_koneksi(
                                k, sentences=sentences, candidates=heuristic_pool,
                                video_title=title, max_clips=max_clips,
                                max_chars=MAX_TRANSCRIPT_CHARS, max_seconds=DURASI_MAKS)
                    candidates = validate_and_snap(candidates, sentences, duration,
                                                   max_duration=DURASI_MAKS)
                    engine = k["penyedia"]
                    berhasil = True
                    _stage_progress(ctx, "gemini", 1.0, f"Dipilih {k['nama']} ({model_used}).")
                    break
                except JobCancelled:
                    raise
                except Exception as e:
                    log.warning("Koneksi AI %s gagal: %s", k["nama"], str(e)[:200])
                    candidates = list(heuristic_pool)
                    if k["penyedia"] == "gemini":
                        galat_kunci.append(str(e))
                    else:
                        galat_lain.append(str(e))
            if not berhasil:
                # Kegagalan AI TIDAK boleh menjatuhkan pipeline: hasil heuristik
                # tetap valid dan tetap jujur.
                gemini_gagal = alasan_ai(galat_kunci, galat_lain)
                nanti = _jadwalkan_coba_lagi(ctx, video_id, " | ".join(galat_kunci + galat_lain))
                _stage_progress(ctx, "gemini", 1.0,
                                f"{gemini_gagal}, memakai mesin lokal."
                                + (f" Akan dicoba lagi sendiri {nanti}." if nanti else ""))

        # Gemini sering mengembalikan lebih sedikit dari yang diminta — pada
        # video ini 11 dari 19. Sisa jatahnya diisi dari kandidat heuristik
        # terbaik yang belum terpakai, bukan dibiarkan kosong: pada podcast
        # sepanjang satu jam, bahan yang layak masih jauh lebih banyak daripada
        # yang sempat dipilih model. Klip tambahan tetap membawa
        # source "heuristic", jadi asalnya tetap terlihat di UI.
        if len(candidates) < max_clips:
            from .heuristics import _iou
            spare = sorted(heuristic_pool, key=lambda c: c.score, reverse=True)
            for cand in spare:
                if len(candidates) >= max_clips:
                    break
                if all(_iou(cand, k) <= 0.15 for k in candidates):
                    candidates.append(cand)

        # Jatah akhir ditegakkan di satu tempat: tanpa ini, jalur tanpa Gemini
        # akan mengembalikan seluruh kolam kandidat yang sengaja dibuat berlebih.
        #
        # Sekalian tumpang tindih dirapatkan. NMS di dalam generate_candidates
        # membolehkan IoU sampai 0.30 supaya kolamnya beragam; dengan jatah
        # sebelas klip itu jarang terlihat, tapi dengan sembilan belas dua klip
        # bisa berbagi tiga belas detik yang sama dan pengguna melihat dua kartu
        # berisi potongan yang nyaris identik.
        from .heuristics import _iou as _overlap
        final: list = []
        for cand in sorted(candidates, key=lambda c: c.score, reverse=True):
            if len(final) >= max_clips:
                break
            if all(_overlap(cand, k) <= 0.15 for k in final):
                final.append(cand)
        candidates = sorted(final, key=lambda c: c.start)

        # --- 6. Simpan --------------------------------------------------------
        _stage_progress(ctx, "persist", 0.4, "Menyusun hasil…")

        # Gelombang suara untuk linimasa Studio, dihitung SEKARANG dari WAV
        # pendek yang sudah diekstrak — bukan nanti dari berkas videonya.
        # Tanpa ini, membuka Studio untuk video 108 menit di cakram eksternal
        # berarti membaca berkas 3 GB penuh dulu sebelum linimasanya tampil.
        if os.path.exists(audio_path):
            try:
                from ..repos import projects as projects_repo
                from .media import waveform_peaks
                if not projects_repo.get_waveform(video_id, 1200):
                    puncak = waveform_peaks(audio_path, bins=1200, duration=duration)
                    if puncak:
                        projects_repo.save_waveform(video_id, 1200, puncak, duration)
            except Exception as e:                  # tidak boleh menggagalkan pipeline
                log.warning("Gelombang suara tidak disiapkan: %s", str(e)[:160])
        channel = (ctx.payload.get("channel")
                   or (media_repo.get_video(video_id) or {}).get("channel") or "")
        clips = [build_clip_payload(c, words=words, sentences=sentences, index=i,
                                    video_title=title, channel=channel)
                 for i, c in enumerate(candidates, 1)]

        # Tinggi sumbernya, dan peringatan bila di bawah 1080.
        #
        # Klip 9:16 hanya mengambil 9/16 lebar gambarnya lalu meregangkannya ke
        # 1080x1920. Dari sumber 720p jendelanya cuma 405x720 — hampir tiga kali
        # lipat regangan, dan tidak ada filter yang mengembalikan detail yang
        # memang tidak pernah terekam. Terlapor: "saya heran kenapa prosesnya
        # cepat, ternyata videonya resolusi rendah". Cepatnya memang gejala, dan
        # satu-satunya yang kurang adalah aplikasinya tidak pernah mengatakannya.
        tinggi_sumber = int((probe(str(source)) or {}).get("height") or 0)
        sumber_rendah = ""
        if 0 < tinggi_sumber < 1080:
            sumber_rendah = (f"Video sumbernya hanya {tinggi_sumber}p, dan itu memang "
                             f"yang tertinggi disediakan YouTube untuk video ini. "
                             f"Klip tegaknya akan terlihat lebih lunak daripada "
                             f"biasanya.")
            log.info("Sumber %s hanya %dp", video_id, tinggi_sumber)

        payload = {
            "video_id": video_id,
            "title": title,
            "duration": duration,
            "tinggi_sumber": tinggi_sumber,
            "sumber_rendah": sumber_rendah,
            "has_transcript": True,
            "transcript_source": transcript["source"],
            "transcript_words": len(words),
            "engine": engine,
            "model": model_used,
            # Model yang DIMINTA pengguna. Bila berbeda dari `model`, artinya
            # pilihannya gagal (biasanya 429 kuota habis pada model pro) dan
            # sistem memakai cadangan — itu harus terlihat, bukan disembunyikan.
            "model_requested": (ctx.payload.get("gemini_model")
                                or get_model_override() or None),
            "speaker_count": speaker_count,
            "speaker_confident": speaker_conf,
            "speaker_score": speaker_score,
            "speaker_requested": speaker_requested,
            # Gemini diminta tapi gagal: klipnya dari mesin lokal, dan itu
            # harus terbaca, bukan hanya terlihat dari label mesin.
            "gemini_gagal": gemini_gagal,
            # Penutur per kalimat — dibawa oleh "Cari ulang klip" supaya warna
            # tiap orang tidak berubah hanya karena rekomendasinya diganti.
            "label_kalimat": [
                int(words[s_["wi"][0]].get("sp", 0)) if s_["wi"][0] < len(words) else 0
                for s_ in sentences],
            "clips": clips,
            "local_url": url_sumber(video_id, source),
        }
        if sebelumnya:
            payload["sebelumnya"] = {
                "id": sebelumnya["id"],
                "engine": lama.get("engine"),
                "model": lama.get("model"),
                "clip_count": len(lama.get("clips") or []),
            }
        # Video berbahasa asing (anime Jepang, video Inggris): subtitle aslinya
        # tetap, dan terjemahannya dipasang sebagai subtitle kedua di bawahnya.
        # Kegagalan menerjemahkan tidak boleh menggagalkan klipnya.
        diterjemah = 0
        try:
            from .terjemah import bahasa_otomatis, kedua_untuk_klip
            if bahasa_otomatis() and clips:
                _stage_progress(ctx, "analyze", 0.98, "Menerjemahkan subtitle…", paksa=True)
                from ..config import get_api_key, get_model_override
                from .peringkat_model import rantai
                kunci = get_api_key() or ""
                diterjemah = kedua_untuk_klip(
                    clips, (transcript or {}).get("language") or info.get("language"),
                    api_key=kunci,
                    models=rantai(kunci, get_model_override() or None) if kunci else [],
                    konteks=title[:200])
        except Exception as e:
            log.warning("Terjemahan otomatis gagal: %s", str(e)[:200])
        analyses_repo.save(video_id=video_id,
                           transcript_id=stored["id"] if stored else None,
                           engine=engine, model=model_used,
                           params={"max_clips": max_clips,
                                   "max_clips_requested": requested_clips,
                                   "quality": quality, "ulang": ulang},
                           result=payload)

        n_bingkai = _jadwalkan_bingkai(video_id, clips, ctx.payload.get("aspect_ratio"))
        _jadwalkan_jejak(video_id, clips, ctx.payload.get("aspect_ratio"))

        ctx.progress(1.0, stage="done", message=(
            f"{len(clips)} klip siap ditinjau"
            + (f" (dengan terjemahan)" if diterjemah else "")
            + (f", bingkai {n_bingkai} klip sedang disusun AI" if n_bingkai else "")
            + (f", {gemini_gagal}, jadi dipilih mesin lokal. Coba lagi nanti."
               if gemini_gagal
               else f", dipilih {model_used}." if engine == "gemini" and model_used
               else ".")))
        return payload

    finally:
        # Audionya sengaja TIDAK dihapus — "Deteksi ulang" memakainya lagi.
        # Lihat services/suara.py.
        pass


def run_retitle(ctx: JobContext) -> dict:
    """
    payload: {video_id, only_weak}

    Menulis ulang judul dan tagar untuk klip yang sudah ada, tanpa menyentuh
    batas klip, subtitle, atau apa pun yang lain. Klip yang tidak terpilih
    Gemini pada analisis awal keluar dengan judul heuristik — kalimat dari
    klipnya sendiri, akurat dan sama sekali tidak memancing.
    """
    from ..config import get_api_key, get_model_override
    from ..repos import analyses as analyses_repo
    from .gemini import rewrite_titles
    from .peringkat_model import rantai

    video_id = ctx.payload["video_id"]
    only_weak = bool(ctx.payload.get("only_weak", True))

    from .penyedia_ai import ada_ai

    key = ctx.payload.get("api_key") or get_api_key() or ""
    if not ada_ai(key):
        raise RuntimeError("Belum ada koneksi AI yang aktif. Tambahkan di Pengaturan.")

    cached = analyses_repo.latest_for_video(video_id)
    if not cached:
        raise RuntimeError("Video ini belum punya analisis.")
    result = cached["result"]
    clips = result.get("clips") or []

    target = [
        {**c, "index": i}
        for i, c in enumerate(clips)
        if not only_weak or c.get("source") != "gemini" or not (c.get("title") or "").strip()
    ]
    if not target:
        ctx.progress(1.0, stage="done", message="Semua judul sudah ditulis AI.")
        return {"changed": 0}

    ctx.progress(0.2, stage="gemini",
                 message=f"Menulis ulang {len(target)} judul…")
    fresh, model = rewrite_titles(
        clips=target, video_title=result.get("title") or "",
        api_key=key,
        models=(rantai(key, ctx.payload.get("gemini_model") or get_model_override() or None)
                if key else []),
    )

    for idx, row in fresh.items():
        if 0 <= idx < len(clips):
            clips[idx]["title"] = row["title"]
            if row.get("hashtags"):
                clips[idx]["hashtags"] = row["hashtags"]
            clips[idx]["title_source"] = "gemini"

    result["clips"] = clips
    analyses_repo.replace_result(cached["id"], result)
    ctx.progress(1.0, stage="done",
                 message=f"{len(fresh)} judul ditulis ulang oleh {model}.")
    return {"changed": len(fresh), "model": model}


def run_tts_voice(ctx: JobContext) -> dict:
    """
    Mengunduh suara pembaca judul.

    Berkasnya 63 MB dan hanya perlu sekali. Dijadikan job supaya kemajuannya
    terlihat dan supaya ia tidak pernah berjalan diam-diam di tengah render —
    unduhan yang muncul tanpa diminta di tengah pekerjaan lain adalah cara
    tercepat membuat orang tidak percaya pada alat.
    """
    from . import tts

    ctx.progress(0.05, stage="unduh", message="Mengambil suara pembaca judul…")
    if tts.available():
        ctx.progress(1.0, stage="done", message="Suara pembaca sudah ada.")
        return {"available": True, "already": True}

    ok = tts.download_voice(on_progress=lambda name: ctx.progress(
        0.7, stage="unduh", message=f"{name} selesai diunduh."))
    if not ok:
        raise RuntimeError("Gagal mengunduh suara pembaca judul.")
    ctx.progress(1.0, stage="done", message="Suara pembaca siap dipakai.")
    return {"available": tts.available()}


# Berapa klip yang dipindai wajahnya untuk mengumpulkan jangkar.
#
# Bukan semuanya: memindai sembilan belas klip berarti menunggu belasan menit
# untuk pekerjaan yang selama ini selesai dalam dua. Delapan sudah memberi
# 85 sampai 134 potongan bertambatan pada rekaman uji — cukup banyak untuk
# membentuk model suara dan masih menyisakan separuhnya untuk mengujinya.
MAX_ANCHOR_CLIPS = 8


def _bukti_wajah(source, result: dict, sentences: list, ctx) -> Optional[dict]:
    """
    Mengumpulkan bukti "siapa yang terlihat bicara" dari beberapa klip.

    Bukti dikembalikan per KALIMAT dalam linimasa video, bukan per klip, supaya
    bisa langsung dipakai melabeli seluruh rekaman — termasuk bagian yang tidak
    pernah masuk klip mana pun.
    """
    from collections import Counter

    from .reframe import SAMPLE_FPS, plan_reframe, speaking_evidence

    klip = [c for c in (result.get("clips") or [])
            if len({l.get("speaker", 0) for l in (c.get("subtitles") or [])}) > 1]
    if not klip:
        klip = list(result.get("clips") or [])
    klip = klip[:MAX_ANCHOR_CLIPS]
    if not klip:
        return None

    # Kalimat diurut waktu sekali, lalu dicari dengan bisect — mencocokkan tiap
    # sampel ke kalimatnya secara linear akan berarti jutaan perbandingan.
    import bisect
    awal = [float(s["s"]) for s in sentences]

    suara: dict[int, Counter] = {}
    n_orang = 0
    for i, c in enumerate(klip):
        ctx.check_cancelled()
        ctx.progress(0.20 + 0.22 * i / max(1, len(klip)), stage="faces",
                     message=f"Memindai wajah klip {i + 1} dari {len(klip)}…")
        try:
            rencana = plan_reframe(str(source), c["segments"], aspect_ratio="9:16",
                                   track_only=True)
        except Exception as e:                       # noqa: BLE001
            log.info("Pemindaian wajah klip %s gagal: %s", c.get("index"), e)
            continue
        if rencana is None or not rencana.people:
            continue
        n = len(rencana.people[0])
        n_orang = max(n_orang, len(rencana.people))
        ev = speaking_evidence(rencana.people, rencana.people_motion,
                               rencana.people_seen, n)
        # Sampel klip -> detik sumber. Klip bisa tersusun dari beberapa potongan.
        batas, jalan = [], 0.0
        for seg in c["segments"]:
            batas.append((jalan, jalan + float(seg["end"]) - float(seg["start"]),
                          float(seg["start"])))
            jalan = batas[-1][1]
        for t, e in enumerate(ev):
            if e is None:
                continue
            tk = t / SAMPLE_FPS
            for lo, hi, mulai in batas:
                if lo <= tk < hi:
                    detik = mulai + (tk - lo)
                    j = bisect.bisect_right(awal, detik) - 1
                    if 0 <= j < len(sentences) and detik <= float(sentences[j]["e"]) + 0.3:
                        suara.setdefault(j, Counter())[int(e[0])] += float(e[1])
                    break

    if len(suara) < 8 or n_orang < 2:
        log.info("Bukti wajah terlalu sedikit (%d kalimat), penambatan dilewati",
                 len(suara))
        return None

    span = [None] * len(sentences)
    for j, c in suara.items():
        menang = max(c, key=c.get)
        span[j] = (menang, c[menang] / max(1e-9, sum(c.values())))
    log.info("Bukti wajah terkumpul untuk %d dari %d kalimat, %d orang",
             len(suara), len(sentences), n_orang)
    return {"span": span, "orang": n_orang}


def tambatkan_ke_wajah(video_id: str, ctx) -> Optional[dict]:
    """
    Menambatkan suara ke wajah untuk sebuah video yang analisisnya sudah ada.

    Jalur ini SUDAH ada sejak lama, tapi hanya berjalan lewat tombol "Deteksi
    ulang" yang harus ditekan sendiri — padahal ia justru yang menghasilkan
    warna penutur paling benar. Catatan di `diarize.label_from_evidence`
    menjelaskan kenapa: pengelompokan suara sendirian harus menebak DUA hal
    sekaligus (ada berapa orang, dan siapa bicara kapan), dan pada podcast
    tebakan pertamanya rapuh. Terukur pada rekaman lima orang, kurva nilainya
    datar dari k=2 sampai k=8 sehingga jumlah penuturnya praktis ditentukan
    lemparan koin.

    Dengan wajah, gambarnya yang menjawab lebih dulu: saat layar hanya memuat
    satu wajah, penyuntingnya sendiri sudah mengatakan siapa yang bicara.

    Dijalankan dari job pemanasan, bukan dari auto-klip, dan itu disengaja:
    pelacakan wajahnya memang sudah dikerjakan di sana untuk keperluan bingkai,
    jadi di sini ia praktis gratis. Menjalankannya di dalam auto-klip akan
    menambah menit-menit pada pekerjaan yang ditunggu orang di depan layar.

    Mengembalikan ringkasan bila berhasil menggantikan label lama, atau None.
    """
    from ..repos import analyses as analyses_repo
    from ..repos import transcripts as tx_repo
    from .clipmodel import rebuild_subtitles_for_segments
    from .diarize import label_from_evidence
    from .paths import find_local_video
    from .transcript import words_to_sentences

    cached = analyses_repo.latest_for_video(video_id)
    stored = tx_repo.get_best(video_id)
    source = find_local_video(video_id)
    if not cached or not stored or source is None:
        return None
    hasil = cached["result"]
    if int(hasil.get("speaker_count") or 0) < 2:
        return None                      # satu orang tidak perlu ditambatkan
    if hasil.get("tambat_wajah"):
        return None                      # sudah pernah, jangan ulangi

    words = list(stored["words"] or [])
    sentences = words_to_sentences(words)
    if not sentences:
        return None

    bukti = _bukti_wajah(source, hasil, sentences, ctx)
    if not bukti:
        return None

    # TIDAK SATU PUN wajah manusia di seluruh klip yang dipindai.
    #
    # Itu jawaban, bukan kegagalan: video kartun, animasi penjelas, rekaman
    # layar, gameplay tanpa facecam. Pemisahan suara di sana memisahkan hal
    # yang bukan orang — efek suara, musik, dan suara karakter yang diisi satu
    # pengisi suara terdengar berbeda satu sama lain. Terukur pada video
    # animasi "Kok Bisa?" milik pemiliknya: satu narator, dilaporkan 2
    # narasumber dengan keyakinan penuh.
    #
    # Jumlahnya dikembalikan ke satu, dan penanda `tambat_wajah` ikut ditulis
    # supaya pemeriksaan ini tidak berulang tiap kali.
    if not bukti.get("orang"):
        return _tanpa_wajah_satu_penutur(video_id, cached, stored, hasil, words)

    # WAV 16 kHz, bukan berkas videonya: `label_from_evidence` membaca sampel
    # mentah lewat modul `wave`, dan mp4 yang diberikan kepadanya gagal dengan
    # "file does not start with RIFF id" — sebuah pesan yang tidak menyebut
    # sama sekali bahwa yang salah adalah jenis berkasnya.
    from . import suara
    wav = suara.siapkan(source) or ""
    if not wav:
        log.info("Audio %s tidak bisa disiapkan; penambatan dilewati", video_id)
        return None

    dia = label_from_evidence(wav, [(s["s"], s["e"]) for s in sentences],
                              bukti["span"], bukti["orang"])
    if dia is None or dia.speaker_count < 2:
        return None

    for w in words:
        w.pop("sp", None)
    for kalimat, orang in zip(sentences, dia.labels):
        a, b = kalimat["wi"]
        for w in words[a:b]:
            w["sp"] = int(max(0, orang))

    baru = dict(hasil)
    baru["clips"] = [
        {**klip, "subtitles": rebuild_subtitles_for_segments(klip["segments"], words)[0]}
        for klip in (hasil.get("clips") or [])
    ]
    baru["speaker_count"] = dia.speaker_count
    baru["label_kalimat"] = [int(max(0, x)) for x in dia.labels]
    baru["speaker_confident"] = dia.confident
    baru["speaker_score"] = dia.separation
    # Penanda supaya pekerjaan ini tidak berjalan dua kali untuk video yang sama.
    baru["tambat_wajah"] = True
    analyses_repo.save(video_id=video_id, transcript_id=stored["id"],
                       engine=hasil.get("engine", "heuristic"), model=hasil.get("model"),
                       params={"tambat_wajah": True}, result=baru)
    log.info("Suara ditambatkan ke wajah untuk %s: %d penutur",
             video_id, dia.speaker_count)
    return {"speaker_count": dia.speaker_count, "confident": dia.confident}


def _tanpa_wajah_satu_penutur(video_id, cached, stored, hasil, words):
    """
    Video tanpa wajah manusia: jumlah penuturnya dikembalikan ke satu.

    Label per kata dibuang sekalian. Warna penutur yang menyala akan mewarnai
    kalimat narator yang sama dengan dua warna berbeda, dan itu terbaca sebagai
    dua orang yang sedang berbalas — persis kebalikan dari isi videonya.
    """
    from ..repos import analyses as analyses_repo
    from .clipmodel import rebuild_subtitles_for_segments

    for w in words:
        w.pop("sp", None)
    baru = dict(hasil)
    baru["clips"] = [
        {**klip, "subtitles": rebuild_subtitles_for_segments(klip["segments"], words)[0]}
        for klip in (hasil.get("clips") or [])
    ]
    baru["speaker_count"] = 1
    baru["label_kalimat"] = None
    baru["speaker_confident"] = False
    baru["tambat_wajah"] = True
    analyses_repo.save(video_id=video_id, transcript_id=stored["id"],
                       engine=hasil.get("engine", "heuristic"), model=hasil.get("model"),
                       params={"tambat_wajah": True}, result=baru)
    log.info("Video %s tidak punya wajah manusia: %s penutur dikembalikan ke 1",
             video_id, hasil.get("speaker_count"))
    return {"speaker_count": 1, "confident": False, "tanpa_wajah": True}


def run_diarize(ctx: JobContext) -> dict:
    """
    payload: {video_id, speakers}

    Menandai ulang penutur pada analisis yang SUDAH ada, tanpa mengunduh atau
    mentranskrip ulang apa pun.

    Ini jalan keluar untuk saat tebakan otomatis meleset. Pemisahan suara
    otomatis harus menebak dua hal sekaligus — berapa orangnya, dan siapa
    bicara kapan — dan yang pertama adalah bagian paling rapuhnya. Ketika
    pengguna sudah tahu jawabannya (ia menonton videonya), memberitahukan
    jumlahnya menghapus separuh masalah dan biasanya memperbaiki sisanya.
    """
    from ..repos import analyses as analyses_repo
    from ..repos import transcripts as tx_repo
    from .clipmodel import rebuild_subtitles_for_segments, strip_non_speech
    from .diarize import analyze_speakers, label_from_evidence
    from . import suara

    video_id = ctx.payload["video_id"]
    speakers = ctx.payload.get("speakers")
    speakers = int(speakers) if speakers else None

    cached = analyses_repo.latest_for_video(video_id)
    if not cached:
        raise AppError("Belum ada analisis untuk video ini.",
                       code="NO_ANALYSIS", status=404)
    stored = tx_repo.get_best(video_id)
    if not stored or not stored.get("words"):
        raise AppError("Video ini belum punya transkrip.",
                       code="NO_TRANSCRIPT", status=409)

    source = find_local_video(video_id)
    if source is None:
        raise AppError("Video sumber belum diunduh.",
                       code="SOURCE_NOT_DOWNLOADED", status=409)

    words = strip_non_speech(stored["words"])
    sentences = stored["sentences"]

    # Audio diambil hanya saat benar-benar dibutuhkan, dan dari simpanan bila
    # ada. Dulu ia diekstrak ulang di awal setiap deteksi ulang — 64 detik untuk
    # video 3,9 GB — termasuk ketika pengguna memilih SATU orang, yang tidak
    # memerlukan audio sama sekali.
    audio_path = ""

    def perlu_audio() -> str:
        nonlocal audio_path
        if not audio_path:
            if not suara.ada(source):
                ctx.progress(0.1, stage="audio",
                             message="Membaca audio video (sekali saja, lalu disimpan)…")
            audio_path = suara.siapkan(source) or ""
            if not audio_path:
                raise AppError("Audio video ini tidak bisa dibaca.",
                               code="AUDIO_FAILED", status=500)
            ctx.check_cancelled()
        return audio_path

    label = (f"Memisahkan {speakers} narasumber…" if speakers
             else "Memperkirakan jumlah narasumber…")

    def dengar(dari: float, sampai: float):
        # Hitungan suara pertama kali bisa satu setengah menit untuk video
        # dua jam; bilah yang diam selama itu terbaca sebagai macet.
        def lapor(bagian: float) -> None:
            ctx.progress(dari + (sampai - dari) * bagian, stage="diarize",
                         message=f"Mendengarkan suara tiap orang… {int(bagian * 100)}%")
            ctx.check_cancelled()
        return lapor

    spans = [(s["s"], s["e"]) for s in sentences]

    # --- Jalur pertama: tambatkan suara ke wajah -------------------------
    #
    # Dicoba lebih dulu karena ia menjawab dua pertanyaan sekaligus. Label
    # yang dihasilkannya ADALAH nomor orang, jadi warna subtitle dan nomor
    # wajah berhenti menjadi dua penomoran berbeda yang kebetulan sama-sama
    # angka. Ia menolak dirinya sendiri bila modelnya gagal uji silang, dan
    # saat itu terjadi jalur lama di bawah yang berjalan.
    dia = None
    if speakers is None:
        # Gameplay berfacecam: jumlah orangnya dibaca dari gambar lebih dulu.
        from .sutradara import perkiraan_pemain
        ctx.progress(0.15, stage="faces", message="Memeriksa apakah ini rekaman gameplay…")
        speakers = perkiraan_pemain(source, float(cached["result"].get("duration") or 0))
        if speakers:
            label = (f"Rekaman gameplay dengan {speakers} orang di facecam"
                     if speakers > 1 else "Rekaman gameplay dengan satu pemain")
    if speakers is None:
        ctx.progress(0.20, stage="faces",
                     message="Mencari siapa yang terlihat bicara…")
        bukti = _bukti_wajah(source, cached["result"], sentences, ctx)
        if bukti:
            ctx.progress(0.45, stage="diarize",
                         message="Menambatkan suara ke wajah…")
            dia = label_from_evidence(perlu_audio(), spans, bukti["span"],
                                      bukti["orang"], kemajuan=dengar(0.45, 0.8))

    if dia is None:
        ctx.progress(0.55, stage="diarize", message=label)
        dia = analyze_speakers(perlu_audio() if speakers != 1 else "",
                               spans, speakers=speakers,
                               kemajuan=dengar(0.55, 0.84))

    label_akhir, jumlah_akhir = list(dia.labels), dia.speaker_count
    if speakers is None and jumlah_akhir > 1:
        # Sama seperti analisis pertama: di video tanpa satu wajah pun,
        # "penutur" kecil adalah efek suara atau suara tokoh game.
        from .sutradara import lebur_penutur_kecil, tanpa_wajah
        ctx.progress(0.84, stage="apply", message="Memeriksa apakah ada wajah di video…")
        if tanpa_wajah(source, float(cached["result"].get("duration") or 0)):
            label_akhir, jumlah_akhir = lebur_penutur_kecil(label_akhir)

    ctx.progress(0.85, stage="apply", message="Menerapkan penanda ke subtitle…")
    # Label menempel pada KATA, bukan pada baris subtitle: batas baris bisa
    # berubah setiap kali pengguna menggeser rentang klip, sedangkan katanya
    # tidak. Dari kata, warna baris dihitung ulang kapan pun dibutuhkan.
    for word in words:
        word.pop("sp", None)
    if jumlah_akhir > 1:
        for sentence, speaker in zip(sentences, label_akhir):
            a, b = sentence["wi"]
            for word in words[a:b]:
                word["sp"] = int(max(0, speaker))

    result = dict(cached["result"])
    result["clips"] = [
        {**clip,
         "subtitles": rebuild_subtitles_for_segments(clip["segments"], words)[0]}
        for clip in (result.get("clips") or [])
    ]
    result["speaker_count"] = jumlah_akhir
    result["label_kalimat"] = ([int(max(0, x)) for x in label_akhir]
                               if jumlah_akhir > 1 else [0] * len(sentences))
    result["speaker_confident"] = dia.confident
    result["speaker_score"] = dia.separation
    result["speaker_requested"] = speakers

    analyses_repo.save(
        video_id=video_id, transcript_id=stored["id"],
        engine=result.get("engine", "heuristic"), model=result.get("model"),
        params={"rediarized": True, "speakers": speakers},
        result=result,
    )
    pesan = f"{jumlah_akhir} narasumber ditandai."
    if jumlah_akhir < dia.speaker_count:
        pesan += (f" Video ini tanpa wajah: {dia.speaker_count - jumlah_akhir} suara kecil "
                  "(efek suara, tokoh game) dilebur ke penutur utama.")
    if speakers and 1 < dia.speaker_count < speakers:
        # Jumlahnya tidak diam-diam berbeda dari yang diminta: katakan sebabnya.
        pesan = (f"Diminta {speakers} orang, tapi {speakers - dia.speaker_count} "
                 f"kelompok ternyata suara orang yang sama, {dia.speaker_count} "
                 "narasumber ditandai.")
    ctx.progress(1.0, stage="done", message=pesan)
    return {"speaker_count": dia.speaker_count,
            "speaker_confident": dia.confident,
            "speaker_score": dia.separation,
            "clips": result["clips"]}


# --- Unggah ke Google ---------------------------------------------------------

def run_upload(ctx: JobContext) -> dict:
    """
    payload: {clip_name, target, title, description, tags, privacy, folder_id,
              upload_id}

    Berjalan di lane `upload` yang lebarnya satu, jadi klip naik satu per satu
    berapa pun yang diantrekan sekaligus. Untuk YouTube ada jeda tambahan antar
    unggahan yang berhasil: mengirim selusin video ke satu kanal beruntun adalah
    persis pola yang membuat sebuah kanal ditandai.
    """
    import time as _time

    from ..config import UPLOAD_GAP_SECONDS
    from ..repos import uploads as uploads_repo
    from .google_upload import explain_error, upload_to_drive, upload_to_youtube
    from .paths import safe_media_path

    clip_name = ctx.payload["clip_name"]
    target = ctx.payload.get("target", "drive")
    upload_id = ctx.payload.get("upload_id")

    # Nama berkas datang dari klien, jadi ia tidak boleh dipakai menyusun path
    # begitu saja. safe_media_path menolak apa pun yang keluar dari CLIPS_DIR
    # dan melempar sendiri bila berkasnya tidak ada.
    from . import profil as _profil
    path = safe_media_path(_profil.kategori_klip(_profil.kini()), clip_name)
    size_mb = path.stat().st_size / (1024 * 1024)

    if target == "youtube" and UPLOAD_GAP_SECONDS > 0:
        from . import profil as _profil_u
        elapsed = _time.time() - uploads_repo.last_finished_at("youtube", _profil_u.kini())
        wait = UPLOAD_GAP_SECONDS - elapsed
        while wait > 0:
            ctx.check_cancelled()
            ctx.progress(0.01, stage="spacing",
                         message=f"Memberi jeda antar unggahan… {int(wait)} dtk lagi")
            _time.sleep(min(2.0, wait))
            wait -= 2.0

    label = "YouTube" if target == "youtube" else "Google Drive"
    ctx.progress(0.02, stage="upload",
                 message=f"Mengirim {clip_name} ke {label}… ({size_mb:.1f} MB)")

    def on_progress(frac: float) -> None:
        ctx.progress(0.02 + 0.96 * frac, stage="upload",
                     message=f"Mengirim ke {label}… {int(frac * 100)}%")

    # Sampul pilihan pengguna (services/sampul.py), bila ada. Tanpa pilihan,
    # YouTube memilih sendiri seperti sebelumnya.
    sampul_klip = None
    if target == "youtube":
        from .sampul import nama_terpilih
        calon = nama_terpilih(path)
        sampul_klip = calon if calon.is_file() else None

    try:
        if target == "youtube":
            result = upload_to_youtube(
                path,
                title=ctx.payload.get("title") or path.stem,
                description=ctx.payload.get("description", ""),
                tags=ctx.payload.get("tags") or [],
                privacy=ctx.payload.get("privacy", "private"),
                category_id=ctx.payload.get("kategori") or "24",
                sintetis=bool(ctx.payload.get("sintetis")),
                sampul=sampul_klip,
                on_progress=on_progress,
                should_cancel=lambda: ctx.cancelled,
            )
        else:
            result = upload_to_drive(
                path,
                title=ctx.payload.get("title") or path.name,
                folder_id=ctx.payload.get("folder_id", ""),
                on_progress=on_progress,
                should_cancel=lambda: ctx.cancelled,
            )
    except AppError:
        raise
    except Exception as e:
        message = explain_error(e)
        if upload_id:
            uploads_repo.fail(upload_id, message)
        log.exception("Unggahan ke %s gagal", target)
        raise AppError(message, code="UPLOAD_FAILED", status=502) from e

    if upload_id:
        uploads_repo.finish(upload_id, remote_id=result["remote_id"],
                            remote_url=result["remote_url"])

    sampul_hasil = result.get("sampul")
    pesan = f"Terunggah ke {label}."
    if sampul_hasil and not sampul_hasil.get("terpasang"):
        pesan = PESAN_SAMPUL_GAGAL.get(sampul_hasil.get("alasan"), PESAN_SAMPUL_GAGAL["gagal"])
    elif sampul_hasil:
        pesan = "Terunggah ke YouTube, dengan sampul pilihan Anda."
    ctx.progress(1.0, stage="done", message=pesan)
    return {
        "clip_name": clip_name,
        "target": target,
        "remote_id": result["remote_id"],
        "remote_url": result["remote_url"],
        **({"sampul": sampul_hasil} if sampul_hasil else {}),
    }


# Videonya sudah naik di semua kasus ini; yang gagal hanya sampulnya.
PESAN_SAMPUL_GAGAL = {
    "kanal_belum_terverifikasi": ("Terunggah ke YouTube, tapi sampulnya tidak terpasang: "
                                  "kanal perlu diverifikasi dengan nomor telepon di "
                                  "YouTube Studio untuk memakai sampul sendiri."),
    "terlalu_besar": "Terunggah ke YouTube, tapi sampulnya lebih dari 2 MB, jadi tidak terpasang.",
    "kuota": "Terunggah ke YouTube, tapi kuota harian habis sebelum sampulnya terpasang.",
    "tidak_ada": "Terunggah ke YouTube. Sampulnya sudah tidak ada di folder klip.",
    "gagal": "Terunggah ke YouTube, tapi sampulnya tidak terpasang. Pasang sendiri di YouTube Studio.",
}
