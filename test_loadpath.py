"""Stock's load path under Unicorn, with the app's own code (blackbox#t-074; notes/re/x3-region-data-path.md §3).
What it found, path by path: notes/re/x9-load-and-preset-paths.md.

Runs the pad load FUN_080A0AC8 and the 0xE handler FUN_080A121C for real, on the stock image AND on ours (our two
hooks inside the load: sel_clear at 0x080A0B6C, the empty-pad defaults at 0x080A0CBA), on a pad store built by
stock's own FUN_08093F20, and asserts what each leaves on the pad and in the engine, in order, the same on both.
Real: the store's accessors, the browser's path join (FUN_0809170C: project folder + the file's name), the name copy
into the store, the full re-post FUN_08099200 and the cell finder FUN_0809A9C4. Recorded, not run: ParamPost
(FUN_0804C59C), the engine's slice clear (FUN_0804C69C), the slot close (FUN_0804C3A8), the load request (FUN_0804C310,
which writes the asset id into the pad record as the loader would), the UI posts.

Then stock's WAV header reader FUN_08076AF4 runs for real against a model of the card (f_open / f_read / f_lseek
stubbed to serve a file, as test_b2load.py's card does; the FIL's size +0x10 and position +0x38 kept current), on a
whole file and on short copies of it.

Then a preset load's own path: the card task's reply "preset loaded" reaches the app pass FUN_080A2258, which calls the
cell walk FUN_0809CB4C (at 0x080A2A92). Its part over the 16 pads runs real (stopped at 0x0809CC84, where it leaves
them), on 16 stores built as above, then the 0xE handler on a pad the walk loaded.

Then the 0x1B metadata apply FUN_0809D998, real, on a meta the real reader parsed (acid + smpl, before the audio or
after it, whole file or short copy), through a model of the loader slot as FUN_080741D0 leaves it (its slot read
FUN_08071280 and meta copy FUN_0807744C real): after a pad load (fresh) and after the preset walk (not fresh).

Then the first launch after a boot: the card's settings reply (0x080A2B62) hands the app FUN_0809E518, real, which
re-posts the settings store and calls LoadBank FUN_0809E218, real, with the saved preset's index; it runs up to the
preset request FUN_08090B78 (recorded). From there the card's part is a preset load's, and its reply reaches the same
walk (both replies call it at 0x080A2A90): the boot IS a preset load, and section 5 is its pad side.

What this is looking for is F-n's shape (blackbox#t-026): a pad that shows its file and stays silent. NOT run: the
loader task FUN_080741D0 itself (its frame count, data size / block align, is x3 section 3's static read, done here in
Python; its slot is modelled), the card task's preset read between the request and the reply (x6 section 5), the walk
past the pads (the multisample entries, FUN_0809B044), and the unit.
"""
import struct
import sys

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

from emu import RET, Emu

IMAGE = "out/solo+slice+duck+chord+cond+filter+cpu+od+comp+seqfix+fx2+munchi+master+fault+cave/BLACKBOX.bin"
STOCK = "firmware/BLACKBOX-3.1.9.bin"
APP = 0x24020088
PADS = APP + 0x1840                              # + row * 0xF0 + col * 0x30 (FUN_08098D0C)
RECS = APP + 0x8A88                              # + row * 0x78 + col * 0x18 (FUN_0809A778): +0 asset, +0xE fresh
PROJECT = 0x2401F508                             # FUN_0809170C's object: +0x394 the project folder's string
HOST = 0x2400A9C0
CELL, PATH, TYPE, ENTRIES, NAME, FOLDER = 0x24070000, 0x24074000, 0x24073100, 0x24060000, 0x24078000, 0x24079000
CELL_TAG, STORE_VT = 0x080EAF38, 0x080EEAFC      # a pad cell's tag; the store's vtable (+0 = its type byte, +8)
LOAD, FRAMES, STORE_NEW, STORE_SET = 0x080A0AC8, 0x080A121C, 0x08093F20, 0x08093ECC
ROW, COL, ASSET = 1, 2, 7
CODE = ROW << 4 | COL                            # the cell's code; the engine's pad id is ROW << 8 | COL
PAD_ID = ROW << 8 | COL
LOOP_IDS = (0x8E, 0x8F, 0x90, 0x91, 0x92)
fails = 0


def check(label, cond, detail=""):
    global fails
    print(("PASS " if cond else "FAIL ") + label + ("" if cond else f"  [{detail}]"))
    fails += not cond


