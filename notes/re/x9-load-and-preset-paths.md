# X9 — The load and preset paths, run (F-n; RE Q10 / Q14, the loader half)

blackbox#t-074, from #t-037's plan. F-n (#t-026): on 37.4.0d, 19–20/10, a pad stayed silent four times, twice after
a preset load and twice on the first launch after a power cycle; the cell and INFO showed its file, the SD miss
counter showed nothing, and another load or power cycle cured it. This note runs the app's own load and preset code
under Unicorn, on stock 3.1.9 and on our image, against a model of the card like `test_b2load.py`'s, and asks where
that shape (a pad that names its file and has no audio) can come from. `test_loadpath.py`, 54 checks; ✓ = run by it,
*static* = read, not run. **Ours = stock on every path below**, on every one of stock's ids; ours adds only its own
ids to the full re-post.

## 1. The pad load (✓ §1–3)

The browser's load `FUN_080A0AC8` on a used Clip pad (Loop Forward `[24000, 72000)`, Start 100, Length 96000), in
order: the engine's slice list cleared (`FUN_0804C69C`), the slot's close queued (`FUN_0804C3A8`), the load request
(`FUN_0804C310`: pad id `row << 8 | col`, the path as the browser handed it, flag 1, the pad record at
`app + 0x8A88 + row·0x78 + col·0x18`, whose `+0` asset id the loader fills), then the full re-post `FUN_08099200`.
The store keeps Loop Mode `0x8E` and Loop End `0x92`, zeroes Start `0x8F`, Length `0x90` and Loop Start `0x91`; the
record's fresh byte `+0xE` := 1, the store's file length `+0x20` := 0. The re-post sends Length 0 and the stale Loop
End to the engine before the file is open.

The loader's `0xE {asset, frames}` (`FUN_080A121C`, the record found by asset id) with N frames: Length := Loop End
:= N, Loop Start 0, `+0x20` := N, and posts `0x8F 0x90 0x91 0x92` with flag 0. **With 0 frames** (the loader's post
when the header read fails, X3 §3): nothing changes and nothing is posted. The pad names its file, has Length 0 and
no audio.

## 2. The header reader on the card (✓ §4)

`FUN_08076AF4` with FatFs stubbed to serve a file (size `+0x10` and position `+0x38` of the FIL kept current; the
`f_lseek` of a file opened to read clips to its size, as FatFs does). A short copy (40 000 B, then 2 B of the
200 000 the header promises) reads OK and reports the header's 200 000 B: **the reader never holds the data size
against the file's**. The loader's frame count is then the header's, and `0xE` gives the pad Length = Loop End =
50 000 where the card holds 10 000 frames: it plays a first chunk, then nothing. That is #t-026's bench root of 21/10,
now in stock's own code.

## 3. A preset load: the cell walk (✓ §5)

The card task's reply "preset loaded" reaches the app pass `FUN_080A2258`, which calls the cell walk `FUN_0809CB4C`
(at `0x080A2A92`; the failing reply reaches the same call through `FUN_0809E160`, *static*). Its part over the 16
pads, run on 16 stores built by stock's `FUN_08093F20`:

- a load request for each named pad (flag 1, its own record, the path as the store holds it), none for an empty pad
  or a multisample one (`0xEA` set: `FUN_0809B044` loads those later, not run); a re-post of all 16;
- **no slot close, the fresh byte stays 0, Length is not zeroed**: Start, Length and the loop go to the engine as the
  preset saved them;
- `0xE` acts only when the store's Length is 0 (the switch is Length, not the fresh byte: run both ways). After a
  preset load it sets only `+0x20`, and the saved Start / Length / loop stand and are re-posted. **Nothing holds them
  to the file**: a file shorter than the saved Length keeps the saved Length;
- `0xE` with 0 frames: nothing posted, nothing changes, `+0x20` stays 0. The pad keeps its file name and the saved
  lengths, and the engine has no audio for it. **This is F-n's shape, on stock as on ours.**

## 4. The `0x1B` metadata apply (✓ §6)

