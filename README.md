# PS5-Style Game Launcher

Launcher game untuk Windows dengan tampilan ala home screen PS5. Menggabungkan game **Steam** (otomatis terdeteksi) dan game dari **folder lokal**, lengkap dengan artwork resmi yang dicari otomatis.

![Tampilan beranda Game Launcher](docs/screenshot.jpg)

## Fitur
- Tampilan PS5: deretan ikon game, artwork layar penuh, logo/judul, tombol Mainkan, kartu info
- Artwork otomatis (cover, hero, logo) untuk game baru maupun lama, plus genre & developer
- Dua bahasa: Bahasa Indonesia / English
- Kontrol keyboard, mouse, dan controller PS/Xbox
- Koleksi: Favorit, Dimainkan, Tamat
- Pencarian & Pustaka Game
- Waktu bermain (Steam + pelacak untuk game folder)
- Screenshot dari controller (Share/Create)
- Panggil launcher dari dalam game (tombol PS atau Share + Options)
- Mode konsol: launcher muncul lagi setelah game ditutup, menu Daya (tidur/restart/matikan)
- Profil memakai foto & nama Steam
- Trofi (achievement) dari Steam, dengan tingkat Platinum/Emas/Perak/Perunggu berdasarkan kelangkaan
- Baca game dari SSD/HDD/flashdisk yang dicolok, otomatis muncul & hilang saat drive dilepas
- Statistik waktu bermain, urutkan/saring pustaka, cadangkan & pulihkan data launcher

## Pasang / pulihkan
1. Instal **Python 3.11+** dari python.org (centang *Add Python to PATH*).
2. Unduh ZIP terbaru dari halaman **[Releases](../../releases/latest)**, ekstrak ke folder mana saja, lalu jalankan **`install.bat`**. (Atau `git clone` repo ini.)
3. Edit `config.json` → isi `game_folders` dengan folder game kamu.
4. Buka **Game Launcher** dari Desktop. Pin ke taskbar: cari "Game Launcher" di Start → klik kanan → *Pin to taskbar*.

## Kontrol
| Aksi | Keyboard | Controller |
|---|---|---|
| Pilih | ← → ↑ ↓ | D-pad / stik kiri |
| Mainkan / pilih | Enter | ✕ / A |
| Kembali | Esc | ○ / B |
| Ganti tab | Tab, Q / E | L1 / R1 |
| Cari | Ctrl+F | △ / Y |
| Menu game | — | □ / X |
| Pengaturan | — | Options / Start |
| Screenshot | — | Share / Create (tekan sebentar) |
| Panggil launcher | — | Tombol PS, atau Share + Options |
| Scan ulang / layar penuh | F5 / F11 | — |

## Catatan
- `config.json` berisi data pribadi (termasuk API key) dan **tidak** ikut di-commit. Pakai `config.example.json` sebagai contoh.
- API key SteamGridDB (opsional, gratis): login di steamgriddb.com dengan akun Steam → Preferences → API.
- **Proxy (mati secara default).** Jika server Steam diblokir provider internetmu, set `"use_proxies": true` di `config.json`. Data Steam lalu diambil lewat layanan pihak ketiga `r.jina.ai`, artinya permintaanmu melewati server mereka. Nyalakan hanya jika perlu.
- **Achievement lokal (mode offline).** Selain dari Steam, launcher bisa membaca file achievement lokal (format `achievements.ini` dan format Goldberg/GSE, emulator Steam API open-source untuk bermain offline/LAN). Fitur ini hanya *membaca* file yang sudah ada dan bisa dimatikan dengan `"local_achievements": false`.

## Lisensi
[MIT](LICENSE) — bebas dipakai, diubah, dan dibagikan, dengan tetap mencantumkan pemberitahuan hak cipta. Perangkat lunak diberikan "apa adanya" tanpa jaminan.

Artwork game diunduh dari Steam/SteamGridDB saat aplikasi berjalan dan tetap milik pemegang hak masing-masing; artwork tidak disertakan di repo ini.
