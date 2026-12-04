# Muv-Luv 360 executable: text engine notes

Addresses are virtual addresses in the decrypted default.xex image
(base 0x82000000; .text 0x820F0000-0x82599088; functions from .pdata).
Found by disassembling with Capstone (PPC32 big-endian) and following
address-constant references and callers. Characters below are given as cp932 codes.

## Message text parser - 0x823C64D8 (347 instructions)
Turns a message's raw cp932 bytes into a token list (appends via 0x823C56F0)
held by the message box object (box + 0x2BF8):
* `[` ... `]`: inline macro; the name is looked up (0x8234AFC8, table
  0x825C3B00), its text fetched through vtable slot 0x44, and parsed recursively.
* bytes < 0x1C: jump table (0x82079B60 index, 0x823C6678 targets) -> control
  tokens (line break, pause 0x03, end 0x01, 0x05 ...).
* Shift-JIS lead bytes are combined with the next byte into one 16-bit code.
* Name bracket open (0x8179): reads the speaker name up to the closing bracket
  0x817A (0x8237AAC0), looks it up in
  the character registry (0x8237DAF8 -> id, 0x8237DBF8 -> record; flag 0x3C
  bit 1), and emits token 0x0B followed by the speaker id. So the engine
  already knows who speaks each line -> natural hook for per-speaker colour.
* Quote open / close (0x8175 / 0x8176) after a known speaker: tokens 0x0C / 0x0D
  (quote start / end, used for the hanging indent).

## Per-character glyph routine - 0x82361AD0 (378 instructions)
Virtual method (font classes, vtables 0x82060D38 / 0x82060E30, slot 17 = +0x44).
Special-cases 0x20 (space), 0x8140 (full-width space), 0x815C (dash), 0x849F;
reads the .rfr glyph metrics: +7 width, +8 height, +9 x offset, +10 top,
+11 advance.

## Layout loop - 0x823C8468 (536 instructions)
Walks a message's tokens (state +0x0C next index, +0x08 entry -> +0x28 codes).
Box: +0x2BBC pen x, +0x2BBE pen y, +0x16C line-start x, +0x5C width (used to
centre a line), +0x2BD8 flags. Before placing a character it calls the fit check
0x823C6C80 (and, for kinsoku, 0x823C6B68); "doesn't fit" -> new line, pen x =
line start, index - 1 (the same character is placed again). A space (0x20 or
0x8140) at a line start is skipped. Advance: 0x8231DE38(&out, code, state+0x24
font attributes) * 0.862069 (0x8205C7F0).

Fit check 0x823C6C80: pen >= state+0x34 (line limit) and pen > line start ->
break, unless the character is hanging punctuation (table at 0x82379630: the comma, full stop,
question mark, closing quotes and bracket, and the small tsu)
and pen < state+0x38.

## Word-wrap patch (x360_wordwrap.py)
New check at 0x82599100 (zero padding after the last .text function); both
calls in the layout loop (0x823C87F0, 0x823C8968) point to it. On a space it
measures the following word with the engine's own advance; if it would cross
the line limit it reports a break, else it falls through to the original check.

## Script-visible settings seen in .rdata
OM_SetMsgTextLayout (one int "layout value"), OM_SetMsgOutputSpeed,
OM_SetFont, OM_SetFontSoftAttrib, OM_SetBoxPos; properties nMainFontColor,
nSelectedFontColor, nFontBlank, __nTextBoxFontBlank; font class CS5RFont.

## Other executable patches (x360_xex.py, x360_spa.py)
* Choice numbering: the choice box builds each line as number + separator + text.
  The separator is a standalone cp932 string in .rdata (0x8206B508, right after the
  "CMsgSelBox" class name), replaced in place by ". " (same length).
* Save/load slot text: cp932 strings in .rdata that the slot code formats itself,
  replaced in place (new text plus zero padding, so no address moves). Each is
  identified by its size and sha256.
* Achievements, title name and rich presence: the string table of the SPA (XDBF)
  resource (x360_spa.py).
* After patching, the page hash chain and the header digest are recomputed. The RSA
  signature can't be redone; Xenia doesn't check it and RGH/JTAG kernels skip it.

## Don't patch the settings defaults
The settings defaults are entries in .data (`[default, section, name, type, offset]`).
The 360's defaults already equal Steam's, and patching them crashed the game.