`FUN_0809D998` takes the file's metadata from the loader's slot, modelled as `FUN_080741D0` leaves it (`host +
0x4348` the slot table, `host + 0x434C` asset → slot, slot `+0x2C` open, `+0x168` its meta object); stock's slot read
`FUN_08071280` and meta copy `FUN_0807744C` (into the app's at `app + 0xE984`) run real. The meta is the one the real
reader parsed from a file with an `acid` (looping, 8 beats, root 60) and a `smpl` chunk (one loop `[10000, 29999]`).

- The reader keeps the meta from a whole file in either chunk order, and from a short copy whose chunks sit before
  the audio. A short copy whose chunks sat after the audio reads OK with an empty meta, and no `0x1B` follows.
- **After a pad load** (fresh): Clip, Loop Forward, the file's loop, Root, Beat Count, and the header's Length. On a
  short copy the loop lies past the copy's last frame, so the pad loops silence. The fresh byte is cleared.
- **After a preset load** (not fresh): only Root `0xD0` and Beat Count `0xD2` move. The preset's mode, Start,
  Length and loop stand: the file's own loop is not applied.

## 5. The first launch after a boot (✓ §7, up to the request)

The card's settings reply (`0x080A2B62` in the app pass, *static*) calls `FUN_0809E518(app)`, run real:

1. it re-posts the settings store at `app + 0x8C90` (iterator `FUN_080947EC`: `+4` entries `{u16 id, u32 value}`,
   `+0xA` count) to the engine, code `0x400`, flag 0, in order. A few ids also set globals through the jump table at
   `0x0809E574` (`0x71`, `0x7B`, `0x7F`, `0x80`, `0x96`, `0xF0`, `0x10F`/`0x110`, `0x19B`; *static*, not run);
2. it looks up the saved preset name (string handle at `app + 0x8CA0`) in the preset list (`F + 0x32C`,
   `FUN_0804290C`, compared over 255 chars). Found at i: **LoadBank** `FUN_0809E218(app, i, 0)`. Empty or gone from
   the list: `LoadBank(app, 0, 1)`, the first preset, and its name is remembered in `settings.tml` (`FUN_08090CBC`).

LoadBank, now run real (X6 §5 had it *static*): its refusals hold as X6 lists them. With none, it posts engine
messages `0x36` (`FUN_0804C764`), runs `FUN_0809ACEC(app)`, posts `0x32` (`FUN_0804C714`), then a **cell reset `0x40`**
(`FUN_0804C664`, X3 §2) for each of the 16 pads (id `0x10000 | row << 8 | col`, the word at `app + 0x8CBC`), then the
preset request `FUN_08090B78` (recorded). **No pad's file is touched there**: no load request, no slot close, no
slice clear. From the request on, the card's part is a preset load's (command `0x22`, X6 §5), and its reply reaches
the walk of §3. **The boot is a preset load**; §3 and §4 are its pad side.

A load already pending, or the streamer busy (`FUN_0807125C` = 0), at that moment: LoadBank refuses, with no request
and no cell reset. The boot then loads no preset at all: empty pads, not F-n's named and silent one.

## 6. What it says about F-n

- On both of F-n's paths the app has **one way to a pad that names its file and has no audio**: the loader's `0xE`
  carries 0 frames, i.e. the header read failed (§3). The walk has already named the pad and sent the saved lengths;
  nothing clears them, nothing retries, and nothing is shown.
- A short copy on the card is a second way to silence (§2), but it does not fit F-n's cure: the copy would still be
  short on the next load. A failed read that a second load or a power cycle cures fits a **transient** read failure
  (*inferred*: card or streamer timing at a preset load; not run, the loader task itself is modelled).
- Our hooks are not on these paths' outcome: ours = stock at every step.
- For #t-026's live catch: on a silent pad, the pad record's asset id and the store's `+0x20` (0 after a failed read,
  the file's frames after a good one) tell the two apart without touching the pad.

## 7. RE Q10 / Q14, the loader half

- **Q10** (when a provider reports 0 frames): the app's half is settled. `0xE` with 0 frames, after a pad load or a
  preset load, changes nothing and posts nothing (§1, §3). The engine's half (`fw_src_len`'s `0x10000000` sentinel
  on a freshly loaded pad) stays a USB peek.
- **Q14** (is a finished take re-opened by the loader): a pad's file is opened on a load request `FUN_0804C310`,
  which 13 sites queue (*static*, `findbl.py`). Two of them ran: the pad load's (in `FUN_080A0AC8`) and the walk's
  (`0x0809CC16`), which the boot reaches too. A take saved into a preset is re-opened at every preset load and every
  boot, and keeps its saved `0x8E`, `0x91` and `0x92` there (the walk keeps them, `0x1B` moves only Root and Beat
  Count). A browser load of it keeps `0x8E` and `0x92`, zeroes `0x91`, and then takes the file's own loop if it has
  one. The other sites (`0x0809B036`, `0x0809B0BC`, `0x0809B458`, `0x080A01B2`, `0x080A11BA`, `0x080A1210`,
  `0x080A14DC`, `0x080A15E8`, `0x080A164C`, `0x080A1F70`, and whichever of `0x080A0CE0` / `0x080A0D6C` the pad load
  did not take) and the record-over half (X1's `r2/t_len.py`) stay open.

## 8. Not run

The loader task `FUN_080741D0` itself (its frame count, data size / block align, is X3 §3's static read, done in
Python; its slot is modelled), the card task's preset read between the request and the reply (X6 §5), the walk past
the pads, the settings store's special ids, the other load-request sites, and the unit.
