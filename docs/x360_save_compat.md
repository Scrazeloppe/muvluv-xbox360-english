# Save compatibility across patch updates

How Muv-Luv (Xbox 360) saves refer to the game data, and how the patcher keeps
saves made on one release of the English patch working on the next.

## What a save stores

- **Files:** saves live in the title's `muvluv Savedata` folder: `vmr00001.uuc`… (one per
  slot), `gdb.uuc` and `sedb.uuc`.
- **Encryption:** each `vmr` file holds a 4-byte prefix, then one block in the rio
  record cipher (`rUGP/formats/rio/crypto.py`, same size header and checksums), but
  with a different key.
  - Only the key's low 16 bits matter for the byte stream, so it can be brute-forced
    from the first chunk's checksum. The key was the same across every save tried.
  - What follows the block (about 65 KB) was not decoded; it is probably the slot thumbnail.
- **System data:** `gdb.uuc` holds the system data (the named values such as the
  ending flags) and `sedb.uuc` something small alongside it. Neither uses the `vmr`
  layout: no key of the rio cipher, at any start offset up to 24, gives two valid
  chunk checksums in a row. The first 8 bytes of both look like a size header
  with other constants: between the two files, the second word differs by the first
  word's difference shifted left by 3, as in the rio header.
  Not decoded.
- **Contents:** the decrypted block is a serialized object graph (`CObjectOcean`). The
  running VM thread (`CVm60Thread`) and its call stack (`CVmStackFrame`) refer to the
  script records they are executing by **rio references**: `08 C1`, then the encoded
  extent offset and the encoded extent size of the CRsa record.
  - The same form refers to the images on screen, including the patch's own menu art
    and slot fonts.
  - The save does not contain the script itself, only the line on screen.

## What breaks a save, tested in Xenia

The test save was made inside a story record on a baseline build. The same save was
then loaded on two variants:

| Variant | What changed | Result |
| --- | --- | --- |
| Text update | 14 bytes added to all 403 lines of that record. Every later command moves in command memory; the record keeps its place and reference. | Loads on the same line, shows the new text, plays on |
| Moved record | Only that record's place changed, so its reference changed | Crash in `sub_824E42E0` on the next line |

So a save names each record by its reference pair, and the position inside the record
survives text edits. An update keeps saves working exactly when every record and edited
object keeps its reference pair: the same place and the same extent size.

## The layout lock

`data/x360_layout.lock.json` (written by `x360/x360_layout.py`) fixes, for every script
record and every edited object, where it is written and the extent its reference names.

- **Reserved extent:** the reference always names this. The data inside may be shorter;
  the rest is zero bytes.
- **Placement:** an object stays where the original game has it when its data plus
  headroom fits there. Otherwise it is appended to `.rio.002` with headroom of 10% or
  4 KiB, whichever is larger.
- **Builds with the lock:** an English build that finds the lock places everything
  exactly as it says. The colour table keeps its original place in any case.
- **Edits that don't fit:** an edit that outgrows its reservation, or a newly edited
  object that would have to move, stops the build.
  `python x360/x360_patch.py <360 game>\game --mode english --out <dir> --update-lock`
  accepts the change and rewrites the lock. Saves standing inside the objects it names
  will not load on that release, so use it only on purpose as a last resort.
- **Scope:** the lock covers the Xbox 360 game files only. A different `.rio.002` (not
  the original Japanese disc) stops the build.
- **Content:** the lock holds file names, offsets and sizes; no game text.
- **Movies:** the clips in `game/movie/` are separate files that saves don't refer to,
  so replacing them (`x360/x360_movies.py`) can't affect saves.

When releasing an update, commit the lock unchanged if the build passed without
`--update-lock`. Saves from the previous release then keep working.