def machine(image):
    m = Emu(image, "out/cave.elf")
    m.uc.mem_map(0x38800000, 0x1000)             # backup SRAM and RCC / PWR: our hook's bank lookup (sel_clear)
    m.uc.mem_map(0x58024000, 0x1000)
    m.uc.mem_map(0xC0000000, 0x100000)
    m.log, m.heap = [], [ENTRIES]

    def alloc():
        n, a = m.arg(0), m.heap[0]
        m.heap[0] += (n + 15) & ~15
        m.uc.mem_write(a, bytes(n))
        m.ret(a)

    def post():                                  # ParamPost(host, code, id, value, [sp] flag)
        value = struct.unpack("<i", struct.pack("<I", m.arg(3) & 0xFFFFFFFF))[0]
        m.log.append(("post", m.arg(1) & 0xFFFF, m.arg(2) & 0xFFFF, value, m.r32(m.uc.reg_read(UC_ARM_REG_SP))))
        m.ret(0)

    def load_req():                              # FUN_0804C310(host, code, path, [sp] 1, [sp+4] pad record)
        sp = m.uc.reg_read(UC_ARM_REG_SP)
        rec = m.r32(sp + 4) & 0xFFFFFFFF
        m.log.append(("load", m.arg(1) & 0xFFFF, m.cstr(m.arg(2)), m.r32(sp), rec))
        m.w32(rec, ASSET)
        m.ret(0)

    def rec(name):
        def f():
            m.log.append((name,) + tuple(m.arg(i) & 0xFFFFFFFF for i in range(1, 4)))
            m.ret(0)
        return f

    m.stubs[0x0804436C] = alloc
    m.stubs[0x0804C59C] = post
    m.stubs[0x0804C310] = load_req
    for a, n in ((0x0804C69C, "clear"), (0x0804C3A8, "close"), (0x080B5758, "ui"), (0x0809EAEC, "ui"),
                 (0x08090C1C, "multisample"), (0x0809DF18, "unselect"), (0x0809A538, "ui")):
        m.stubs[a] = rec(n)
    return m


def store_of():
    return PADS + ROW * 0xF0 + COL * 0x30


def fresh(m):
    return m.r8(RECS + ROW * 0x78 + COL * 0x18 + 0xE)


def entries(m):
    s = store_of()
    ent, n = m.r32(s + 4) & 0xFFFFFFFF, m.r16(s + 0xA)
    return {m.r16(ent + 8 * i): m.r32(ent + 8 * i + 4) for i in range(n)}


def pad(m, vals, type_=3):
    """A pad whose store stock's own FUN_08093F20 built (type 3), then vals set through the real setter."""
    s = store_of()
    m.heap[0] = ENTRIES
    m.uc.mem_write(s, bytes(0x30))
    m.uc.mem_write(TYPE, bytes([3]))
    m.call(STORE_NEW, s, TYPE)
    m.w32(s, STORE_VT)
    m.uc.mem_write(s + 8, bytes([type_]))
    for k, v in vals.items():
        m.call(STORE_SET, s, k, v)
    m.w32(s + 0x18, NAME)
    m.uc.mem_write(NAME, b"OLD.WAV\0")
    m.uc.mem_write(RECS, bytes(4 * 0x78))
    m.w32(PROJECT + 0x394, FOLDER)
    m.uc.mem_write(FOLDER, b"/Presets/SYNTH B\0")
    m.uc.mem_write(CELL, struct.pack("<IHH", CELL_TAG, CODE, 0))
    m.log.clear()


def load(m, file="RC000032.WAV"):
    m.uc.mem_write(PATH, file.encode() + b"\0")
    m.call(LOAD, APP, PATH, CELL, 0)
    return list(m.log)


def frames(m, n):
    m.log.clear()
    m.call(FRAMES, APP, ASSET, n & 0xFFFFFFFF, n >> 32)
    return list(m.log)


CLIP = {0x8B: 1, 0x8E: 1, 0x8F: 100, 0x90: 96000, 0x91: 24000, 0x92: 72000}
runs = {}
for name, image in (("stock", STOCK), ("ours", IMAGE)):
    m = machine(image)
    r = runs[name] = {}
    # --- 1. the pad load on a used Clip pad: Loop Forward [24000, 72000), Start 100, Length 96000
    pad(m, CLIP)
    r["load"] = load(m)
    r["after_load"] = entries(m)
    r["fresh"] = fresh(m)
    r["len20"] = (m.r32(store_of() + 0x20), m.r32(store_of() + 0x24))
    r["name"] = m.cstr(NAME)
    r["asset"] = m.r32(RECS + ROW * 0x78 + COL * 0x18)
    # --- 2. the loader's 0xE {asset, 50000 frames}: the file opened
    r["frames"] = frames(m, 50000)
    r["after_frames"] = entries(m)
    r["len20_after"] = (m.r32(store_of() + 0x20), m.r32(store_of() + 0x24))
    # --- 3. the same load, then 0xE with 0 frames: what the loader posts when the header read fails (x3 §3)
    pad(m, CLIP)
    load(m)
    r["zero"] = frames(m, 0)
    r["after_zero"] = entries(m)
    r["len20_zero"] = (m.r32(store_of() + 0x20), m.r32(store_of() + 0x24))

