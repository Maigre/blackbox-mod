"""Typed reads of the stock 3.1.9 clip player: the objects notes/re maps, as named Ghidra types, and its functions by name;
its tasks and RTOS queues (notes/re/x8).

  stock_types.py apply SRC DST [NAME]  copy the analysed project SRC/NAME to the new folder DST, then type and name it
  stock_types.py check SRC [NAME]      the same into a temp folder, then decompile the hook-site functions and look for
                                       the field names in them (the segment start H1, the segment reader H2, the re-post)
  stock_types.py lint                  the tables alone, no Ghidra: offsets, sizes, overlaps, the inf_ rule, addresses

NAME defaults to BLACKBOX-3.1.9 (ghidra/import.py's). The project is never typed in place: `apply` refuses a DST that
exists, and on dev37 SRC is /srv/dev/firmware/ghidra (notes/re/a4, "How this was checked"). The project stays out of
the fork; this script is what re-types a fresh analysis.

Every field below carries its proof. "✓ ..." = run: a note's ✓ (stock code under Unicorn), or a suite of this repo that
runs stock code over that field. Anything else is a read (static, or one decompile), and its name starts with `inf_`,
so a decompile shows which offsets were run and which were only read. Bytes no note maps stay undefined. A struct's
size is its allocation where a note gives one (pad 0xBB8, class H 0x5C4, segment 0x70, layer 0x410, cell 0x30), else
only what its last declared field needs: not a claim about the object.

Same Ghidra set-up as gq.py: GHIDRA_INSTALL_DIR, JAVA_HOME (dev37: /srv/dev/toolchains/ghidra_12.1.4_PUBLIC and
/srv/dev/toolchains/jdk-21), pyghidra in the interpreter. Not "types.py": in this folder that name would hide
Python's own `types` module from every script here (Python 3.13 imports it after the script's folder is on the path).
"""
import os
import re
import shutil
import sys
import tempfile

CAT = "/blackbox"

