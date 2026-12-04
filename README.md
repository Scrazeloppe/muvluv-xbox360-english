
<p align="center">
  <img width="64" height="64" alt="Muv-Luv icon" src="https://github.com/user-attachments/assets/4de2f751-9578-4698-aec2-9e042d075133" />
</p>



# Muv-Luv (Xbox 360) — English Patch

An English translation patch for the Japanese-only Xbox 360 release of
**Muv-Luv**, built from the official 2016 Steam English
release. Tested in Xenia Canary and on an RGH Xbox 360.

This repository holds no game files. The builder reads your own copies of the
360 game and the Steam release and writes the English game from them.

## Example Screenshots

<p align="center">
  <img width="100%" alt="Title screen" src="https://github.com/user-attachments/assets/bdac1a5b-69cf-40c2-826c-d036da4fe533" />
</p>

<p align="center">
  <img width="49%" alt="Screenshot 2" src="https://github.com/user-attachments/assets/5e1d7482-011e-466a-bf9e-938834e1d630" />
  <img width="49%" alt="Screenshot 3" src="https://github.com/user-attachments/assets/aebad546-36b2-4015-9bf9-35af4f570be6" />
</p>

<p align="center">
  <img width="49%" alt="Screenshot 4" src="https://github.com/user-attachments/assets/7f806903-49da-4d58-81e2-a8ea5920e543" />
  <img width="49%" alt="Screenshot 5" src="https://github.com/user-attachments/assets/447bc397-607c-40e5-9d1a-77cf3c8e7fd9" />
</p>

<p align="center">
  <img width="49%" alt="Screenshot 6" src="https://github.com/user-attachments/assets/6dec3e47-a6bf-4d69-a0eb-c66922020843" />
  <img width="49%" alt="Screenshot 7" src="https://github.com/user-attachments/assets/2b0b34aa-21f1-40f4-8e49-471d95e9f601" />
</p>




## What the patch does

| Area | Status |
| --- | --- |
| Story text (≈60,000 lines) | Steam's English script inserted where every Japanese dialogue used to be. |
| Line breaking | The executable had to be remade in order to word wrap the English letters correctly. |
| Dialogue choices (222) | Steam English dialogue choices replace every Japanese dialogue choice.|
| Menu / system messages | Save, load, storage-device and confirmation messages translated to English as these have no Steam equivalent.  |
| Menu art | Title menu, options, save/load, pause menu, Clear List, gallery, backlog and Music page have English brought over from the corresponding Steam menus|
| CGs | Steam's English CGs brought over |
| Speaker colours | Each character's lines had to be added to the colour table again as English names weren't originally on it. |
| Font | Same font as Steam.|
| Movies | The three cockpit instruction clips replaced by Steam's English versions (decoded from your Steam copy, encoded as WMV9) |
| Achievements | Achievements, the game's name and rich presence in English all working on Xbox 360. |

## Saves survive patch updates

Every record and edited image is placed where `data/x360_layout.lock.json` says, with room reserved for later edits, so saves
made on one release load on the next (see `x360/x360_layout.py` and
[docs/x360_save_compat.md](docs/x360_save_compat.md)). An edit that
outgrows its room stops the build; `--update-lock` accepts it on purpose
(saves standing in the moved objects will not load) and rewrites the lock.

Your game files are only read, never changed: the build is written to a new
`Muv-Luv English` folder.

## Requirements

* Windows and Python 3.10+ (`Build English.bat` offers to install Python if it is missing) with the
  packages in `requirements-x360.txt` (the .bat installs them)
* A soft or hard modded Xbox 360 that can run unsigned code. (RGH, JTAG, BadUpdate, Peer Pressure)
* The Xbox 360 game: its disc image (`.iso`) or the whole extracted game folder
  (the builder patches `default.xex` and `game\muvluv13.rio`, `.rio.002`, `.ici`,
  `.rfr`, and copies the rest). It checks them against the Japanese release
  (title ID 465607E5, sha256).
* The Steam release of Muv-Luv (source of the English text, colours, art and movies)
* Windows' own WMV encoder, for the movies (part of Windows; "N" editions need the
  Media Feature Pack). Without it the build keeps the three Japanese clips instead.

## How to Install

* Download the zip from the releases section, unzip it anywhere you'd like.
* Double-click `Build English.bat`, pick the 360 game and the Steam folder, and
press Build. It takes a few minutes. The result is a `Muv-Luv English` folder, or
with the tick box a `Muv-Luv English.iso` disc image for use with iso2god (iso2god not provided).

## Repository layout

| Folder | Contents |
| --- | --- |
| `x360/` | The port's scripts (they can be run from any folder; `x360/repo.py` finds the others), listed in [x360/README.md](x360/README.md) |
| `data/` | Their own data: text tables by place and checksum, the layout lock, image tables ([data/README.md](data/README.md)) |
| `rUGP/` | AgeReVerse's rUGP archive readers and image codec (MIT), used by the scripts |
| `docs/` | Notes on how saves refer to the game data and on the executable's text engine |
| `output/` | Build work folder: exports and caches (not tracked; every build regenerates it) |

## Installing on the Xbox 360

Copy the `Muv-Luv English` folder to the console and run its `default.xex`. A
modified console (RGH/JTAG/Softmods) is required because the executable is no longer
signed.

For a disc image (.iso), convert `Muv-Luv English.iso` with iso2god and copy the
folder it makes to your Xbox 360.

A profile that already played the Japanese game keeps its own copy of the
achievement text, so it may still show the Japanese; a profile new to the game
gets the English.
It is recommended to start with a fresh profile of the game, simply delete Muv-Luv from the Xbox profile.

## Credits

* Script extraction uses AgeReVerse's rUGP readers (Yi Shen / RepressedAlliance, MIT),
  which are ported from GARbro (morkt, MIT). AgeReVerse's code is in `rUGP/`;
  its licence is in `LICENSE`, next to this project's own. The movie decoder (in `x360/x360_movies.py`) is a Python
  port of AgeReVerse's C CRsi codec.
* Research reference: muvluv-voice-tools (KaramachiA217).
* Disc images are read by our own XDVDFS reader (`x360/x360_disc.py`).
  extract-xiso (in XboxDev) served as the format reference; none of its code
  is included.
* English text, colours, art and movies: the official Steam release of Muv-Luv.
