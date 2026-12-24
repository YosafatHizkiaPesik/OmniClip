"""
Klip video AI gratis dari satu foto produk, lewat Space Hugging Face.

Diminta pemiliknya 23 Desember 2026: "mengenerate video dengan ai gratis".
Pilihan yang benar-benar gratis dan bisa dipanggil dari aplikasi hanya satu:
Space ZeroGPU di Hugging Face. Kuota GPU harian menurut dokumentasi Hugging
Face (diperiksa 23 Des 2026): 2 menit tanpa akun, 5 menit dengan akun gratis,
40 menit dengan PRO. Satu klip Wan 2.2 cepat (4 langkah) memakai kira-kira
satu menit GPU, jadi realistisnya 1-2 klip sehari tanpa akun dan sekitar 4-5
klip dengan akun gratis.

Yang ditimbang dan tidak dipilih:
- Veo lewat Gemini API berbayar per detik; Veo di aplikasi Gemini/Flow gratis
  dengan kredit langganan, tapi tidak punya API, jadi tetap dibuat tangan dan
  diimpor sebagai bahan biasa.
- Model lokal (Wan, LTX) butuh GPU dengan VRAM besar yang tidak dimiliki laptop
  pemiliknya.

Space milik orang lain bisa berubah, mati, atau penuh antrean. Karena itu
daftar Space di bawah adalah DATA (`PENYEDIA`), bukan kode yang tersebar: Space
baru cukup ditambah satu entri. Hasilnya disimpan ke pustaka aset dan dicatat
sebagai bahan Montase dengan nama berawalan "Video AI", supaya selalu terbaca
sebagai buatan AI.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from ..repos import montase as repo
from ..repos import settings as settings_repo
from ..services import profil

log = logging.getLogger("omniclip.montase.video_ai")

KUNCI_TOKEN = "video_ai.hf_token"
PROMPT_MAKS = 400
NEGATIF = ("blurry, distorted, deformed product, warped text, extra limbs, watermark, logo change, "
           "low quality, flicker")

# id -> cara memanggil Space-nya. `argumen(gambar, prompt, detik, handle_file)`
# mengembalikan argumen posisi untuk `Client.predict`; `hasil` = indeks keluaran
# yang berisi video. Tanda tangan Wan 2.2 dibaca dari app.py Space-nya
# (generate_video(input_image, prompt, steps, negative_prompt, duration_seconds,
# guidance_scale, guidance_scale_2, seed, randomize_seed)).
PENYEDIA = {
    "wan22_cepat": {
        "label": "Wan 2.2 cepat (Hugging Face, gratis)",
        "space": "zerogpu-aoti/wan2-2-fp8da-aoti-faster",
        "api": "/generate_video",
        "detik": (1.0, 5.0),
        "argumen": lambda gambar, prompt, detik, hf: [hf(gambar), prompt, 4, NEGATIF, detik, 1, 1, 42, True],
        "hasil": 0,
    },
}
BAWAAN = "wan22_cepat"

GERAK = {
    "putar": "slow 360 degree camera orbit around the product",
    "dekat": "slow push-in camera move towards the product, revealing details",
    "angkat": "the product gently floats and rotates, soft shadows",
    "tangan": "a hand picks up the product and shows it to the camera",
}


class GagalVideoAi(Exception):
    pass


def token() -> str:
    return (settings_repo.get(KUNCI_TOKEN, "") or os.environ.get("HF_TOKEN", "")).strip()


def setel_token(nilai: str) -> None:
    nilai = (nilai or "").strip()
    if nilai and not re.fullmatch(r"hf_[A-Za-z0-9]{20,80}", nilai):
        raise ValueError("Token Hugging Face diawali hf_. Salin utuh dari halaman Access Tokens.")
    if nilai:
        settings_repo.set_value(KUNCI_TOKEN, nilai)
    else:
        settings_repo.delete(KUNCI_TOKEN)


def daftar_penyedia() -> list[dict]:
    return [{"id": k, "label": v["label"], "detik_maks": v["detik"][1]} for k, v in PENYEDIA.items()]


def prompt_produk(nama: str, gerak: str = "putar", tambahan: str = "") -> str:
    """Prompt bahasa Inggris (model video dilatih kebanyakan dengan teks Inggris)."""
    nama = " ".join((nama or "the product").split())[:80]
    isi = f"Product commercial shot of {nama}. {GERAK.get(gerak, GERAK['putar'])}. " \
          "Clean studio lighting, sharp focus, the product shape, colors and labels stay exactly the same."
    if tambahan:
        isi += " " + " ".join(tambahan.split())
    return isi[:PROMPT_MAKS]


def pesan_galat(e: Exception) -> str:
    teks = str(e)
    rendah = teks.lower()
    if "quota" in rendah or "exceeded" in rendah:
        return ("Jatah GPU gratis Hugging Face hari ini sudah habis (2 menit tanpa akun, 5 menit dengan akun "
                "gratis). Coba lagi besok, atau buat klipnya di Flow lalu impor.")
    if "queue" in rendah and "full" in rendah:
        return "Antrean Space-nya sedang penuh. Coba lagi beberapa menit lagi."
    if "paused" in rendah or "sleeping" in rendah or "runtime error" in rendah or "could not fetch config" in rendah:
        return "Space video AI-nya sedang mati atau berubah. Pilih Space lain atau coba lagi nanti."
    if "401" in rendah or "unauthorized" in rendah or "invalid token" in rendah:
        return "Token Hugging Face ditolak. Periksa lagi tokennya di Pengaturan."
    return "Klip AI tidak bisa dibuat: " + teks[:200]


def _jalur_video(keluaran, indeks: int) -> Path:
    """Keluaran gradio_client: jalur, dict {video: jalur}, atau tuple berisi itu."""
    if isinstance(keluaran, (list, tuple)):
        keluaran = keluaran[indeks] if len(keluaran) > indeks else None
    if isinstance(keluaran, dict):
        keluaran = keluaran.get("video") or keluaran.get("path") or keluaran.get("name")
    if not keluaran or not Path(str(keluaran)).is_file():
        raise GagalVideoAi("Space tidak mengembalikan berkas video.")
    return Path(str(keluaran))


def panggil_space(gambar: Path, prompt: str, detik: float, penyedia: str = BAWAAN) -> Path:
    from gradio_client import Client, handle_file

    p = PENYEDIA.get(penyedia) or PENYEDIA[BAWAAN]
    detik = min(p["detik"][1], max(p["detik"][0], float(detik)))
    klien = Client(p["space"], hf_token=token() or None, verbose=False)
    keluaran = klien.predict(*p["argumen"](str(gambar), prompt, detik, handle_file), api_name=p["api"])
    return _jalur_video(keluaran, p["hasil"])


def catat_bahan(pid: int, video: Path, nama: str, asal: Optional[dict] = None) -> dict:
    """Video hasil masuk pustaka aset lalu dicatat sebagai bahan Montase."""
    from ..services import aset as aset_svc
    from . import bahan as bahan_svc

    with tempfile.TemporaryDirectory() as d:
        salinan = Path(d) / "video_ai.mp4"
        shutil.copyfile(video, salinan)
        info = aset_svc.simpan_unggahan(salinan, f"{nama}.mp4")
    token_profil = profil.setel(pid)
    try:
        baris = bahan_svc.rujuk("impor", info["id"], nama=nama)
    finally:
        profil.pulihkan(token_profil)
    tandai_ai(baris["id"], asal or {})
    return baris


PENANDA = "asal_ai.json"


def tandai_ai(bahan_id: str, asal: dict) -> None:
    """
    Penanda di folder turunan bahan: bahan ini gambar buatan AI. Dibaca ekspor
    (`visual_sintetis` di sidecar) supaya label konten sintetis menyala saat
    diunggah, sama seperti suara TTS. Nama "Video AI - ..." saja tidak cukup:
    nama bisa sama dengan berkas biasa yang kebetulan dinamai begitu.
    """
    import json

    from . import bahan as bahan_svc
    f = bahan_svc.folder(bahan_id)
    f.mkdir(parents=True, exist_ok=True)
    (f / PENANDA).write_text(json.dumps(asal, ensure_ascii=False), encoding="utf-8")


def dari_ai(bahan_id: str) -> bool:
    from . import bahan as bahan_svc
    return (bahan_svc.folder(bahan_id) / PENANDA).is_file()


def run_video_ai(ctx):
    """Pekerjaan `montase_video_ai`: foto produk + prompt -> klip AI di Bahan saya."""
    from ..errors import InvalidInput
    from . import bahan as bahan_svc

    p = ctx.payload
    pid = int(p.get("profil_id") or profil.kini())
    b = repo.ambil_bahan(pid, str(p.get("bahan") or ""))
    if b is None or b.get("jenis") != "gambar":
        raise InvalidInput("Pilih satu foto produk di Bahan saya.")
    gambar = bahan_svc.jalur_asli(pid, b["id"])
    if gambar is None:
        raise InvalidInput("Berkas foto produknya tidak ditemukan.")
    prompt = " ".join(str(p.get("prompt") or "").split())[:PROMPT_MAKS] \
        or prompt_produk(p.get("nama_produk") or b.get("nama") or "", p.get("gerak") or "putar")
    ctx.progress(0.1, stage="antre", message="Menunggu giliran GPU gratis di Hugging Face")
    try:
        video = panggil_space(gambar, prompt, float(p.get("detik") or 4), str(p.get("penyedia") or BAWAAN))
    except GagalVideoAi as e:
        raise InvalidInput(str(e)) from e
    except Exception as e:      # noqa: BLE001 - jaringan, kuota, Space berubah
        log.warning("Video AI gagal: %s", str(e)[:300])
        raise InvalidInput(pesan_galat(e)) from e
    ctx.progress(0.9, stage="simpan", message="Menyimpan klip")
    nama = f"Video AI - {(b.get('nama') or 'produk')[:60]}"
    penyedia = PENYEDIA.get(str(p.get("penyedia") or BAWAAN)) or PENYEDIA[BAWAAN]
    baris = catat_bahan(pid, video, nama, {"space": penyedia["space"], "prompt": prompt})
    return {"bahan": baris, "prompt": prompt}


def mulai(payload: dict) -> str:
    from ..services.jobs import queue
    pid = profil.kini()
    job_id, _ = queue.enqueue("montase_video_ai", {**payload, "profil_id": pid}, lane="net")
    return job_id