# struct -> (size, [(offset, type, name, proof)]). Types: u8 u16 u32 i32 i64 f32 ptr, ptr:<struct>, <struct>,
# and any of these with [n]. Sources: notes/re/<file> §section; "t<n>" = the run that note names.
STRUCTS = {
    "clip_seg": (0x70, [                    # one segment of a class-B pad: pad + 0x30 + k * 0x70, k = 0..3
        (0x00, "u8", "active", "✓ a1 §Segment"),
        (0x01, "u8", "done", "✓ a1 §Segment (set by the fade stage machine)"),
        (0x08, "i64", "pos", "✓ a1 §Segment: whole source frames, += used each block"),
        (0x10, "i64", "end", "✓ a2 h1regs.py: final at H1; 0 none, the last step len - 1"),
        (0x18, "f32", "inf_rate", "a1 §Segment: pad rate x root-note transposition, static"),
        (0x1C, "f32", "frac", "✓ a1 §Segment: the fraction the kernel carries; H2's &frac"),
        (0x20, "i32", "delay", "✓ a2 k_live.py: start delay in samples, used up before any read"),
        (0x24, "i32", "fade_in", "✓ a2 h1regs.py: 256 at H1, moved into the countdown after it"),
        (0x28, "i32", "countdown", "✓ a2 h1regs.py: samples to the fade-out (23744 / 24000)"),
        (0x2C, "i32", "inf_fade_out", "a1 §Segment: fade-out samples left (256), static"),
        (0x30, "i32", "inf_tail", "a1 §Segment: the silent tail, static"),
        (0x34, "u32", "step", "✓ a2 h1regs.py: step index j (or the slice)"),
        (0x38, "i32", "inf_note", "a1 §Segment, static"),
        (0x3C, "u8", "first", "✓ a2 h1regs.py, droplaunch.py: set after H1 on a launch until its first read"),
    ]),
    "clip_layer": (0x410, [                 # a voice of a class-B pad: pad + 0x260 + L * 0x410, L = 0..1
        (0x000, "u8", "inf_active", "a1 §Layer, static"),
        (0x004, "i32", "inf_note", "a1 §Layer, static"),
        (0x008, "u8", "inf_started", "a1 §Layer, static"),
        (0x009, "u8", "inf_ending", "a1 §Layer: no new segment will be scheduled, static"),
        (0x00C, "f32", "inf_mod_pan", "a1 §Layer: modulated, read in the segment reader, static"),
        (0x058, "f32", "inf_mod_level", "a1 §Layer, static"),
        (0x094, "f32", "inf_mod_pitch", "a1 §Layer: added to Pitch before the exp2 (H2's rate), static"),
        (0x0C8, "i32[4]", "inf_seg_idx", "a1 §Layer: segment indices, -1 none, static"),
        (0x0D8, "u32", "inf_seg_count", "a1 §Layer, static"),
        (0x0E0, "i64", "inf_started_at", "a1 §Layer: clock samples at the voice start (steal-the-older), static"),
        (0x0E8, "u32", "inf_slice", "a1 §Layer: Slicer only, the current slice, static"),
        (0x0EC, "i32", "inf_slice_window", "a1 §Layer: Slicer only, 0x200 after a no-key launch, static"),
        (0x130, "i32", "inf_stop_countdown", "a1 §Layer: quantized stop, samples, static"),
        (0x134, "u8", "inf_stop_pending", "a1 §Layer, static"),
        (0x138, "i32", "inf_env_holdoff", "a1 §Layer: = the launch delay, static"),
        (0x13C, "i32", "inf_velocity", "a1 §Layer: raw, static"),
        (0x140, "i64", "launch_tick", "✓ a1 §Layer: the tick the launch segment started on"),
        (0x148, "u8", "armed", "✓ a1 §Layer: launched while stopped, cleared by msg 0x57"),
        (0x14C, "ptr", "inf_filter", "a1 §Layer: JOEBOX filter_voice_b's object, static"),
        (0x258, "ptr", "inf_envelope", "a1 §Layer, static"),
        (0x298, "f32", "inf_attack", "a1 §Layer: Attack / 1000, meaning inferred"),
    ]),
    "clip_pad": (0xBB8, [                   # class-B 'L' (Clip / Slicer), ctor fw_clip_ctor, vtable 0x080D0890
        (0x000, "ptr", "inf_vtable", "a1 §Objects: 0x080D0890, static"),
        (0x004, "u8", "inf_class", "a1 §Objects: 0x4C 'L', static"),
        (0x008, "ptr:sample_pad", "inf_sibling", "x3 §class-H: the builder links L -> H through vtable +0x18, static"),
        (0x018, "u32", "cell", "✓ x3 t2 / test_clipwin.py: bank << 16 | row << 8 | col, shared with H"),
        (0x024, "ptr", "src", "✓ a2 h1regs.py: the sample source, H1's r0"),
        (0x028, "u8", "inf_has_voice", "a1 §Pad fields, static"),
        (0x029, "u8", "on", "✓ x3 t4 / test_clipwin.py: Clip or Slicer mode active (Pad Mode 0x8b)"),
        (0x030, "clip_seg[4]", "seg", "✓ a1 §Objects, a2: one pool of 4, shared by both layers"),
        (0x1F0, "f32", "rate", "✓ a1 recompute: source rate / 48000, no pitch term"),
        (0x1F4, "u8", "loop", "✓ a1: Loop Mode (0x8d)"),
        (0x1F5, "u8", "synced", "✓ a1: Quant and Sync both set"),
        (0x1F6, "u8", "inf_synced_was", "a1: saved before a Quant or Sync change, static"),
        (0x1F7, "u8", "inf_mono", "a1: Mono Mode / Poly Mode = Mono, static"),
        (0x1F8, "u8", "launch_mode", "✓ a1: Launch Mode + 1 (1 Trigger, 2 Gate, 3 Toggle)"),
        (0x1FC, "f32", "fps", "✓ a1 recompute, a2 recomp.py: source frames per step"),
        (0x200, "f32", "inf_fps_was", "a1: frames per step before a Quant or Sync change, static"),
        (0x204, "f32", "step_out", "✓ a1 recompute: output samples per step"),
        (0x208, "i64", "tps", "✓ a1 recompute: ticks per step = clip / n"),
        (0x210, "u32", "steps", "✓ a1 recompute: n"),
        (0x218, "i64", "quant", "✓ a1: the launch quantum, ticks (0x47, or 0xf3 on a Slicer)"),
        (0x220, "i64", "sync", "✓ a1: the sync step, ticks (Slice = 0xF0000)"),
        (0x228, "i64", "inf_sync_was", "a1: sync ticks before a Quant or Sync change, static"),
        (0x230, "i64", "wrap_grid", "✓ a1 recompute: min(quant, clip ticks)"),
        (0x238, "u32", "zero_238", "✓ a1 recompute: always 0; no load of it found"),
        (0x23C, "u32", "len", "✓ a1 recompute, a2 recomp.py: the file's length; no load of it found"),
        (0x240, "u32", "step_count", "✓ a1 recompute: n if synced, else 1"),
        (0x244, "u32", "first_step", "✓ a1 recompute: always 0"),
        (0x24C, "ptr", "slices", "✓ a1 Sync = Slice: frames, sorted, at most 128 (queue msg 0x3c)"),
        (0x250, "u32", "slice_count", "✓ a1 Sync = Slice"),
        (0x254, "u8", "slicer", "✓ a1 / test_clipwin.py: Slicer mode"),
        (0x255, "u8", "playthru", "✓ a1: PlayThru (0xf2)"),
        (0x256, "u8", "slicer_sync", "✓ a1: Slicer Sync (0xf4)"),
        (0x258, "f32", "file_bpm48", "✓ a1 t_slice.py: clip beats x 60 x 48000 / len"),
        (0x25C, "u32", "inf_midi_ch", "a1: MIDI In channel (0x6a), static"),
        (0x260, "clip_layer[2]", "layer", "✓ a1 §Objects, a2: the two voices"),
        (0xA80, "i32", "pitch", "✓ a1: Pitch (0x5c), milli-semitones"),
        (0xB78, "u8", "inf_muted", "a1: param 100 / 0x15f, static"),
        (0xB79, "u8", "inf_quantized", "a1: the factory sets 1, static"),
        (0xB7C, "u32", "root_note", "✓ a1: Root Note (0xd0), 0 = None"),
        (0xB80, "u32", "beat_count", "✓ a1: Beat Count (0xd2), 0 = Auto"),
        (0xBA1, "u8", "attack0", "✓ a1 t_attack.py: Attack (0x3c) is 0, step 0 without a fade-in"),
        (0xBA8, "i64", "clip_ticks", "✓ a1 recompute: clip ticks last resolved"),
        (0xBB0, "u8", "clip_changed", "✓ a1: then the process posts msg 0x8d to the app queue"),
    ]),
    "sample_pad": (0x5C4, [                 # class-H 'H' (Sample / Granular), the class-B pad's sibling
        (0x000, "ptr", "inf_vtable", "x3 §class-H: 0x080D06C8, static"),
        (0x004, "u8", "inf_class", "x3 §class-H: 0x48 'H', static"),
        (0x018, "u32", "cell", "✓ x3 t2: shared with the class-B pad"),
        (0x020, "ptr", "inf_sample_map", "x3 §class-H: engine + 0x2C74, its queue loop runs while set, static"),
        (0x029, "u8", "on", "✓ x3 t2: Pad Mode is Sample or Granular"),
        (0x0F8, "u32", "start", "✓ x3 t2: Start (0x8f)"),
        (0x0FC, "u32", "loop_start", "✓ x3 t2: Loop Start (0x91)"),
        (0x100, "u32", "loop_end", "✓ x3 t2: Loop End (0x92)"),
        (0x104, "u32", "length", "✓ x3 t2: Length (0x90)"),
        (0x108, "u32", "loop_mode", "✓ x3 t2: Loop Mode (0x8e): 0 None, 1 Forward, 2 Bidirect"),
        (0x589, "u8", "inf_granular", "x3 §class-H, static"),
        (0x5C0, "u32", "inf_5c0", "x3: cleared by a non-zero Length, static"),
    ]),
    "engine_msg": (0x18, [                  # a param post (ParamPost) as the pads' queue carries it, type 0x39
        (0x00, "u8", "type", "✓ a2 H4: 0x39 through the real param-set"),
        (0x04, "i32", "inf_flag", "x3 §1: ParamPost's [sp] argument, static"),
        (0x08, "u32", "cell", "✓ a2 H4: the cell code"),
        (0x0C, "u32", "id", "✓ a2 H4: the param id, low 16 bits used"),
        (0x10, "i32", "value", "✓ a2 H4"),
        (0x14, "u16", "inf_slot", "x3 §1: ParamPost's [sp+4] argument, static"),
    ]),
    "store_entry": (0x8, [                  # one setting in a cell's store
        (0x0, "u16", "id", "✓ x3 t11, test_savexml.py"),
        (0x4, "i32", "value", "✓ x3 t11, test_savexml.py"),
    ]),
    "slice_list": (0x8, [
        (0x0, "ptr", "frames", "✓ test_savexml.py: u32 frames, fw_slice_get's list"),
        (0x4, "u32", "count", "✓ test_savexml.py"),
    ]),
    "pad_cell": (0x30, [                    # the app's cell of a pad: its settings store, name and slices
        (0x04, "ptr:store_entry", "entries", "✓ x3 t11, test_savexml.py: allocated once, never moved"),
        (0x08, "u8", "type", "✓ a7 (re-run live): the cell type byte, written after the store"),
        (0x0A, "u16", "count", "✓ x3 t11, test_savexml.py"),
        (0x0C, "u16", "capacity", "✓ x3 t13: 64 in stock (JOEBOX 96)"),
        (0x18, "u8[16]", "name", "✓ test_savexml.py: a string object"),
        (0x28, "slice_list", "slices", "✓ test_savexml.py, x3 t4: re-posted after the store"),
    ]),
    "pad_row": (0xF0, [
        (0x00, "pad_cell[5]", "col", "✓ x3 t4, test_savexml.py: col < 5 (fw_cell_store); the pads are 0..3"),
    ]),
    "project": (0x3C0, [                    # the project's data block (savexml.c's d), at app + 0x1840
        (0x000, "pad_row[4]", "pad", "✓ x3 t4, test_savexml.py: row * 0xF0 + col * 0x30"),
    ]),
    "app": (0x1C00, [                       # the app object, 0x24020088
        (0x1840, "project", "project", "✓ x3 t4/t11, test_savexml.py"),
    ]),
    "knob_stepper": (0x1C, [                # knob + 0x270
        (0x00, "i64", "acc", "✓ a3 E1, E8: accumulated counts"),
        (0x08, "u32", "per_step", "✓ a3 E1: counts per step"),
        (0x0C, "u32", "index", "✓ a3 E1, test_clipwin.py"),
        (0x10, "u32", "steps", "✓ a3 E8: n = 357 for 0..25601 at 256"),
        (0x14, "u32", "inf_wrap", "a3 §Stepper, static"),
        (0x18, "i32", "start", "✓ a3 E1, test_clipwin.py: value = index + start"),
    ]),
    "knob": (0x2DC, [                       # a knob widget, vtable 0x080F0C88
        (0x014, "u32", "id", "✓ a3 E5: kept by a reset"),
        (0x030, "u8", "inf_bound", "a3 §Clip mode: read first by the binder, static"),
        (0x031, "u8", "type", "✓ a3 E1, E5"),
        (0x032, "u8", "inf_layout", "a3 §Font: 0 name + value, 1..4 the line at a corner, static"),
        (0x034, "i32", "value", "✓ a3 E1: clamped to the range"),
        (0x044, "u8[0x58]", "inf_name_label", "a3 §Font, static"),
        (0x09C, "u8[0x58]", "inf_value_label", "a3 §Font: the formatter writes it, static"),
        (0x0F4, "u8[0x58]", "inf_line_label", "a3 §Font, static"),
        (0x270, "knob_stepper", "stepper", "✓ a3 E1, E8"),
        (0x28C, "i32", "pos_step", "✓ a3 E1, E8: KNOB_STEP, samples per index (type 0xD)"),
        (0x290, "i32", "pending", "✓ a3 E1: the pending position, 0x7FFFFFFE = none"),
        (0x294, "u32[16]", "inf_accel", "a3 §Accelerator: 8 {counts, time}, static"),
        (0x2D4, "u32", "inf_accel_at", "a3 §Accelerator: the ring's write index, static"),
        (0x2D8, "u8", "frozen", "✓ a3 E5: the formatter leaves the value label alone"),
    ]),
    "engine_ctx": (0x15854, [               # engine + 0x128E0, the modules' block argument
        (0x00000, "ptr:engine", "engine", "✓ a2 §The clock in a block: [ctx] is the engine"),
        (0x15238, "u8", "app_queue", "✓ a1: msg 0x8d {cell id, clip ticks} posted here"),
        (0x15850, "u8", "inf_clip_work", "a1: the clip reader's 1024-frame fetch buffer, static"),
    ]),
    "engine": (0x28D90, [                   # the audio engine, which is also the clock
        (0x00000, "i64", "samples", "✓ a2 §The clock in a block, test_clipwin.py"),
        (0x00008, "u8[16]", "inf_tempo", "a4: the tempo state, static"),
        (0x00018, "f32", "bpm", "✓ test_clipwin.py, test_preroll.py"),
        (0x0002C, "u32", "inf_blocks", "a4: block counter, static"),
        (0x00030, "i64", "ticks", "✓ a2 §The clock in a block"),
        (0x00038, "u8", "playing", "✓ a2 §The clock in a block, test_preroll.py"),
        (0x02C74, "u8", "inf_sample_map", "x3 §class-H: the pads' sample map, static"),
        (0x0D7E0, "engine_msg[64]", "msg_ring", "✓ a2 §The clock in a block: drained at the tick's start"),
        (0x0DDE0, "u32", "msg_ring_rd", "✓ a2 §The clock in a block"),
        (0x0DDE4, "u32", "msg_ring_wr", "✓ a2 §The clock in a block"),
        (0x0FC00, "ptr", "chain", "✓ a2 §The clock in a block: the module chain's head"),
        (0x128E0, "engine_ctx", "ctx", "✓ a2 §The clock in a block"),
        (0x28D78, "i64", "pos_cache", "✓ a2 §The clock in a block: fw_position after the advance"),
        (0x28D8C, "ptr", "recorder", "✓ a2 §The clock in a block: block method at vtable +0xC"),
    ]),
    "os_thread_def": (0x14, [               # CMSIS-RTOS v1 osThreadDef_t (x8): main's table, USBH_Init's
        (0x00, "ptr", "name", "✓ test_tasks: xTaskCreate's name"),
        (0x04, "ptr", "entry", "✓ test_tasks: xTaskCreate's entry"),
        (0x08, "i32", "priority", "✓ test_tasks: osPriority, read as i16; FreeRTOS gets it + 3, 0x84 gives 0"),
        (0x0C, "u32", "inf_instances", "x8: the v1 layout; osThreadCreate never reads it"),
        (0x10, "u32", "stack_words", "✓ test_tasks: its low half is xTaskCreate's depth, in 32-bit words"),
    ]),
    "os_messageq_def": (0x8, [              # CMSIS-RTOS v1 osMessageQDef_t (x8): the SD driver's
        (0x0, "u32", "length", "✓ test_tasks: xQueueGenericCreate's length"),
        (0x4, "u32", "item_size", "✓ test_tasks: xQueueGenericCreate's item size"),
    ]),
}

