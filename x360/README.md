# x360 — the port's scripts

All the scripts that build the English Xbox 360 version. They read from
`../data/` and write to `../output/`. `repo.py` locates those folders, so the
scripts can be run from any working directory. Every script here is used by the
build; each one's docstring explains it in detail.

## The builder

| File | Purpose |
| --- | --- |
| `x360_gui.py` | The builder's window (what `Build English.bat` opens) |
| `x360_prepare.py` | Runs the build's nine steps in order, in parallel where they don't depend on each other; also usable from the command line |
| `repo.py` | Locates `data/`, `output/` and the repository root, so `rUGP/` imports from anywhere |
| `x360_disc.py` | Reads the player's Xbox 360 disc image (.iso, XDVDFS) and unpacks it; checks the 360 files' title ID and sha256 against `data/x360_disc.json` (step 1) |
| `x360_xiso.py` | Writes the finished game folder as a disc image (.iso, XDVDFS, the layout `extract-xiso -c` makes) for iso2god, and reads every file back to check it (`x360_prepare.py --iso`, step 9) |

## Script text

| File | Purpose |
| --- | --- |
| `overlay_crsa_inventory.py` | Lists the script records in Steam's English overlay (`muvluv16.rio.ruo1`) for the text extractor (step 2) |
| `steam_text_parallel.py` | Runs AgeReVerse's Steam text extractor on all CPU cores; same output, byte for byte (step 2) |
| `export_script.py` | Turns the extracted Steam text into the paired Japanese/English script (step 2) |
| `x360_dump_crsa.py` | Decrypts the 360 script records into `data/x360_plain/` (step 3) |
| `x360_extract_text.py` | Lists the 360 script's text strings (step 3) |
| `x360_vm_stream.py` | Parser for the 360 script bytecode (commands, messages, jump targets) |
| `x360_en_match.py` | Pairs every 360 line with its Steam English line |
| `x360_choices.py` | Finds the dialogue choices on both versions |
| `x360_systext.py` | Menu and system strings (English in `data/x360_systext.tsv`) |
| `x360_textref.py` | Resolves the text tables kept by place and checksum, with the English either our own or read from Steam |
| `x360_boxes.py` | Which text box each line uses: full-page boxes keep their own line breaks, dialogue boxes leave wrapping to the engine |
| `x360_wrap.py` | Text width measurement and line wrapping |
| `x360_settings.py` | Speaker colour table (English names from Steam) |

## Archives

| File | Purpose |
| --- | --- |
| `x360_patch.py` | Builds the patched archives: inserts English, resizes script memory, relocates records, rewrites references and the `.ici` index (step 7) |
| `x360_ici.py` | Reads and rewrites the `.rio.ici` index, so a grown volume can be declared |
| `x360_layout.py` | The layout lock: fixed places and reserved sizes so saves survive patch updates (`docs/x360_save_compat.md`) |
| `x360_debugmenu.py` | Debug build only: Clear List state switcher (`--debug-menu`, a test tool; never in a release) |

## Fonts

| File | Purpose |
| --- | --- |
| `x360_rfr.py` | The 360 bitmap font: metrics, spacing tweaks |
| `x360_dialoguefont.py` | Draws Steam's English dialogue font (Arial Bold 26) into the 360 dialogue font |
| `x360_slotfont.py` | English glyphs for the save/load slot fonts, drawn the way the originals were |

## Executable

| File | Purpose |
| --- | --- |
| `x360_xex.py` | Decrypts / patches / re-hashes `default.xex` (step 7) |
| `x360_spa.py` | English achievements, title name and rich presence: the string table of the SPA (XDBF) inside `default.xex` (English in `data/x360_achievements.tsv`) |
| `x360_wordwrap.py` | The engine word-wrap patch (PowerPC code added to the executable; `docs/x360_xex_text_engine.md`) |

## Images

| File | Purpose |
| --- | --- |
| `x360_images.py` / `x360_imgpatch.py` | Exports and reinserts the 360's Cr6Ti images (proprietary rUGP engine image format) (steps 4 and 7) |
| `x360_menu_art.py` / `x360_menu_frames.py` | Draws the English menu art and runs the page generators below (step 5) |
| `x360_art.py` | Folders and drawing helpers shared by the menu art and the page generators |
| `x360_clearlist.py` | English Clear List (Extra / Unlimited ending lists) from the Steam art |
| `x360_gallery.py` | English gallery: picker page (Steam "Gallery" title), OK / Back on all 21 pages, CHIDURU redrawn as CHIZURU on her pages |
| `x360_calendar.py` | English calendar date cards (10/21-12/23), paired with Steam's by exact match of the Japanese cards |
| `x360_options_blue.py` | English Unlimited (blue) options page: Steam's blue labels, choice rows, prompts, highlight overlays |
| `x360_backlog.py` | English backlog pages (Extra: Steam "Backlog" title; both: Play Voice / Back prompts) |
| `x360_music.py` | English Music page (Jukebox): background and the song buttons |
| `x360_cg_steam.py` | Steam's English CGs, copied unchanged over the matching 360 images (`data/x360_cg_map.tsv`) |

## Movies

| File | Purpose |
| --- | --- |
| `x360_movies.py` | The three cockpit movies: decodes Steam's English clips (a Python port of AgeReVerse's movie decoder) and encodes them the way the 360 needs (step 6) |
| `x360_wmv_encode.ps1` | Encodes a video to WMV9 + WMA with Windows' own encoder (used by `x360_movies.py`) |
