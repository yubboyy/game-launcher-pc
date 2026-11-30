# PS5-Style Game Launcher

**English** | [Bahasa Indonesia](README.id.md)

A Windows game launcher with a PS5-style home screen. It brings your **Steam**, **Epic Games**, **Xbox / Game Pass**, and **local-folder** games together in one place, with official artwork fetched automatically.

![Game Launcher home screen](docs/screenshot.jpg)

## Features
- PS5-style UI: game row, full-screen artwork, title logo, Play button, info cards
- **Steam**, **Epic Games**, and **Xbox / Game Pass / Microsoft Store** games detected automatically, each with its own tab
- Games from local folders and from plugged-in SSD/HDD/USB drives, which appear and disappear as drives are connected or removed
- Automatic artwork (cover, hero, logo) plus genre and developer
- Steam trophies with Platinum/Gold/Silver/Bronze tiers based on rarity
- Play time and statistics, Favorites, Playing/Completed status, search, library sorting and filtering
- Profile: pick a built-in avatar, a picture from a file, your Steam profile picture, or your name initial; change your display name
- Keyboard, mouse, and PS/Xbox controller support (hold the stick to keep scrolling)
- Controller screenshots, summon the launcher from inside a game, console mode, Power menu
- Back up and restore launcher data
- Two languages: English / Bahasa Indonesia, following your Windows language automatically (switch any time in Settings)

## Install
1. Install **Python 3.11+** from python.org (tick *Add Python to PATH*).
2. Download the latest ZIP from the **[Releases](../../releases/latest)** page, extract it anywhere, then run **`install.bat`**. (Or `git clone` this repo.)
3. Open **Game Launcher** from your Desktop. Steam, Epic, and Xbox games are picked up right away. For games in other folders, edit `config.json` → `game_folders`.
4. Pin to the taskbar: search "Game Launcher" in Start → right-click → *Pin to taskbar*.

## Controls
| Action | Keyboard | Controller |
|---|---|---|
| Move | ← → ↑ ↓ | D-pad / left stick |
| Play / select | Enter | ✕ / A |
| Back | Esc | ○ / B |
| Switch tab | Tab, Q / E | L1 / R1 |
| Search | Ctrl+F | △ / Y |
| Game menu | — | □ / X |
| Settings | — | Options / Start |
| Screenshot | — | Share / Create (short press) |
| Summon launcher | — | PS button, or Share + Options |
| Rescan / full screen | F5 / F11 | — |

## Epic Games & Xbox
- **Epic Games:** the launcher reads the games installed through the Epic Games Launcher and starts them **through Epic**, so sign-in, cloud saves, and Epic achievements keep working. The Epic Games Launcher must be installed.
- **Xbox / Game Pass / Microsoft Store:** modern PC-format games (GDK, with a `MicrosoftGame.config` file) are started through Windows, just like opening them from the Start menu.
- Epic and Xbox achievements live on each store's servers, so they are not shown in the launcher. Play time is still recorded while the launcher is running.
- Turn them off in `config.json`: `"scan_epic": false` / `"scan_xbox": false`.

## Notes
- `config.json` holds personal data (including API keys) and is **not** committed. Use `config.example.json` as a template.
- SteamGridDB API key (optional, free): sign in at steamgriddb.com with your Steam account → Preferences → API.
- **Proxy (off by default).** If your internet provider blocks Steam's servers, set `"use_proxies": true` in `config.json`. Steam data is then fetched through the third-party service `r.jina.ai`, which means your requests pass through their servers. Turn it on only if you need it.
- **Local achievements (offline mode).** Besides Steam, the launcher can read local achievement files (the `achievements.ini` format and the Goldberg/GSE format of the open-source Steam API emulator used for offline/LAN play). It only *reads* existing files and can be turned off with `"local_achievements": false`.

## License
[MIT](LICENSE) — free to use, modify, and share, as long as the copyright notice is kept. The software is provided "as is", without warranty.

Game artwork is downloaded from Steam/SteamGridDB at runtime and remains the property of its respective owners; no artwork is included in this repo. Steam, Epic Games, Xbox, and PlayStation are trademarks of their respective owners; this project is not affiliated with them.