# address -> (type, label, proof): stock's own constant data, typed and named in place (x8)
DATA = {
    0x080CFBB0: ("os_thread_def[3]", "fw_task_defs", "✓ test_tasks: defaultTask, audioTask, pcmStreamer"),
    0x080EAF08: ("os_thread_def", "fw_usbh_thread_def", "✓ test_tasks: USBH_Thread"),
    0x080CFC30: ("os_messageq_def", "fw_sd_queue_def", "✓ test_tasks: 10 x 2 B"),
}

# address -> (name, where the notes name it)
FUNCS = {
    # the class-B pad (a1, a2)
    0x080525F0: ("fw_graph_build", "a1 §Objects, x3 §class-H: makes both objects of every pad"),
    0x080640D0: ("fw_clip_ctor", "a1 §Objects"),
    0x08068C64: ("fw_clip_block", "a1 §Objects: vtable +0xC, then H's"),
    0x08067FA4: ("fw_block", "a1 §Objects: the class-B process (pad, ctx)"),
    0x08067648: ("fw_pad_param", "a2 H4, x3: the class-B param-set"),
    0x08064A94: ("fw_recompute", "a1 recompute"),
    0x08065550: ("fw_spawn", "a1, a2 H1: the segment start"),
    0x08065290: ("fw_seg_spawn", "a2 H1': the slice segment start"),
    0x08066454: ("fw_seg_read", "a1, README H2: the segment reader"),
    0x080662E4: ("fw_clip_read", "a1: the stock clip reader"),
    0x08066164: ("fw_seg_fade", "a1 §Segment: the fade stage machine"),
    0x080603EC: ("fw_kernel", "a1, README 2.3: the four-point kernel"),
    0x08063634: ("fw_fetch", "README 2.3: mono fetch"),
    0x08063608: ("fw_fetch2", "README 2.3: stereo fetch"),
    0x080636F0: ("fw_src_len", "README 2.3, x3"),
    0x0806375C: ("fw_prefetch", "README H1"),
    0x08063790: ("fw_src_stereo", "README 2.3"),
    0x0805F728: ("fw_exp2", "a1: the pitch's exp2"),
    # the class-H sibling (x3)
    0x08055450: ("fw_sample_ctor", "x3 §class-H"),
    0x080596B0: ("fw_sample_process", "x3 t2"),
    # the engine and its tick (a2, a4)
    0x08053164: ("fw_process", "a2 §The clock in a block: the control tick"),
    0x080696D8: ("fw_clock_advance", "a2, a4"),
    0x08069C38: ("fw_position", "a2, a4"),
    0x0804F504: ("fw_post", "a2 H5: a UI message"),
    # the app's side: cells, stores, posts (x3, x1)
    0x0809FA50: ("fw_set_param", "x3 §1: SetCellParam"),
    0x0804C59C: ("fw_eng_param", "x3 §1: ParamPost"),
    0x08099200: ("fw_cell_repost", "x3 §1: the full re-post"),
    0x0809AA94: ("fw_cell_reset", "x3 §2: the mode change"),
    0x08098D0C: ("fw_cell_store", "x1, x4: a cell ref -> its cell"),
    0x08093E9C: ("fw_setting", "README 2.3, x3: a store's value"),
    0x08093ECC: ("fw_store_set", "x1"),
    0x08093EF6: ("fw_store_add", "README D, x3"),
    0x08093E6A: ("fw_store_alloc", "x3, a7"),
    0x08093E44: ("fw_store_clear", "x3, a7"),
    0x08093F20: ("fw_cell_defaults", "x3, a7"),
    0x080A0AC8: ("fw_pad_load", "x3 t13: the pad load"),
    0x080A121C: ("fw_frame_count", "x3 t13"),
    0x0809D998: ("fw_wav_header", "x3 t13: the header reader"),
    0x08096AD8: ("fw_preset_load", "x3"),
    # knobs (a3)
    0x080B0D54: ("fw_knob_turn", "a3"),
    0x080B0B74: ("fw_stepper_add", "a3, README K"),
    0x080B0528: ("fw_knob_format", "a3, README F"),
    0x080B0728: ("fw_knob_set", "README F: set-value, every type"),
    0x080A7EE0: ("fw_bind", "a3: the view binder"),
    0x080A7FE6: ("fw_revalue", "a3"),
    0x080B0CC4: ("fw_accel_push", "a3 §Accelerator"),
    0x080B0CE0: ("fw_accel_rate", "a3 §Accelerator"),
    0x080B0404: ("fw_knob_freeze", "a3"),
    0x080B0984: ("fw_stepper_count", "a3"),
    0x080B0B08: ("fw_stepper_step", "a3"),
    0x080A52C4: ("fw_view_zoom", "a3"),
    0x080C6E8C: ("fw_wave_slices", "a3"),
    0x0808C12C: ("fw_register_num", "README R"),
    0x0808C0D8: ("fw_register_list", "README R"),
    # the tasks and their RTOS (x8)
    0x08044188: ("main", "x8 §1, x2"),
    0x08043DEC: ("fw_gui_task", "x8 §1, x6 §2: defaultTask's entry, the GUI loop"),
    0x08043E64: ("fw_audio_task", "x8 §1, x6 §2: audioTask's entry"),
    0x08043E74: ("fw_card_task", "x8 §1, x6 §2: pcmStreamer's entry"),
    0x080743B0: ("fw_card_loop", "x8 §2, x2, b2load.c: the card task's loop"),
    0x08089B58: ("USBH_Thread", "x8 §1: ST's USB host thread"),
    0x08046938: ("fw_wwdg_start", "x8 §1, x6 §7"),
    0x08087A44: ("osKernelStart", "x8 §1"),
    0x08087A70: ("osThreadCreate", "x8 §1, test_tasks"),
    0x08087AB0: ("osSemaphoreCreate", "x8 §2, test_tasks"),
    0x08087B80: ("osMessageCreate", "x8 §2, test_tasks"),
    0x08087B8E: ("osMessagePut", "x8 §2, test_tasks"),
    0x08088AD8: ("xTaskCreate", "x8 §1, test_tasks"),
    0x080883BE: ("xQueueGenericCreate", "x8 §2, test_tasks"),
    0x08088402: ("xQueueGenericSend", "x8 §2, test_tasks"),
    0x08088756: ("xQueueGenericReceive", "x8 §2, cpu.c's fw_receive"),
    0x08045AD8: ("fw_sd_post_2", "x8 §2, test_tasks: posts 2 to the SD queue"),
    0x08045AEC: ("fw_sd_post_1", "x8 §2, test_tasks: posts 1 to the SD queue"),
}