for name, r in runs.items():
    kinds = [x[0] for x in r["load"]]
    first = {k: kinds.index(k) for k in ("clear", "close", "load", "post") if k in kinds}
    a = r["after_load"]
    check(f"{name}: the pad load zeroes Start 0x8F, Length 0x90, Loop Start 0x91, keeps Loop End 0x92 and Loop Mode 0x8E, "
          f"Clip kept ({ {hex(k): a.get(k) for k in (0x8B,) + LOOP_IDS} })",
          (a[0x8B], a[0x8E], a[0x8F], a[0x90], a[0x91], a[0x92]) == (1, 1, 0, 0, 0, 72000))
    check(f"{name}: ... the pad record's fresh byte := 1, the store's file length +0x20 := 0, the store names the new file",
          r["fresh"] == 1 and r["len20"] == (0, 0) and r["name"] == "RC000032.WAV", (r["fresh"], r["len20"], r["name"]))
    check(f"{name}: ... in order: the engine's slice list cleared, the slot's close queued, the load request (the path made relative "
          f"to the project folder: the store's name), then the full re-post of the store",
          [k for k in ("clear", "close", "load", "post") if k in first] == ["clear", "close", "load", "post"]
          and sorted(first.values()) == [first[k] for k in ("clear", "close", "load", "post")], first)
    ld = [x for x in r["load"] if x[0] == "load"]
    check(f"{name}: ... the load request carries the pad id {PAD_ID:#x} (row << 8 | col), the path as the browser handed it, "
          f"flag 1 and the pad record, whose asset field the loader then fills ({ld[:1]})",
          len(ld) == 1 and ld[0][1:] == (PAD_ID, "RC000032.WAV", 1, RECS + ROW * 0x78 + COL * 0x18) and r["asset"] == ASSET, ld)
    posted = {x[2]: x[3] for x in r["load"] if x[0] == "post"}
    check(f"{name}: ... the re-post sends Length 0 and Loop End 72000 (a stale end) to the engine before the file is open",
          posted.get(0x90) == 0 and posted.get(0x92) == 72000, {hex(k): posted.get(k) for k in LOOP_IDS})
    f = r["after_frames"]
    check(f"{name}: 0xE with 50000 frames: Length := Loop End := 50000, Loop Start 0, Loop Mode kept, +0x20 := 50000",
          (f[0x90], f[0x92], f[0x91], f[0x8E], f[0x8B]) == (50000, 50000, 0, 1, 1) and r["len20_after"] == (50000, 0),
          ({hex(k): f.get(k) for k in LOOP_IDS}, r["len20_after"]))
    fp = [(x[2], x[3], x[4]) for x in r["frames"] if x[0] == "post"]
    check(f"{name}: ... posts 0x8F, 0x90, 0x91, 0x92 to the engine with flag 0, in that order ({fp})",
          fp[:4] == [(0x8F, 0, 0), (0x90, 50000, 0), (0x91, 0, 0), (0x92, 50000, 0)], fp)
    z = r["after_zero"]
    zp = [x for x in r["zero"] if x[0] == "post"]
    check(f"{name}: 0xE with 0 frames (a failed header read): nothing changes - Length stays 0, Loop End 72000 stale, "
          f"+0x20 0, nothing posted: a pad that names its file and has no length (F-n's shape on the app side)",
          (z[0x90], z[0x92], z[0x8F], z[0x91]) == (0, 72000, 0, 0) and r["len20_zero"] == (0, 0) and not zp,
          ({hex(k): z.get(k) for k in LOOP_IDS}, r["len20_zero"], zp[:3]))

# --- 4. the header read on the card: a whole file, and short copies of it (F-n 21/10: a copy cut short on the card)
WAVOBJ, FIL = 0x24050000, 0x24051000
F_OPEN, F_READ, F_LSEEK, F_CLOSE, READER = 0x08086534, 0x08086866, 0x08086D96, 0x08086D76, 0x08076AF4


