# PS5-Style Game Launcher

[English](README.md) | **Bahasa Indonesia**

Launcher game untuk Windows dengan tampilan ala home screen PS5. Menggabungkan game **Steam**, **Epic Games**, **Xbox / Game Pass**, dan game dari **folder lokal** dalam satu layar, lengkap dengan artwork resmi yang dicari otomatis.

![Tampilan beranda Game Launcher](docs/screenshot.jpg)

## Fitur
- Tampilan PS5: deretan ikon game, artwork layar penuh, logo/judul, tombol Mainkan, kartu info
- Game **Steam**, **Epic Games**, dan **Xbox / Game Pass / Microsoft Store** terdeteksi otomatis, masing-masing punya tab sendiri
- Game dari folder lokal serta SSD/HDD/flashdisk yang dicolok, otomatis muncul & hilang saat drive dilepas
- Artwork otomatis (cover, hero, logo) plus genre & developer
- Trofi Steam dengan tingkat Platinum/Emas/Perak/Perunggu berdasarkan kelangkaan
- Waktu bermain & statistik, Favorit, status Dimainkan/Tamat, pencarian, urut & saring pustaka
- Profil: pilih avatar bawaan, foto dari file, foto profil Steam, atau inisial nama; ubah nama tampilan
- Kontrol keyboard, mouse, dan controller PS/Xbox (tahan stik untuk scroll terus)
- Screenshot dari controller, panggil launcher dari dalam game, mode konsol, menu Daya
- Cadangkan & pulihkan data launcher
- Dua bahasa: Bahasa Indonesia / English, otomatis mengikuti bahasa Windows (bisa diganti di Pengaturan)

## Pasang
1. Instal **Python 3.11+** dari python.org (centang *Add Python to PATH*).
2. Unduh ZIP terbaru dari halaman **[Releases](../../releases/latest)**, ekstrak ke folder mana saja, lalu jalankan **`install.bat`**. (Atau `git clone` repo ini.)
3. Buka **Game Launcher** dari Desktop. Game Steam, Epic, dan Xbox langsung terbaca. Untuk game di folder lain, edit `config.json` → isi `game_folders`.
4. Pin ke taskbar: cari "Game Launcher" di Start → klik kanan → *Pin to taskbar*.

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

## Epic Games & Xbox
- **Epic Games:** launcher membaca daftar game yang terpasang lewat Epic Games Launcher dan menjalankannya **lewat Epic**, jadi login, cloud save, dan pencapaian Epic tetap berjalan. Epic Games Launcher harus terpasang.
- **Xbox / Game Pass / Microsoft Store:** game format PC modern (GDK, ada file `MicrosoftGame.config`) dijalankan lewat Windows, sama seperti dibuka dari Start Menu.
- Trofi Epic & Xbox hanya ada di server masing-masing toko, jadi tidak ditampilkan di launcher. Waktu bermain tetap dicatat selama launcher berjalan.
- Matikan lewat `config.json`: `"scan_epic": false` / `"scan_xbox": false`.

## Catatan
- `config.json` berisi data pribadi (termasuk API key) dan **tidak** ikut di-commit. Pakai `config.example.json` sebagai contoh.
- API key SteamGridDB (opsional, gratis): login di steamgriddb.com dengan akun Steam → Preferences → API.
- **Proxy (mati secara default).** Jika server Steam diblokir provider internetmu, set `"use_proxies": true` di `config.json`. Data Steam lalu diambil lewat layanan pihak ketiga `r.jina.ai`, artinya permintaanmu melewati server mereka. Nyalakan hanya jika perlu.
- **Achievement lokal (mode offline).** Selain dari Steam, launcher bisa membaca file achievement lokal (format `achievements.ini` dan format Goldberg/GSE, emulator Steam API open-source untuk bermain offline/LAN). Fitur ini hanya *membaca* file yang sudah ada dan bisa dimatikan dengan `"local_achievements": false`.

## Lisensi
[MIT](LICENSE) — bebas dipakai, diubah, dan dibagikan, dengan tetap mencantumkan pemberitahuan hak cipta. Perangkat lunak diberikan "apa adanya" tanpa jaminan.

Artwork game diunduh dari Steam/SteamGridDB saat aplikasi berjalan dan tetap milik pemegang hak masing-masing; artwork tidak disertakan di repo ini. Steam, Epic Games, Xbox, dan PlayStation adalah merek dagang milik pemiliknya masing-masing; proyek ini tidak berafiliasi dengan mereka.
