#!/usr/bin/env python3
"""
Pabrik video affiliate dari kode: satu berkas JSON berisi banyak produk menjadi
banyak video, lewat server OmniClip yang sedang berjalan.

Diminta pemiliknya 23-24 Desember 2026 ("mengedit video dengan remotion atau
dari coding"). Video Montase memang sudah kode Remotion; yang belum ada adalah
cara menyusunnya tanpa membuka editor. Skrip ini memakai jalur yang sama persis
dengan tombol di tab Affiliate, jadi hasilnya sama:

  1. foto dan klip diimpor sebagai bahan (`/bahan/impor`);
  2. bila diminta, satu klip video AI gratis dibuat dari foto pertama;
  3. naskah + narasi + operasi dari pekerjaan `montase_affiliate`;
  4. operasi diterapkan dengan `model/usulan.js` milik editor (lewat Node),
     bukan salinan logikanya, supaya dokumen tidak pernah berbeda dari yang
     dibuat tangan;
  5. proyek disimpan lalu diekspor (`montase_render`); MP4-nya masuk Klip jadi.

Pemakaian (dari folder repo, server sudah jalan lewat ./start-backend.sh):

    python3 tools/pabrik_affiliate.py produk.json
    python3 tools/pabrik_affiliate.py produk.json --tanpa-render

Bentuk produk.json (jalur berkas relatif terhadap letak JSON-nya):

    {
      "suara": "edge-gadis",            # boleh kosong: suara pertama yang siap
      "varian_hook": 2,                 # 1-3 video per produk, beda pembuka (uji A/B)
      "label_ai": true,
      "subtitle": true,                 # subtitle dari teks narasi
      "musik": "musik/santai.mp3",      # musik latar, diredam saat narasi (boleh per produk)
      "toko": "Toko Ceria",             # gaya visual tersimpan di tab Affiliate (boleh per produk),
                                        # atau "gaya_visual": {"warna_harga": "#FF3355", ...}
      "logo": "logo/toko.png",          # logo di pojok kanan atas (boleh per produk; menimpa logo gaya toko)
      "produk": [
        {"nama": "Powerbank Mini 10000mAh", "harga": 89000, "harga_coret": 129000,
         "fitur": ["Bisa isi dua HP sekaligus", "Seukuran kartu ATM"],
         "untuk_siapa": "sering lupa ngecas HP", "platform": "tiktok", "gaya": "masalah",
         "foto": ["foto/powerbank-depan.jpg"], "klip": ["klip/persona-pegang.mp4"],
         "klip_ai": {"gerak": "putar", "detik": 4}},
        {"teks_halaman": "teks/botol.txt", "foto": ["foto/botol.jpg"]}
      ]
    }

`teks_halaman`: teks yang disalin dari halaman produk toko; nama, harga, dan
fitur yang tidak diisi di JSON diambil dari situ.

Yang TIDAK dilakukan: mengunggah atau memposting. Judul, caption, dan tagar
ditulis ke berkas .txt di folder keluaran untuk diunggah sendiri.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

AKAR = Path(__file__).resolve().parent.parent
FRONTEND = AKAR / "frontend"
TERAPKAN = Path(__file__).resolve().parent / "terapkan_usulan.mjs"
SELESAI = {"done", "failed", "cancelled", "error"}


class Gagal(Exception):
    pass


# --- HTTP kecil tanpa pustaka luar ---------------------------------------------

class Klien:
    def __init__(self, server: str):
        self.dasar = server.rstrip("/") + "/api"

    def _kirim(self, metode: str, jalur: str, data: bytes | None = None, jenis: str = "application/json"):
        req = urllib.request.Request(self.dasar + jalur, data=data, method=metode,
                                     headers={"Content-Type": jenis} if data is not None else {})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            isi = e.read().decode("utf-8", "replace")
            try:
                isi = json.loads(isi).get("detail") or json.loads(isi).get("message") or isi
            except ValueError:
                pass
            raise Gagal(f"{metode} {jalur}: {e.code} {str(isi)[:300]}") from e
        except urllib.error.URLError as e:
            raise Gagal(f"Server OmniClip tidak terjangkau di {self.dasar}. Jalankan ./start-backend.sh dulu.") from e

    def get(self, jalur):
        return self._kirim("GET", jalur)

    def post(self, jalur, isi=None):
        return self._kirim("POST", jalur, json.dumps(isi or {}).encode())

    def put(self, jalur, isi):
        return self._kirim("PUT", jalur, json.dumps(isi).encode())

    def unggah(self, jalur: str, berkas: Path):
        batas = uuid.uuid4().hex
        jenis = mimetypes.guess_type(berkas.name)[0] or "application/octet-stream"
        badan = (f"--{batas}\r\nContent-Disposition: form-data; name=\"berkas\"; filename=\"{berkas.name}\"\r\n"
                 f"Content-Type: {jenis}\r\n\r\n").encode() + berkas.read_bytes() + f"\r\n--{batas}--\r\n".encode()
        return self._kirim("POST", jalur, badan, f"multipart/form-data; boundary={batas}")

    def tunggu(self, job_id: str, label: str, batas_detik: float = 3600) -> dict:
        mulai = time.monotonic()
        terakhir = ""
        while time.monotonic() - mulai < batas_detik:
            j = self.get(f"/jobs/{job_id}")
            pesan = j.get("message") or j.get("stage") or ""
            if pesan and pesan != terakhir:
                print(f"    {label}: {pesan}")
                terakhir = pesan
            if j.get("status") in SELESAI:
                if j["status"] != "done":
                    raise Gagal(f"{label} gagal: {j.get('error') or j['status']}")
                return j.get("result") or {}
            time.sleep(2)
        raise Gagal(f"{label} terlalu lama (lebih dari {batas_detik / 60:.0f} menit).")


# --- langkah per produk ----------------------------------------------------------

def slug(teks: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", teks.lower()).strip("-")[:50] or "produk"


def periksa_produk(p: dict, folder: Path, musik_umum: str = "") -> list[str]:
    salah = []
    halaman = p.get("teks_halaman")
    if halaman and not (folder / halaman).is_file():
        salah.append(f"berkas tidak ada: {halaman}")
    if not str(p.get("nama") or "").strip() and not halaman:
        salah.append("nama kosong")
    if not [f for f in p.get("fitur") or [] if str(f).strip()] and not halaman:
        salah.append("fitur kosong")
    berkas = [*(p.get("foto") or []), *(p.get("klip") or [])]
    if not berkas:
        salah.append("tidak ada foto atau klip")
    musik = p.get("musik") or musik_umum
    tambahan = [x for x in (musik, p.get("logo")) if x]
    for b in berkas + tambahan:
        if not (folder / b).is_file():
            salah.append(f"berkas tidak ada: {b}")
    return salah


def terapkan(proyek: dict, hasil: dict) -> dict:
    """Operasi usulan -> dokumen, dengan model/usulan.js milik editor."""
    with tempfile.TemporaryDirectory() as d:
        masuk, keluar = Path(d) / "masuk.json", Path(d) / "keluar.json"
        masuk.write_text(json.dumps({"dokumen": proyek["dokumen"], "operasi": hasil["operasi"]}))
        r = subprocess.run(["node", str(TERAPKAN), str(masuk), str(keluar)], cwd=FRONTEND,
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise Gagal("Menerapkan operasi gagal: " + (r.stderr or r.stdout)[-400:])
        data = json.loads(keluar.read_text())
    if data["dilewati"]:
        print(f"    peringatan: {len(data['dilewati'])} operasi tidak bisa diterapkan")
    return data["dokumen"]


def tulis_terbit(folder: Path, nama: str, terbit: dict, berkas: str | None, peringatan: list[str]):
    baris = [terbit.get("judul", ""), "", terbit.get("caption", ""), "", " ".join(terbit.get("tagar") or []), ""]
    if berkas:
        baris.append(f"Video: {berkas} (di Klip jadi OmniClip)")
    baris.append("Saat mengunggah, nyalakan label konten AI di aplikasinya.")
    baris += [f"Catatan: {p}" for p in peringatan]
    (folder / f"{nama}.txt").write_text("\n".join(baris) + "\n", encoding="utf-8")


def lengkapi_dari_halaman(k: Klien, p: dict, folder: Path) -> dict:
    """Isian yang kosong diambil dari teks halaman toko; yang ditulis di JSON menang."""
    if not p.get("teks_halaman"):
        return p
    r = k.post("/montase/affiliate/baca-produk", {"teks": (folder / p["teks_halaman"]).read_text(encoding="utf-8")})
    hasil = dict(p)
    for kunci, nilai in (r.get("produk") or {}).items():
        if hasil.get(kunci) in (None, "", []):
            hasil[kunci] = nilai
    print(f"    data dari halaman ({r.get('sumber')}): {hasil.get('nama')}, {len(hasil.get('fitur') or [])} fitur")
    if not hasil.get("nama") or not hasil.get("fitur"):
        raise Gagal("Nama atau fitur tidak terbaca dari teks halamannya; isi langsung di JSON.")
    return hasil


def gaya_visual(k: Klien, p: dict, setelan: dict):
    """Gaya dari JSON (`gaya_visual`), atau gaya toko tersimpan menurut nama (`toko`)."""
    langsung = p.get("gaya_visual") or setelan.get("gaya_visual")
    if langsung:
        return langsung
    toko = p.get("toko") or setelan.get("toko")
    if not toko:
        return None
    for g in k.get("/montase/affiliate/gaya").get("gaya") or []:
        if g["nama"].lower() == str(toko).lower():
            return g
    raise Gagal(f"Gaya toko \"{toko}\" belum disimpan. Simpan dulu di tab Affiliate, atau tulis gaya_visual.")


def buat_produk(k: Klien, p: dict, folder: Path, setelan: dict, keluaran: Path, render: bool) -> list[dict]:
    print(f"\n== {p.get('nama') or p.get('teks_halaman')}")
    p = lengkapi_dari_halaman(k, p, folder)
    nama = str(p["nama"]).strip()
    foto = [k.unggah("/montase/bahan/impor", folder / f)["id"] for f in p.get("foto") or []]
    klip = [k.unggah("/montase/bahan/impor", folder / f)["id"] for f in p.get("klip") or []]
    print(f"    bahan: {len(foto)} foto, {len(klip)} klip")
    if p.get("klip_ai") and foto:
        ai = p["klip_ai"] if isinstance(p["klip_ai"], dict) else {}
        try:
            j = k.post("/montase/video-ai", {"bahan": foto[0], "nama_produk": nama,
                                             "gerak": ai.get("gerak", "putar"), "detik": ai.get("detik", 4)})
            klip.insert(0, k.tunggu(j["job_id"], "klip AI", 1200)["bahan"]["id"])
        except Gagal as e:
            print(f"    klip AI dilewati: {e}")
    logo_jalur = p.get("logo") or setelan.get("logo")
    logo = k.unggah("/montase/bahan/impor", folder / logo_jalur)["id"] if logo_jalur else ""
    musik_jalur = p.get("musik") or setelan.get("musik")
    musik = k.unggah("/montase/bahan/impor", folder / musik_jalur)["id"] if musik_jalur else ""
    bahan = [*foto[:1], *klip, *foto[1:]]          # foto utama dulu (hook), lalu klip, lalu foto lain
    produk = {x: p.get(x) for x in ("nama", "harga", "harga_coret", "fitur", "untuk_siapa", "platform", "ajakan")
              if p.get(x) not in (None, "")}
    dasar = {"produk": produk, "bahan": bahan, "gaya": p.get("gaya", "fitur"),
             "narasi": setelan.get("narasi", True), "suara": setelan.get("suara", ""),
             "label_ai": setelan.get("label_ai", True), "pakai_ai": setelan.get("pakai_ai", True),
             "musik": musik, "subtitle": bool(setelan.get("subtitle", True)),
             "gaya_visual": gaya_visual(k, p, setelan), **({"logo": logo} if logo else {})}
    n_varian = max(1, min(3, int(setelan.get("varian_hook") or 1)))
    hasil_semua, naskah, sumber = [], None, "lokal"
    for ke in range(n_varian):
        huruf = chr(65 + ke)
        proyek = k.post("/montase/proyek", {"nama": f"Affiliate {nama} {huruf}"[:80],
                                            "kanvas": {"lebar": 1080, "tinggi": 1920, "fps": 30}})
        isi = dict(dasar)
        if naskah is not None:
            if ke >= len(naskah.get("hook_varian") or []):
                break
            isi.update(naskah=naskah, sumber=sumber, hook_ke=ke)
        j = k.post(f"/montase/proyek/{proyek['id']}/affiliate", isi)
        hasil = k.tunggu(j["job_id"], f"naskah {huruf}", 900)
        if naskah is None:
            naskah, sumber = hasil["naskah"], hasil.get("sumber", "lokal")
        hook = hasil["naskah"]["segmen"][0]["teks_layar"]
        print(f"    varian {huruf}: hook \"{hook}\" ({hasil.get('sumber')}, {len(hasil['operasi'])} operasi)")
        proyek = k.get(f"/montase/proyek/{proyek['id']}")
        dokumen = terapkan(proyek, hasil)
        k.put(f"/montase/proyek/{proyek['id']}", {"dokumen": dokumen, "revisi": proyek["revisi"]})
        berkas = None
        if render:
            j = k.post(f"/montase/proyek/{proyek['id']}/ekspor")
            berkas = k.tunggu(j["job_id"], f"render {huruf}", 3600).get("berkas")
            print(f"    video {huruf}: {berkas}")
        tulis_terbit(keluaran, f"{slug(nama)}-{huruf}", hasil["terbit"], berkas, hasil.get("peringatan") or [])
        # Catatan uji A/B: tayangan diisi pemilik di tab Affiliate sesudah diunggah.
        k.post("/montase/affiliate/uji", {"proyek_id": str(proyek["id"]), "produk": nama[:80], "varian": huruf,
                                          "hook": (hook or "")[:80], "platform": produk.get("platform") or ""})
        hasil_semua.append({"produk": nama, "varian": huruf, "hook": hook, "proyek": proyek["id"],
                            "berkas": berkas, "peringatan": hasil.get("peringatan") or []})
    return hasil_semua


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Banyak produk -> banyak video affiliate lewat OmniClip.")
    ap.add_argument("berkas", type=Path, help="produk.json")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--keluaran", type=Path, help="folder untuk judul/caption (bawaan: di samping JSON)")
    ap.add_argument("--tanpa-render", action="store_true", help="hanya susun proyek di Montase, tanpa ekspor MP4")
    a = ap.parse_args(argv)

    setelan = json.loads(a.berkas.read_text(encoding="utf-8"))
    folder = a.berkas.resolve().parent
    keluaran = (a.keluaran or folder / "hasil-affiliate").resolve()
    keluaran.mkdir(parents=True, exist_ok=True)
    daftar = setelan.get("produk") or []
    salah = {str(p.get("nama") or i): periksa_produk(p, folder, setelan.get("musik") or "")
             for i, p in enumerate(daftar)}
    salah = {n: s for n, s in salah.items() if s}
    if not daftar or salah:
        for n, s in salah.items():
            print(f"{n}: {', '.join(s)}", file=sys.stderr)
        print("Perbaiki produk.json dulu; belum ada yang dibuat." if daftar else "Daftar produk kosong.",
              file=sys.stderr)
        return 2
    k = Klien(a.server)
    k.get("/montase/setelan")
    ringkasan, gagal = [], []
    for p in daftar:
        try:
            ringkasan += buat_produk(k, p, folder, setelan, keluaran, not a.tanpa_render)
        except Gagal as e:
            print(f"    GAGAL: {e}", file=sys.stderr)
            gagal.append({"produk": p.get("nama"), "galat": str(e)})
    (keluaran / "ringkasan.json").write_text(json.dumps({"video": ringkasan, "gagal": gagal},
                                                        ensure_ascii=False, indent=2), encoding="utf-8")
    jenis = "proyek Montase" if a.tanpa_render else "video"
    print(f"\nSelesai: {len(ringkasan)} {jenis} dari {len(daftar)} produk, {len(gagal)} gagal. Caption di {keluaran}")
    return 1 if gagal else 0


if __name__ == "__main__":
    sys.exit(main())