def wavfile(frames, ch=2, bits=16, rate=48000):
    ba = ch * bits // 8
    fmt = struct.pack("<HHIIHH", 1, ch, rate, rate * ba, ba, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", frames * ba) + bytes(frames * ba)
    return b"RIFF" + struct.pack("<I", len(body)) + body


class Card:
    def __init__(self, m):
        self.m, self.data, self.pos = m, b"", 0
        m.stubs[F_OPEN], m.stubs[F_READ], m.stubs[F_LSEEK] = self.f_open, self.f_read, self.f_lseek
        m.stub(F_CLOSE, value=0)

    def sync(self):
        self.m.uc.mem_write(FIL + 0x10, struct.pack("<Q", len(self.data)))
        self.m.uc.mem_write(FIL + 0x38, struct.pack("<Q", self.pos))

    def f_open(self):
        self.pos = 0
        self.sync()
        self.m.ret(0)

    def f_read(self):
        to, n, got = self.m.arg(1), self.m.arg(2), self.m.arg(3)
        chunk = self.data[self.pos:self.pos + n]
        self.m.uc.mem_write(to, chunk)
        self.m.w32(got, len(chunk))
        self.pos += len(chunk)
        self.sync()
        self.m.ret(0)

    def f_lseek(self):                           # f_lseek(fil, offset): 64-bit, r2:r3; a file opened to read clips
        self.pos = min(self.m.arg(2) | self.m.arg(3) << 32, len(self.data))  # the pointer to its size (FatFs)
        self.sync()
        self.m.ret(0)


def header(m, card, data):
    card.data = data
    m.uc.mem_write(WAVOBJ, bytes(0x100))
    m.w32(WAVOBJ + 4, FIL)
    m.uc.mem_write(PATH, b"RC000032.WAV\0")
    m.call(READER, WAVOBJ, PATH, 0)
    ok = m.uc.reg_read(66)                       # r0
    return ok, m.r32(WAVOBJ + 8), m.r32(WAVOBJ + 0x10), m.r16(WAVOBJ + 0x24)


whole = wavfile(50000)
cuts = {"whole": whole, "40000 B of audio": whole[:0x2C + 40000], "2 B of audio": whole[:0x2C + 2]}
for name, image in (("stock", STOCK), ("ours", IMAGE)):
    m = machine(image)
    card = Card(m)
    got = {k: header(m, card, v) for k, v in cuts.items()}
    check(f"{name}: the header reader on the card: the whole file reads OK, audio from byte 0x2C, 200000 B, block align 4 "
          f"({got['whole']})", got["whole"] == (1, 0x2C, 200000, 4), got["whole"])
    check(f"{name}: ... a short copy (40000 B, then 2 B of the 200000 the header promises) reads OK too and reports the "
          f"header's 200000 B: the reader never holds the data size against the file's ({got['40000 B of audio']}, "
          f"{got['2 B of audio']})", got["40000 B of audio"] == got["2 B of audio"] == got["whole"], got)
    n = got["40000 B of audio"][2] // got["40000 B of audio"][3]
    pad(m, CLIP)
    load(m)
    frames(m, n)
    f = entries(m)
    check(f"{name}: ... so the loader's frame count is the header's {n} and the 0xE handler gives the pad Length = Loop End = "
          f"{n} where the card holds 10000 frames: the pad shows its file, plays a first chunk and then nothing, as F-n did "
          f"on 21/10", (f[0x90], f[0x92]) == (50000, 50000) and len(cuts["40000 B of audio"]) - 0x2C == 10000 * 4,
          {hex(k): f.get(k) for k in (0x90, 0x92)})

# --- 5. the preset path: the cell walk FUN_0809CB4C after the card's "preset loaded" reply, its 16 pads run real
WALK, WALK_END = 0x0809CB4C, 0x0809CC84         # WALK_END: the walk leaves the pads for the other cells
NAMED = {(0, 0): "KICK.WAV", (ROW, COL): "RC000032.WAV", (3, 3): "MULTI.WAV"}
MULTI = (3, 3)                                   # 0xEA set: a multisample pad, loaded later by FUN_0809B044
PAD_IDS = sorted(r << 8 | c for r in range(4) for c in range(4))


def bank(m):
    """The 16 pad stores as a preset load leaves them (FUN_08093F20, then the CLIP values); three pads name a file."""
    m.heap[0] = ENTRIES
    m.uc.mem_write(TYPE, bytes([3]))
    m.uc.mem_write(RECS, bytes(4 * 0x78))
    for r in range(4):
        for c in range(4):
            s = PADS + r * 0xF0 + c * 0x30
            m.uc.mem_write(s, bytes(0x30))
            m.call(STORE_NEW, s, TYPE)
            m.w32(s, STORE_VT)
            m.uc.mem_write(s + 8, bytes([3]))
            for k, v in CLIP.items():
                m.call(STORE_SET, s, k, v)
            if (r, c) == MULTI:
                m.call(STORE_SET, s, 0xEA, 1)
            m.uc.mem_write(NAME + 0x20 * (r * 4 + c), NAMED.get((r, c), "").encode() + b"\0")
            m.w32(s + 0x18, NAME + 0x20 * (r * 4 + c))
    m.w32(PROJECT + 0x394, FOLDER)
    m.uc.mem_write(FOLDER, b"/Presets/SYNTH B\0")
    m.log.clear()


def walk_machine(image):
    m = machine(image)
    m.stub(0x08043DE4, value=0)                  # the walk's log line

    def load_req():                              # as machine()'s, each record its own asset id: the 0xE finds its pad
        sp = m.uc.reg_read(UC_ARM_REG_SP)
        rec = m.r32(sp + 4) & 0xFFFFFFFF
        m.log.append(("load", m.arg(1) & 0xFFFF, m.cstr(m.arg(2)), m.r32(sp), rec))
        m.w32(rec, ASSET if rec == RECS + ROW * 0x78 + COL * 0x18 else 0x40 + (rec - RECS) // 0x18)
        m.ret(0)

    m.stubs[0x0804C310] = load_req
    m.stubs[WALK_END] = lambda: m.uc.reg_write(UC_ARM_REG_PC, RET | 1)
    return m


walks = {}
for name, image in (("stock", STOCK), ("ours", IMAGE)):
    w = walks[name] = {}
    for n in (50000, 0):
        m = walk_machine(image)
        bank(m)
        m.call(WALK, APP)
        if n:
            w["walk"], w["fresh"] = list(m.log), fresh(m)
        w[n] = frames(m, n)
        w[n, "after"] = entries(m)
        w[n, "len20"] = m.r32(store_of() + 0x20)
    for case in ("length 0", "fresh 1"):        # which of the two the 0xE handler's switch is
        m = walk_machine(image)
        bank(m)
        m.call(WALK, APP)
        if case == "length 0":
            m.call(STORE_SET, store_of(), 0x90, 0)
        else:
            m.uc.mem_write(RECS + ROW * 0x78 + COL * 0x18 + 0xE, b"\1")
        frames(m, 50000)
        w[case] = entries(m)

for name, w in walks.items():
    log = w["walk"]
    loads = [x for x in log if x[0] == "load"]
    check(f"{name}: the preset walk queues a load request for each named pad but the multisample one, flag 1, its own "
          f"record, the path as the store holds it; the empty and multisample pads get none ({[x[1:3] for x in loads]})",
          [x[1:4] for x in loads] == [(0x000, "KICK.WAV", 1), (PAD_ID, "RC000032.WAV", 1)]
          and loads[1][4] == RECS + ROW * 0x78 + COL * 0x18, loads)
    check(f"{name}: ... and re-posts all 16 pads", sorted({x[1] for x in log if x[0] == "post"}) == PAD_IDS,
          sorted({x[1] for x in log if x[0] == "post"}))
    mine = [x[0] for x in log if x[1] == PAD_ID and x[0] in ("load", "clear", "close", "post")]
    posted = {x[2]: x[3] for x in log if x[0] == "post" and x[1] == PAD_ID}
    check(f"{name}: ... on the pad, the load request, then the re-post (the store, then its slice-list clear): no slot close, "
          f"the fresh byte stays {w['fresh']}, Length not zeroed: Start 100 / Length 96000 / Loop 24000..72000 sent as the preset saved them",
          mine == ["load"] + ["post"] * (len(mine) - 2) + ["clear"] and len(mine) > 2 and w["fresh"] == 0
          and [posted.get(k) for k in LOOP_IDS[1:]] == [100, 96000, 24000, 72000], (mine[:4], w["fresh"], posted))
    f, fp = w[50000, "after"], [(x[1], x[2], x[3], x[4]) for x in w[50000] if x[0] == "post"]
    check(f"{name}: 0xE with 50000 frames on that pad (a file shorter than the saved Length): only the store's file length "
          f"+0x20 := 50000; Start, Length 96000, Loop Start, Loop End 72000 stay as saved and are posted again, flag 0: "
          f"nothing holds them to the file ({fp[:4]})",
          (f[0x8F], f[0x90], f[0x91], f[0x92]) == (100, 96000, 24000, 72000) and w[50000, "len20"] == 50000
          and fp[:4] == [(PAD_ID, 0x8F, 100, 0), (PAD_ID, 0x90, 96000, 0), (PAD_ID, 0x91, 24000, 0),
                         (PAD_ID, 0x92, 72000, 0)], (f, w[50000, "len20"], fp[:4]))
    check(f"{name}: ... the 0xE handler's switch is the store's Length, not the fresh byte: Length set to 0 after the walk, "
          f"the same 0xE gives Length := Loop End := 50000; the fresh byte set to 1 with the saved Length, nothing moves "
          f"(the pad load zeroes Length, the walk keeps it)",
          (w["length 0"][0x90], w["length 0"][0x92]) == (50000, 50000)
          and (w["fresh 1"][0x90], w["fresh 1"][0x92]) == (96000, 72000), (w["length 0"], w["fresh 1"]))
    z = w[0, "after"]
    check(f"{name}: 0xE with 0 frames (a failed header read) after a preset load: nothing posted, nothing changes, +0x20 "
          f"0: the pad keeps its file name and the saved lengths and the engine has no audio for it - F-n's shape on "
          f"the preset path", (z[0x90], z[0x92]) == (96000, 72000) and w[0, "len20"] == 0
          and not [x for x in w[0] if x[0] == "post"], (z, w[0, "len20"], w[0][:3]))

sw, ow = walks["stock"], walks["ours"]
stock_ids = set(sw[50000, "after"])
check(f"ours walks the preset's pads exactly as stock: the same load requests and order on every pad, the same posts on "
      f"stock's ids, the same 0xE outcome",
      [x for x in sw["walk"] if x[0] != "post"] == [x for x in ow["walk"] if x[0] != "post"]
      and [x for x in sw["walk"] if x[0] == "post"] == [x for x in ow["walk"] if x[0] == "post" and x[2] in stock_ids]
      and all({k: v for k, v in ow[n, "after"].items() if k in stock_ids} == sw[n, "after"]
              and ow[n, "len20"] == sw[n, "len20"] for n in (50000, 0)))


# --- 6. the 0x1B metadata apply FUN_0809D998, real, after a header read with a meta (acid looping 8 beats, root 60,
# smpl loop [10000, 29999]) on the whole file and on a short copy, with the chunks before the audio and after it. The
# loader slot is modelled as FUN_080741D0 leaves it (x3 §3): host+0x4348 the slot table, host+0x434C the asset -> slot
# map, slot+0x2C its open flag, slot+0x168 its meta object (-> the 0x23C block the real reader filled). The slot read
# FUN_08071280 and the meta copy FUN_0807744C into the app's meta object at app+0xE984 run real.
SLOTS, SRC, SRCBLK, DST = 0x2407A000, 0x2407B000, 0x2407B100, 0x2407C000
APPLY = 0x0809D998
META_IDS = (0x8B, 0x8E, 0x8F, 0x90, 0x91, 0x92, 0xD0, 0xD2)


def metawav(frames, before):
    """wavfile() with an acid chunk (looping, 8 beats, root 60) and a smpl chunk (unity 60, one loop [10000, 29999])."""
    acid = b"acid" + struct.pack("<I", 24) + struct.pack("<IHHfIHHf", 0, 60, 0x8000, 0.0, 8, 4, 4, 120.0)
    smpl = b"smpl" + struct.pack("<I", 36 + 24) + struct.pack("<9I", 0, 0, 20833, 60, 0, 0, 0, 1, 0) \
        + struct.pack("<6I", 0, 0, 10000, 29999, 0, 0)
    w = wavfile(frames)
    fmt_end, audio = 12 + 8 + 16, w[12 + 8 + 16:]
    body = w[8:fmt_end] + (acid + smpl + audio if before else audio + acid + smpl)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def read_meta(m, data):
    """The real reader with a meta object: what it parsed (meta+0x21C non-empty, beats, loop, root)."""
    card = Card(m)
    card.data = data
    m.w32(SRC, SRCBLK)
    m.uc.mem_write(SRCBLK, bytes(0x23C))
    m.uc.mem_write(WAVOBJ, bytes(0x100))
    m.w32(WAVOBJ + 4, FIL)
    m.uc.mem_write(PATH, b"RC000032.WAV\0")
    m.call(READER, WAVOBJ, PATH, SRC)
    return (m.uc.reg_read(66), m.r8(SRCBLK + 0x21C), m.r32(SRCBLK + 4), m.r32(SRCBLK + 0x20C), m.r32(SRCBLK + 0x210),
            m.r32(SRCBLK), m.r32(WAVOBJ + 0x10) // max(m.r16(WAVOBJ + 0x24), 1))


def slot(m):
    m.w32(HOST + 0x4348, SLOTS)
    m.uc.mem_write(HOST + 0x434C, b"\xff\xff" * 0x240)
    m.uc.mem_write(HOST + 0x434C + 2 * ASSET, b"\0\0")
    m.uc.mem_write(SLOTS, bytes(0x170))
    m.uc.mem_write(SLOTS + 0x2C, b"\1")
    m.w32(SLOTS + 0x168, SRC)
    m.w32(APP + 0xE984, DST)
    m.uc.mem_write(DST, bytes(0x23C))


def apply(m):
    m.log.clear()
    m.call(APPLY, APP, ASSET)
    return [x for x in m.log if x[0] == "post"], {k: v for k, v in entries(m).items() if k in META_IDS}, fresh(m)


CHUNKS = 8 + 24 + 8 + 36 + 24                  # acid + smpl, with their headers


def cut(w, where):
    """a short copy: 10000 of the 50000 frames, the chunks too when they sit after the audio"""
    return w[:len(w) - (50000 - 10000) * 4 - (CHUNKS if where == "after" else 0)]


FILES = {(where, c): metawav(50000, where == "before") if c == "whole" else cut(metawav(50000, where == "before"), where)
         for where in ("before", "after") for c in ("whole", "short")}
assert all(len(FILES[w, "short"]) == 0x2C + 40000 + (CHUNKS if w == "before" else 0) for w in ("before", "after"))
metas = {}
for name, image in (("stock", STOCK), ("ours", IMAGE)):
    mt = metas[name] = {}
    for key, data in FILES.items():
        m = machine(image)
        mt[key + ("read",)] = read_meta(m, data)
        if not mt[key + ("read",)][1]:
            continue                             # an empty meta: the loader posts no 0x1B
        slot(m)                                  # --- the pad load: fresh, then 0xE with the header's frames, then 0x1B
        pad(m, CLIP)
        load(m)
        frames(m, mt[key + ("read",)][6])
        mt[key + ("fresh",)] = apply(m)
        w = walk_machine(image)                  # --- the preset walk: not fresh, then 0xE, then 0x1B
        read_meta(w, data)
        slot(w)
        bank(w)
        w.call(WALK, APP)
        frames(w, mt[key + ("read",)][6])
        mt[key + ("walk",)] = apply(w)

for name, mt in metas.items():
    rd = {k[0:2]: v for k, v in mt.items() if k[2] == "read"}
    check(f"{name}: the header reader keeps a meta (acid 8 beats, smpl [10000, 29999], root 60) from the whole file, either "
          f"chunk order, and from a short copy whose chunks sit before the audio; a short copy whose chunks sit after "
          f"the audio reads OK with an EMPTY meta (no 0x1B follows), the header's 50000 frames all four times ({rd})",
          all(rd[k][:6] == (1, 1, 8, 10000, 29999, 60) for k in (("before", "whole"), ("before", "short"), ("after", "whole")))
          and rd["after", "short"][:2] == (1, 0) and {v[6] for v in rd.values()} == {50000}, rd)
    posts, st, fr = mt["before", "short", "fresh"]
    check(f"{name}: 0x1B after a pad load of the short copy (fresh): Clip, Loop Forward, Loop [10000, 29999] from the "
          f"file, Root 60, Beat Count 8, Length the header's 50000 where the card holds 10000 frames: the loop the pad "
          f"plays lies past the copy's last frame, silence; the fresh byte cleared ({st}, fresh {fr})",
          (st[0x8B], st[0x8E], st[0x91], st[0x92], st[0xD0], st[0xD2], st[0x90]) == (1, 1, 10000, 29999, 60, 8, 50000)
          and fr == 0, (st, fr))
    wp, ws, wf = mt["before", "short", "walk"]
    check(f"{name}: 0x1B after a preset load (not fresh): only Root 60 and Beat Count 8, posted with flag 0; Pad Mode, "
          f"Start, Length 96000 and Loop [24000, 72000) stay as the preset saved them: the file's own loop is not "
          f"applied ({[(x[2], x[3], x[4]) for x in wp]})",
          [(x[1], x[2], x[3], x[4]) for x in wp] == [(PAD_ID, 0xD0, 60, 0), (PAD_ID, 0xD2, 8, 0)]
          and (ws[0x8B], ws[0x8E], ws[0x8F], ws[0x90], ws[0x91], ws[0x92]) == (1, 1, 100, 96000, 24000, 72000), (wp, ws))



def same_on_stock_ids(a, b):
    """ours' (posts, store, fresh) against stock's: on stock's ids the same posts in the same order; the extra posts
    are our own ids (>= 0x14C), sent by the fresh path's full re-post"""
    ids = {x[2] for x in a[0]}
    return (a[0] == [x for x in b[0] if x[2] in ids] and a[1:] == b[1:]
            and all(x[2] >= 0x14C for x in b[0] if x[2] not in ids))


check("ours applies the metadata exactly as stock: the same reads; on stock's ids the same posts in the same order and "
      "the same store, fresh and after the walk; ours adds only its own ids to the fresh path's re-post",
      all(metas["ours"][k] == v if k[2] == "read" else same_on_stock_ids(v, metas["ours"][k])
          for k, v in metas["stock"].items()))

# --- 7. the first launch after a boot: the card's settings reply (0x080A2B62) hands the app FUN_0809E518, run real
# on a settings store at app+0x8C90 and the saved preset name at app+0x8CA0; it calls LoadBank FUN_0809E218, real, up
# to the preset request FUN_08090B78 (recorded: from there the card's part is a preset load's, x6 §5, and its reply
# is the one section 5's walk runs on). The engine ring FUN_08051738 is recorded, so LoadBank's engine messages show.
BOOT, REQUEST, REMEMBER, AFTER = 0x0809E518, 0x08090B78, 0x08090CBC, 0x0809E0D0
PSET = PROJECT                                   # 0x2401F508 is also the preset manager F (x6 §5)
LIST, PENDING, SETTINGS, SAVED, STRS = PSET + 0x32C, PSET + 0x390, APP + 0x8C90, APP + 0x8CA0, 0x2407D000
PRESETS = ("DRUMS A", "SYNTH B", "KEYS")


def boot(image, saved, pending="", ready=1):
    m = machine(image)
    m.stub(0x08043DE4, value=0)                  # the log line
    m.stub(0x0807125C, value=ready)              # the streamer's "free" (x6 §5: 0 = busy, LoadBank refuses)

    def engine():                                # FUN_08051738(ring, msg): msg+0 the message, +8 the id, +0xC a word
        msg = m.arg(1)
        m.log.append(("engine", m.r8(msg), m.r32(msg + 8) & 0xFFFFFFFF, m.r32(msg + 0xC) & 0xFFFFFFFF))
        m.ret(0)

    def req():
        m.log.append(("request", m.cstr(m.arg(1))))
        m.ret(1)

    m.stubs[0x08051738], m.stubs[REQUEST] = engine, req
    m.stubs[REMEMBER] = lambda: (m.log.append(("remember", m.cstr(m.arg(1)))), m.ret(0))
    m.stubs[AFTER] = lambda: (m.log.append(("after",)), m.ret(0))

    def handle(at, s, buf):                      # a string handle: at -> buf -> the chars
        m.uc.mem_write(buf, s.encode() + b"\0")
        m.w32(at, buf)

    handle(PENDING, pending, STRS)
    handle(SAVED, saved, STRS + 0x40)
    m.uc.mem_write(LIST, struct.pack("<IIIIB", len(PRESETS), len(PRESETS), 0, STRS + 0x100, 0))
    for i, n in enumerate(PRESETS):
        handle(STRS + 0x100 + 4 * i, n, STRS + 0x200 + 0x20 * i)
        m.w32(STRS + 0x100 + 4 * i, STRS + 0x200 + 0x20 * i)
    m.w32(SETTINGS + 4, ENTRIES)                 # the store FUN_080947EC walks: +4 entries {u16 id, u32 value}, +0xA count
    m.uc.mem_write(SETTINGS + 0xA, struct.pack("<H", 2))
    m.uc.mem_write(ENTRIES, struct.pack("<HHIHHI", 0x10, 0, 5, 0x20, 0, 7))
    m.w32(APP + 0x8CBC, 0x55)
    m.log.clear()
    m.call(BOOT, APP)
    return list(m.log)


CASES = {"found": ("SYNTH B",), "empty": ("",), "gone": ("GONE",), "pending": ("SYNTH B", "KEYS"),
         "busy": ("SYNTH B", "", 0)}
boots = {name: {k: boot(image, *a) for k, a in CASES.items()} for name, image in (("stock", STOCK), ("ours", IMAGE))}
for name, b in boots.items():
    f = b["found"]
    kinds = [x[0] for x in f]
    check(f"{name}: at boot the settings reply first re-posts the settings store, code 0x400, flag 0, in order "
          f"({[x for x in f if x[0] == 'post'][:2]})",
          [x[1:] for x in f if x[0] == "post"][:2] == [(0x400, 0x10, 5, 0), (0x400, 0x20, 7, 0)], f[:3])
    eng = [x for x in f if x[0] == "engine"]
    resets = [x for x in eng if x[1] == 0x40]
    check(f"{name}: ... then LoadBank with the saved name's index in the preset list (1, flag 0): the engine gets 0x36, "
          f"0x32, then a cell reset 0x40 for each of the 16 pads, then the preset request names the saved preset; "
          f"nothing remembered for settings.tml",
          [x[1] for x in eng[:2]] == [0x36, 0x32] and len(resets) == 16
          and sorted(x[2] & 0xFFFF for x in resets) == PAD_IDS and ("request", "SYNTH B") in f
          and "remember" not in kinds and kinds.index("request") > max(i for i, k in enumerate(kinds) if k == "engine"),
          (eng[:3], len(resets), [x for x in f if x[0] in ("request", "remember")]))
    check(f"{name}: ... and no pad's file is touched there: no load request, no slot close, no slice clear - the pads "
          f"load only in the walk after the card's reply, as a preset load's do (section 5)",
          not [k for k in kinds if k in ("load", "close", "clear")], [k for k in kinds if k in ("load", "close", "clear")])
    check(f"{name}: an empty saved name, or one gone from the list: LoadBank(app, 0, 1) - the first preset, "
          f"'{PRESETS[0]}', requested and remembered",
          all([x for x in b[k] if x[0] in ("request", "remember")][:1] == [("request", PRESETS[0])]
              and "remember" in [x[0] for x in b[k]] for k in ("empty", "gone")),
          {k: [x for x in b[k] if x[0] in ("request", "remember")] for k in ("empty", "gone")})
    check(f"{name}: a load already pending, or the streamer busy, at that moment: LoadBank refuses - no request, no "
          f"cell reset, the boot loads no preset at all (empty pads, not F-n's named and silent one)",
          all(not [x for x in b[k] if x[0] in ("request", "engine")] for k in ("pending", "busy")),
          {k: [x for x in b[k] if x[0] in ("request", "engine")][:3] for k in ("pending", "busy")})
check("ours boots exactly as stock: the same settings posts on stock's ids, the same engine messages, request and "
      "remember, in the same order, in every case",
      all([x for x in boots["stock"][k] if x[0] != "post"] == [x for x in boots["ours"][k] if x[0] != "post"]
          and [x for x in boots["stock"][k] if x[0] == "post"]
          == [x for x in boots["ours"][k] if x[0] == "post" and x[2] in {y[2] for y in boots["stock"][k] if y[0] == "post"}]
          for k in CASES), {k: (boots["stock"][k][:6], boots["ours"][k][:6]) for k in CASES})


s, o = runs["stock"], runs["ours"]
ids = set(s["after_load"])


def stock_part(run):
    """A run restricted to stock's own ids: our store defaults (0x14C.., 0x170.., 0x1A9..) and their re-posts left out."""
    out = {}
    for k, v in run.items():
        if isinstance(v, dict):
            out[k] = {i: x for i, x in v.items() if i in ids}
        elif isinstance(v, list):
            out[k] = [x for x in v if x[0] != "post" or x[2] in ids]
        else:
            out[k] = v
    return out


ours_only = sorted(set(o["after_load"]) - ids)
check(f"ours leaves the pad, the record and the engine exactly as stock does at every step, on every one of stock's "
      f"{len(ids)} ids, in the same order; the only difference is our {len(ours_only)} own ids in the store and the re-post "
      f"(our hooks in the load, sel_clear and the empty-pad defaults, change nothing on a Clip pad with no selection)",
      stock_part(s) == stock_part(o) and all(i >= 0x14C for i in ours_only),
      [k for k in s if stock_part(s)[k] != stock_part(o)[k]])

print(f"{fails} failed")
sys.exit(1 if fails else 0)