# address -> (return type or None, [(parameter index, type, name)]); the rest of the parameters stay the decompiler's
SIGS = {
    0x08065550: ("i32", [(0, "ptr:clip_pad", "pad"), (1, "ptr:clip_layer", "layer"), (2, "i32", "delay"),
                         (3, "i32", "index"), (4, "ptr:engine", "clock"), (5, "i32", "note"), (6, "i32", "first")]),
    0x08065290: (None, [(0, "ptr:clip_pad", "pad")]),
    0x08066454: (None, [(0, "ptr:clip_pad", "pad"), (1, "ptr:clip_layer", "layer"), (2, "ptr:clip_seg", "seg")]),
    0x08064A94: (None, [(0, "ptr:clip_pad", "pad"), (1, "ptr:engine", "clock")]),
    0x08067FA4: (None, [(0, "ptr:clip_pad", "pad"), (1, "ptr:engine_ctx", "ctx")]),
    0x08067648: (None, [(0, "ptr:clip_pad", "pad"), (1, "ptr:engine", "clock"), (2, "ptr:engine_msg", "msg"),
                        (3, "ptr:engine_ctx", "ctx")]),
    0x080596B0: (None, [(0, "ptr:sample_pad", "pad")]),
    0x08099200: (None, [(0, "ptr:app", "app"), (1, "i32", "row"), (2, "i32", "col")]),
    0x08098D0C: ("ptr:pad_cell", [(0, "ptr:app", "app")]),
    0x08093E9C: ("i32", [(0, "ptr:pad_cell", "store"), (1, "u32", "id")]),
    0x08093ECC: (None, [(0, "ptr:pad_cell", "store")]),
    0x08093EF6: (None, [(0, "ptr:pad_cell", "store"), (1, "u16", "id"), (2, "i32", "value")]),
    0x08093E6A: (None, [(0, "ptr:pad_cell", "store"), (1, "i32", "capacity")]),
    0x08093E44: (None, [(0, "ptr:pad_cell", "store")]),
    0x080B0D54: (None, [(0, "ptr:knob", "knob"), (1, "i32", "counts")]),
    0x080B0B74: (None, [(0, "ptr:knob_stepper", "stepper"), (1, "i32", "counts")]),
    0x080B0528: (None, [(0, "ptr:knob", "knob")]),
    0x080A7EE0: (None, [(0, "u32", "id"), (1, "i32", "value"), (2, "ptr:knob", "knob")]),
    0x08087A70: ("ptr", [(0, "ptr:os_thread_def", "def"), (1, "ptr", "arg")]),
}

