"""The typed-reads tables in ghidra/stock_types.py, held to their rules without Ghidra (blackbox#t-073).

Checked, from the tables alone:
  - no field overlaps the one before it or runs past its struct, every type named exists
  - a field is named inf_<name> exactly when its proof is not a run (✓: a note's Unicorn run, or a suite of this repo)
  - every function named sits at an address some note of notes/re names, and no name is used twice
  - every signature types a named function; the decompile check only looks at typed ones
NOT run here: Ghidra. `python ghidra/stock_types.py check <project>` applies the types to a temp copy of the analysed
project and decompiles the hook sites (notes/dev-setup.md).
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("stock_types", os.path.join(HERE, "ghidra", "stock_types.py"))
st = importlib.util.module_from_spec(spec)
spec.loader.exec_module(st)

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))
    fails += 0 if ok else 1


bad = st.lint(os.path.join(HERE, "notes", "re"))
check("tables: offsets, sizes, the inf_ rule, the addresses", not bad, "; ".join(bad))

# the rule bites: a run-less field without inf_, and an address no note names, are both found
st.STRUCTS["clip_seg"][1].append((0x40, "u8", "made_up", "static"))
st.FUNCS[0x0800ABCD] = ("fw_nowhere", "no note")
bad = st.lint(os.path.join(HERE, "notes", "re"))
check("lint catches a field without a run named as if run", any("made_up" in b for b in bad), bad)
check("lint catches an address no note names", any("fw_nowhere" in b for b in bad), bad)

# the hub's own numbers: the sizes the notes give for the allocated objects
sizes = {s: v[0] for s, v in st.STRUCTS.items()}
check("allocations as the notes give them", (sizes["clip_pad"], sizes["sample_pad"], sizes["clip_seg"],
      sizes["clip_layer"], sizes["pad_cell"]) == (0xBB8, 0x5C4, 0x70, 0x410, 0x30), sizes)
check("segments and layers where a1 puts them",
      (0x30, "clip_seg[4]") in [(o, t) for o, t, _, _ in st.STRUCTS["clip_pad"][1]] and
      (0x260, "clip_layer[2]") in [(o, t) for o, t, _, _ in st.STRUCTS["clip_pad"][1]])

print(f"{'all passed' if not fails else f'{fails} failed'}")
sys.exit(1 if fails else 0)
