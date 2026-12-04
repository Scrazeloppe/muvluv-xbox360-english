# data — what the scripts read

Inputs for the scripts in [`../x360/`](../x360/). Builds go to `../output/` instead.

## In the repository

None of these hold game text: text is found by its place and the checksum of
the original, and the English is either our own (360-only text) or a reference
to a Steam text slot, read from the player's own Steam copy when the game is built.

| Path | Contents |
| --- | --- |
| `x360_disc.json` | Title ID, size and sha256 of the Japanese 360 files the build reads; the player's copy (disc image or folder) is checked against them (`x360/x360_disc.py`) |
| `x360_layout.lock.json` | Place and reserved size of every record and edited object, so saves keep working across updates (`x360/x360_layout.py`) |
| `x360_systext.tsv` | Menu and system messages, by place: record, offset, sha256 of the original, English (see `x360/x360_textref.py`) |
| `x360_theater.tsv` | Our human translation of the 360-only theater scenes, by place and checksum |
| `x360_manual.tsv` | Two messages the story-order pairing misses, by place and checksum (English read from Steam) |
| `x360_achievements.tsv` | Our English for the achievements, title name and rich presence, by string id and sha256 of the original (`x360/x360_spa.py`) |
| `x360_cg_map.tsv` | Which Steam English CG replaces which 360 image (`x360/x360_cg_steam.py`) |
| `x360_menu_art_inputs.json` | The 360 and Steam images the menu art is drawn from (build step 4 exports only these) |
| `x360_image_review.tsv` | Image review notes: 360 images paired with Steam candidates, and whether each pair was used (no script reads it) |
| `x360_glyphs.json` | Pre-rendered save-slot font glyphs, used when the HG fonts aren't installed (`x360/x360_slotfont.py`) |

## Written by the build

Made from the player's own game copies, so no copyrighted material such as the
game's script is distributed. They are not tracked (see `../.gitignore`).

| Path | Contents |
| --- | --- |
| `x360_plain/` | Decrypted 360 script records (input of the patcher) |
| `x360_script.tsv` | The 360 script's strings, by record and offset |
| `overlay-crsa-catalog.json`, `overlay-local-audit.csv` | Steam's English script records and the text read from them |
| `script_pairs.*`, `script_en.txt`, `script_jp.txt` | Steam Japanese/English script |
| `x360_image_edits/` | English menu images reinserted by the patcher |
| `x360_folders.json` | The game folders this PC used last time (so the builder doesn't ask again) |