# what `check` must find in each decompile once the types are on: field names, and the callees' names
CHECK = {
    0x08065550: ["pad->seg[", ".pos", ".step", "pad->fps", "pad->src", "fw_prefetch"],   # H1, the segment start
    0x08066454: ["seg->frac", "seg->pos", "layer->", "fw_clip_read"],                    # H2, the segment reader
    0x08099200: ["fw_cell_store", "->slices", "fw_eng_param"],                           # the full re-post
    0x08087A70: ["def->entry", "def->name", "def->priority", "def->stack_words", "xTaskCreate"],  # x8 §1
}

PRIM = {"u8": 1, "u16": 2, "u32": 4, "i32": 4, "i64": 8, "f32": 4, "ptr": 4}


def split(t):
    m = re.fullmatch(r"([\w:]+)(?:\[(\w+)\])?", t)
    return m.group(1), int(m.group(2), 0) if m.group(2) else None


def size_of(t):
    base, n = split(t)
    one = 4 if base.startswith("ptr") else PRIM.get(base) or STRUCTS[base][0]
    return one * (n or 1)


def lint(notes_dir):
    """The tables' own rules: what `check` cannot see. Returns the problems found."""
    bad = []
    for s, (size, fields) in STRUCTS.items():
        end = 0
        for off, t, name, proof in sorted(fields):
            base, _ = split(t)
            for ref in ([base[4:]] if base.startswith("ptr:") else [] if base in PRIM else [base]):
                if ref not in STRUCTS:
                    bad.append(f"{s}.{name}: unknown type {ref}")
            if off < end:
                bad.append(f"{s}.{name} at {off:#x} overlaps the field before (ends {end:#x})")
            end = off + size_of(t)
            if end > size:
                bad.append(f"{s}.{name} ends at {end:#x}, past the struct's {size:#x}")
            if proof.startswith("✓") == name.startswith("inf_"):
                bad.append(f"{s}.{name}: a field without a run is inf_, one with a run is not ({proof!r})")
        names = [f[2] for f in fields]
        if len(set(names)) != len(names):
            bad.append(f"{s}: a name used twice")
    notes = "".join(open(os.path.join(notes_dir, f)).read() for f in sorted(os.listdir(notes_dir)) if f.endswith(".md"))
    names = [n for n, _ in FUNCS.values()]
    if len(set(names)) != len(names):
        bad.append("FUNCS: a name used twice")
    for a, (name, _) in FUNCS.items():
        if f"{a:08x}" not in notes.lower():
            bad.append(f"{name}: {a:#010x} is in no note of notes/re")
    for a, (ret, params) in SIGS.items():
        if a not in FUNCS:
            bad.append(f"SIGS {a:#010x}: not in FUNCS")
        for _, t, _ in params + ([(0, ret, "")] if ret else []):
            base, _ = split(t)
            if base.startswith("ptr:") and base[4:] not in STRUCTS:
                bad.append(f"SIGS {a:#010x}: unknown type {base}")
    labels = [n for _, n, _ in DATA.values()]
    if len(set(labels)) != len(labels) or set(labels) & set(names):
        bad.append("DATA: a label used twice, or also a function's name")
    for a, (t, name, proof) in DATA.items():
        if split(t)[0] not in STRUCTS:
            bad.append(f"DATA {name}: unknown type {t}")
        if f"{a:08x}" not in notes.lower():
            bad.append(f"DATA {name}: {a:#010x} is in no note of notes/re")
        if not proof.startswith("✓"):
            bad.append(f"DATA {name}: placed without a run")
    if not set(CHECK) <= set(SIGS):
        bad.append("CHECK names a function SIGS does not type")
    return bad


