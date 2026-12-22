"""
Aset sisipan: berkas yang diimpor pengguna ke Studio.

Berkas diterima SEPOTONG-SEPOTONG ke berkas sementara, bukan dibaca utuh ke
memori: cuplikan pertandingan bisa ratusan megabita, dan `await berkas.read()`
pada ukuran itu adalah cara tercepat menghabiskan RAM mesin 8 GB ini.
"""

import asyncio
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse

from ..errors import AppError, NotFound
from ..services import aset as aset_svc

router = APIRouter(prefix="/api/aset", tags=["aset"])

BATAS_UKURAN = 2 * 1024 * 1024 * 1024    # 2 GB


@router.get("")
async def daftar_aset():
    return {"aset": await asyncio.to_thread(aset_svc.daftar)}


@router.post("")
async def unggah_aset(berkas: UploadFile = File(...)):
    nama = Path(berkas.filename or "berkas").name
    tmp = Path(tempfile.mkstemp(prefix="omni_aset_", suffix=Path(nama).suffix)[1])
    total = 0
    try:
        with open(tmp, "wb") as keluar:
            while True:
                blok = await berkas.read(1 << 20)
                if not blok:
                    break
                total += len(blok)
                if total > BATAS_UKURAN:
                    raise AppError("Berkas terlalu besar (maksimal 2 GB).",
                                   code="ASET_TERLALU_BESAR", status=413)
                keluar.write(blok)
        return await asyncio.to_thread(aset_svc.simpan_unggahan, tmp, nama)
    except ValueError as e:
        raise AppError(str(e), code="ASET_TIDAK_SAH", status=422) from e
    finally:
        tmp.unlink(missing_ok=True)


class SoundboardRequest(BaseModel):
    url: str = Field(..., max_length=2000)
    nama: str = Field("", max_length=120)


@router.post("/soundboard/cari")
async def cari_soundboard(req: SoundboardRequest):
    """
    Daftar suara pada sebuah halaman papan suara.

    Yang diunduh adalah rekaman MILIK ORANG LAIN; lihat catatan panjang di
    services/soundboard.py soal kenapa fitur ini berbentuk pengimpor, bukan
    bundel yang ikut di dalam aplikasi.
    """
    from ..services import soundboard

    try:
        hasil = await asyncio.to_thread(soundboard.cari, req.url)
    except ValueError as e:
        raise AppError(str(e), status=400) from e
    except Exception as e:                           # noqa: BLE001
        raise AppError(f"Halaman itu tidak bisa dibaca: {str(e)[:160]}",
                       status=502) from e
    return {"suara": hasil}


@router.post("/soundboard/ambil")
async def ambil_soundboard(req: SoundboardRequest):
    """Mengunduh satu suara ke pustaka aset pengguna."""
    from ..services import soundboard

    try:
        return await asyncio.to_thread(soundboard.ambil, req.url, req.nama)
    except ValueError as e:
        raise AppError(str(e), status=400) from e
    except Exception as e:                           # noqa: BLE001
        raise AppError(str(e)[:200], status=502) from e


class StokKunciRequest(BaseModel):
    kunci: str = Field("", max_length=120)


class StokCariRequest(BaseModel):
    kata: str = Field(..., min_length=1, max_length=80)
    orientasi: str = Field("portrait", max_length=12)


class StokAmbilRequest(BaseModel):
    url: str = Field(..., max_length=600)
    nama: str = Field("", max_length=120)


@router.get("/stok/kunci")
async def status_kunci_stok():
    """Apakah kunci Pexels sudah ada (JOB-2 F2-6). Kuncinya sendiri tidak dikirim."""
    from ..services import stok
    return {"terpasang": bool(stok.kunci())}


@router.put("/stok/kunci")
async def setel_kunci_stok(req: StokKunciRequest):
    from ..services import stok
    try:
        await asyncio.to_thread(stok.setel_kunci, req.kunci)
    except ValueError as e:
        raise AppError(str(e), status=400) from e
    return {"terpasang": bool(stok.kunci())}


@router.post("/stok/cari")
async def cari_stok(req: StokCariRequest):
    from ..services import stok
    try:
        return {"foto": await asyncio.to_thread(stok.cari, req.kata, orientasi=req.orientasi)}
    except PermissionError as e:
        raise AppError(str(e), code="STOK_KUNCI", status=401) from e
    except ValueError as e:
        raise AppError(str(e), status=400) from e
    except Exception as e:                           # noqa: BLE001
        raise AppError(f"Pexels tidak bisa dihubungi: {str(e)[:160]}", status=502) from e


@router.post("/stok/ambil")
async def ambil_stok(req: StokAmbilRequest):
    from ..services import stok
    try:
        return await asyncio.to_thread(stok.ambil, req.url, req.nama)
    except ValueError as e:
        raise AppError(str(e), status=400) from e
    except Exception as e:                           # noqa: BLE001
        raise AppError(f"Gambarnya gagal diunduh: {str(e)[:160]}", status=502) from e


@router.get("/{aset_id}/berkas")
async def berkas_aset(aset_id: str):
    """Untuk pratinjau di Studio. FileResponse mendukung Range, jadi bisa di-seek."""
    p = await asyncio.to_thread(aset_svc.jalur, aset_id)
    if p is None:
        raise NotFound("Aset tidak ditemukan.")
    return FileResponse(p)


class RakModel(BaseModel):
    kategori: str = Field(..., max_length=16)


@router.patch("/{aset_id}/rak")
async def pindah_rak(aset_id: str, body: RakModel):
    """Memindahkan aset ke rak Musik, Efek suara, atau Media."""
    data = await asyncio.to_thread(aset_svc.setel_kategori, aset_id, body.kategori)
    if data is None:
        raise NotFound("Aset tidak ditemukan, raknya tidak dikenal, "
                       "atau ini aset bawaan yang raknya tetap.")
    return data


class PeranModel(BaseModel):
    # "" = efek ini tidak dipakai penempatan otomatis.
    peran: str = Field("", max_length=16)


@router.patch("/{aset_id}/peran")
async def setel_peran(aset_id: str, body: PeranModel):
    """Memberi efek suara perannya untuk penempatan efek otomatis."""
    data = await asyncio.to_thread(aset_svc.setel_peran, aset_id, body.peran)
    if data is None:
        raise NotFound("Efek tidak ditemukan, perannya tidak dikenal, "
                       "atau berkas ini bukan suara.")
    return data


@router.delete("/{aset_id}")
async def hapus_aset(aset_id: str):
    if not await asyncio.to_thread(aset_svc.hapus, aset_id):
        raise NotFound("Aset tidak ditemukan, atau aset bawaan yang tidak bisa dihapus.")
    return {"status": "ok"}
