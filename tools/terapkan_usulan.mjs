/**
 * Menerapkan operasi usulan ke dokumen proyek dengan fungsi model editor
 * (frontend/src/features/montase/model/usulan.js), untuk tools/pabrik_affiliate.py.
 *
 *   node tools/terapkan_usulan.mjs masuk.json keluar.json
 *   masuk.json  = {dokumen, operasi}
 *   keluar.json = {dokumen, dilewati}
 */
import fs from 'node:fs';
import { terapkanOperasi } from '../frontend/src/features/montase/model/usulan.js';

const [, , masuk, keluar] = process.argv;
const { dokumen, operasi } = JSON.parse(fs.readFileSync(masuk, 'utf8'));
const hasil = terapkanOperasi(dokumen, operasi);
fs.writeFileSync(keluar, JSON.stringify({ dokumen: hasil.dokumen, dilewati: hasil.dilewati }));
