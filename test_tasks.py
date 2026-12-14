"""Stock 3.1.9's tasks and RTOS queues, run (blackbox#t-073 step 2, notes/re/x8-tasks-and-queues.md).

Runs stock's own CMSIS-RTOS wrappers on stock's own definitions, with only the FreeRTOS calls under them stubbed,
and checks what reaches FreeRTOS:
  - osThreadCreate 0x08087A70 on the three entries of main's table 0x080CFBB0 and on USBH_Init's 0x080EAF08: the
    entry, the name, the stack depth (the table's u16, in words), the argument, and the priority FreeRTOS gets
    (the table's osPriority + 3; osPriorityError 0x84 gives 0)
  - osMessageCreate 0x08087B80 on the SD driver's def 0x080CFC30: xQueueGenericCreate(10, 2, 0)
  - osSemaphoreCreate 0x08087AB0: count 1 is a binary semaphore, created then given once; any other count makes none
  - the SD driver's two completion callbacks 0x08045AD8 / 0x08045AEC: osMessagePut(the queue at 0x24009BF8, 2 / 1, 0)
NOT run here: main itself (it starts the hardware), the scheduler, and which task waits on what. Those are static
reads, and the note says so.
"""
import struct
import sys

from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP

from emu import Emu

STOCK = "firmware/BLACKBOX-3.1.9.bin"
e = Emu(STOCK, "out/cave.elf")                 # the elf only gives Emu its symbol table; nothing here calls the cave
fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))
    fails += 0 if ok else 1


def stack(n):
    return e.r32(e.uc.reg_read(UC_ARM_REG_SP) + 4 * n)


# FreeRTOS under the wrappers
X_TASK_CREATE, X_QUEUE_CREATE, X_QUEUE_SEND, OS_MESSAGE_PUT = 0x08088AD8, 0x080883BE, 0x08088402, 0x08087B8E
seen = []


def task_create():
    handle = 0x7A5C0000 + len(seen)
    seen.append(("task", e.arg(0), e.cstr(e.arg(1)), e.arg(2), e.arg(3), stack(0), stack(1), handle))
    e.w32(stack(1), handle)


def queue_create():
    seen.append(("queue", e.arg(0), e.arg(1), e.arg(2) & 0xFF))


e.stub(X_TASK_CREATE, task_create, value=1)                          # pdPASS
e.stub(X_QUEUE_CREATE, queue_create, value=0x7A5E0000)
e.stub(X_QUEUE_SEND, lambda: seen.append(("send", e.arg(0), e.arg(1), e.arg(2), e.arg(3))), value=1)
e.stub(OS_MESSAGE_PUT, lambda: seen.append(("put", e.arg(0), e.arg(1), e.arg(2))), value=0)

# 1. the four threads: (def, name, entry, stack words, osPriority, FreeRTOS priority)
THREADS = [
    (0x080CFBB0, "defaultTask", 0x08043DEC, 0x800, 0, 3),    # the GUI loop (x6 §2)
    (0x080CFBC4, "audioTask", 0x08043E64, 0xA00, 3, 6),      # osPriorityRealtime
    (0x080CFBD8, "pcmStreamer", 0x08043E74, 0x800, 0, 3),    # the card task (b2load.c)
    (0x080EAF08, "USBH_Thread", 0x08089B58, 0x400, 1, 4),    # osPriorityAboveNormal, made by USBH_Init
]
for d, name, entry, words, os_prio, rtos_prio in THREADS:
    seen.clear()
    arg = 0x24005A00 if name == "USBH_Thread" else 0          # USBH_Init passes its host handle; main passes 0
    e.call(0x08087A70, d, arg)
    r0 = e.uc.reg_read(UC_ARM_REG_R0)
    t = seen[0] if seen else None
    check(f"{name}: one xTaskCreate", len(seen) == 1 and t[0] == "task", seen)
    if not t:
        continue
    _, f, n, depth, a, prio, _, handle = t
    check(f"{name}: entry {entry:#010x}, name, argument", (f, n, a) == (entry | 1, name, arg), t)
    check(f"{name}: stack {words:#x} words ({words * 4} B)", depth == words and e.r32(d + 0x10) == words, hex(depth))
    check(f"{name}: osPriority {os_prio} → FreeRTOS {rtos_prio}",
          e.r32(d + 8) == os_prio and prio == rtos_prio, (e.r32(d + 8), prio))
    check(f"{name}: returns the handle", r0 == handle, (hex(r0), hex(handle)))

# the rule behind the + 3, on a def of our own: osPriorityError (0x84) gives 0, and the field is read as a halfword
fake = 0x24070000
for os_prio, want in ((0x84, 0), (-3 & 0xFFFFFFFF, 0), (2, 5), (0x10003, 6)):
    e.uc.mem_write(fake, struct.pack("<IIIII", 0x080CAD80, 0x08043DED, os_prio, 0, 0x100))
    seen.clear()
    e.call(0x08087A70, fake, 0)
    check(f"priority word {os_prio:#x} → FreeRTOS {want}", seen and seen[0][5] == want, seen)

# 2. the SD driver's message queue: osMessageQDef {10, sizeof(uint16_t)}
seen.clear()
e.call(0x08087B80, 0x080CFC30, 0)
check("SD queue def 0x080CFC30: xQueueGenericCreate(10, 2, base queue)", seen == [("queue", 10, 2, 0)], seen)

# 3. osSemaphoreCreate: binary only
e.uc.mem_write(fake, bytes(8))
seen.clear()
e.call(0x08087AB0, fake, 1)
r = e.uc.reg_read(UC_ARM_REG_R0)
check("osSemaphoreCreate(_, 1): xQueueGenericCreate(1, 0, binary semaphore), then one give",
      seen == [("queue", 1, 0, 3), ("send", 0x7A5E0000, 0, 0, 0)] and r == 0x7A5E0000, seen)
seen.clear()
e.call(0x08087AB0, fake, 2)
check("osSemaphoreCreate(_, 2): nothing made, NULL", seen == [] and e.uc.reg_read(UC_ARM_REG_R0) == 0, seen)

# 4. the SD completion callbacks post to the queue the SD driver's init (0x08045918) stored at 0x24009BF8
e.w32(0x24009BF8, 0x7A5E0010)
for cb, msg in ((0x08045AD8, 2), (0x08045AEC, 1)):
    seen.clear()
    e.call(cb)
    check(f"{cb:#010x}: osMessagePut(SD queue, {msg}, 0)", seen == [("put", 0x7A5E0010, msg, 0)], seen)

print(f"{fails} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