def ghidra():
    import pyghidra
    os.environ.setdefault("JAVA_HOME", "/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home")
    pyghidra.start(install_dir=os.environ.get("GHIDRA_INSTALL_DIR", "/opt/homebrew/Cellar/ghidra/12.1.4/libexec"))


def apply(program):
    """Declare the types, name the functions, place the data, type the signatures. Returns the problems found."""
    from ghidra.program.model.data import (ArrayDataType, ByteDataType, CategoryPath, DataTypeConflictHandler,
                                           FloatDataType, IntegerDataType, LongLongDataType, PointerDataType,
                                           StructureDataType, UnsignedIntegerDataType, UnsignedShortDataType)
    from ghidra.program.model.symbol import SourceType
    from ghidra.program.flatapi import FlatProgramAPI
    from ghidra.app.decompiler import DecompInterface
    from ghidra.program.model.pcode import HighFunctionDBUtil
    from ghidra.util.task import TaskMonitor

    dtm = program.getDataTypeManager()
    cat = CategoryPath(CAT)
    user = SourceType.USER_DEFINED
    prim = {"u8": ByteDataType.dataType, "u16": UnsignedShortDataType.dataType, "u32": UnsignedIntegerDataType.dataType,
            "i32": IntegerDataType.dataType, "i64": LongLongDataType.dataType, "f32": FloatDataType.dataType}
    bad = []
    tx = program.startTransaction("blackbox types")
    try:
        made = {}
        for s, (size, _) in STRUCTS.items():           # shells first: the structs point at each other
            made[s] = dtm.addDataType(StructureDataType(cat, s, size), DataTypeConflictHandler.REPLACE_HANDLER)

        def dt(t):
            base, n = split(t)
            one = (PointerDataType(made[base[4:]]) if base.startswith("ptr:") else PointerDataType()
                   if base == "ptr" else prim.get(base) or made[base])
            return ArrayDataType(one, n, one.getLength()) if n else one

        for s in order():                               # an embedded struct is filled before its host
            size, fields = STRUCTS[s]
            st = made[s]
            for off, t, name, proof in fields:
                d = dt(t)
                st.replaceAtOffset(off, d, d.getLength(), name, proof)
            if st.getLength() != size:
                bad.append(f"{s}: {st.getLength():#x} bytes, not {size:#x}")

        fm = program.getFunctionManager()
        space = program.getAddressFactory().getDefaultAddressSpace()
        api = FlatProgramAPI(program)
        for a, (name, _) in FUNCS.items():
            at = space.getAddress(a)
            f = fm.getFunctionAt(at)
            if f is None and fm.getFunctionContaining(at) is None:
                # the auto-analysis never reached it (a handler called through a table: 0x080A121C), but the notes
                # call it as a function: start one there
                api.disassemble(at)
                f = api.createFunction(at, name)
            if f is None:
                bad.append(f"{name}: {a:#010x} is inside {fm.getFunctionContaining(at).getName()}, not a start")
                continue
            f.setName(name, user)

        listing, symbols = program.getListing(), program.getSymbolTable()
        for a, (t, name, _) in DATA.items():
            at, d = space.getAddress(a), dt(t)
            listing.clearCodeUnits(at, at.add(d.getLength() - 1), False)
            listing.createData(at, d)
            symbols.createLabel(at, name, user)

        dec = DecompInterface()
        dec.openProgram(program)
        for a, (ret, params) in SIGS.items():
            f = fm.getFunctionAt(space.getAddress(a))
            if f is None:
                continue
            r = dec.decompileFunction(f, 120, TaskMonitor.DUMMY)
            if not r.decompileCompleted():
                bad.append(f"{f.getName()}: {r.getErrorMessage()}")
                continue
            commit_params(HighFunctionDBUtil, r.getHighFunction(), user)
            ps = f.getParameters()
            for i, t, name in params:
                if i >= len(ps):
                    bad.append(f"{f.getName()}: the decompiler sees {len(ps)} parameters, the notes {i + 1}+")
                    break
                ps[i].setDataType(dt(t), user)
                ps[i].setName(name, user)
            if ret:
                f.setReturnType(dt(ret), user)
        dec.dispose()
    finally:
        program.endTransaction(tx, True)
    return bad


def commit_params(util, high, source):
    try:                                                # Ghidra 11+: (high, use types, return option, source)
        from ghidra.program.model.pcode.HighFunctionDBUtil import ReturnCommitOption
        util.commitParamsToDatabase(high, True, ReturnCommitOption.COMMIT, source)
    except ImportError:
        util.commitParamsToDatabase(high, True, source)


def order():
    """Structs with every struct they embed before them (pointers need only the shell)."""
    done, out = set(), []

    def visit(s):
        if s in done:
            return
        done.add(s)
        for _, t, _, _ in STRUCTS[s][1]:
            base, _ = split(t)
            if base in STRUCTS:
                visit(base)
        out.append(s)

    for s in STRUCTS:
        visit(s)
    return out


def copy_project(src, dst, name):
    os.makedirs(dst)
    for ext in (".gpr", ".rep"):
        p = os.path.join(src, name + ext)
        (shutil.copytree if ext == ".rep" else shutil.copy2)(p, os.path.join(dst, name + ext))


def open_typed(src, dst, name):
    from ghidra.base.project import GhidraProject
    copy_project(src, dst, name)
    project = GhidraProject.openProject(dst, name, False)
    program = project.openProgram("/", name, False)
    return project, program, apply(program)


def run_check(program):
    from ghidra.app.decompiler import DecompInterface
    from ghidra.util.task import TaskMonitor
    fm = program.getFunctionManager()
    space = program.getAddressFactory().getDefaultAddressSpace()
    dec = DecompInterface()
    dec.openProgram(program)
    bad = []
    for a, want in CHECK.items():
        f = fm.getFunctionAt(space.getAddress(a))
        r = dec.decompileFunction(f, 120, TaskMonitor.DUMMY)
        c = r.getDecompiledFunction().getC() if r.decompileCompleted() else ""
        miss = [w for w in want if w not in c]
        print(("PASS " if not miss else "FAIL ") + f"{f.getName()} ({a:#010x}): " +
              (", ".join(want) if not miss else "missing " + ", ".join(miss)))
        if miss and os.environ.get("TYPES_SHOW"):
            print(c)
        bad += [f"{f.getName()}: {w}" for w in miss]
    dec.dispose()
    return bad


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "lint":
        bad = lint(os.path.join(os.path.dirname(here), "notes", "re"))
    elif cmd == "apply" and len(argv) in (4, 5):
        src, dst = os.path.abspath(argv[2]), os.path.abspath(argv[3])
        name = argv[4] if len(argv) == 5 else "BLACKBOX-3.1.9"
        if os.path.exists(dst):
            sys.exit(f"{dst} exists: apply writes a new copy, never into a project")
        ghidra()
        project, program, bad = open_typed(src, dst, name)
        project.save(program)
        project.close()
        print(f"typed copy: {os.path.join(dst, name)}.gpr")
    elif cmd == "check" and len(argv) in (3, 4):
        src = os.path.abspath(argv[2])
        name = argv[3] if len(argv) == 4 else "BLACKBOX-3.1.9"
        ghidra()
        tmp = tempfile.mkdtemp(prefix="bbtypes-")
        try:
            project, program, bad = open_typed(src, os.path.join(tmp, "p"), name)
            bad += run_check(program)
            project.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        sys.exit(__doc__)
    for b in bad:
        print("FAIL " + b)
    print(f"{cmd}: {'ok' if not bad else f'{len(bad)} problem(s)'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
