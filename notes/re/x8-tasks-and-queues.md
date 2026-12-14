# X8 — The tasks and the queues (RE Q17)

blackbox#t-073 step 2. Q17 asked for the task priorities behind the store race (X3 §A: « that the audio task can
preempt the app task mid-update is *inferred*: task priorities were not read »). This note reads the thread creates
in `main`, runs stock's own CMSIS-RTOS wrappers over stock's own definitions (`test_tasks.py`), and lists the RTOS
queues stock makes and who waits on them. ✓ = run by `test_tasks.py`; *static* = read, not run.

## 1. The tasks

`main` (`0x08044188`) ends by copying each entry of the table `0x080CFBB0` to its stack and calling
`osThreadCreate(def, 0)` (`0x08087A70`; calls at `0x080442AC`, `0x080442D0`, `0x080442F4`), storing the handles at
`0x24002E78`, `0x24002E74`, `0x24002E70` (*static*). Then it starts the window watchdog (`0x08046938`, its stamp
block `0x2400A584`), turns on the divide-by-zero trap and the fault handlers (SCB CCR, SHCSR) and calls
`osKernelStart` (`0x08087A44`), which does not return. A fourth thread is made later by ST's USB host stack:
`USBH_Init` calls `osThreadCreate` (`0x08089478`) on `0x080EAF08` with its host handle, after an `osMessageCreate`
(`0x08089454`) for that thread's event queue (handles at host `+0x59C` / `+0x5A0`, *static*).

| task | entry | osPriority | FreeRTOS priority | stack | runs |
|---|---|---|---|---|---|
| `defaultTask` | `0x08043DEC` | 0 Normal | 3 | 0x800 words, 8 KB | the GUI loop and the app pass (X6 §2) |
| `audioTask` | `0x08043E64` | 3 Realtime | **6** | 0xA00 words, 10 KB | the audio block, the engine and every pad |
| `pcmStreamer` | `0x08043E74` | 0 Normal | 3 | 0x800 words, 8 KB | every card access, the preset load (X2, `b2load.c`) |
| `USBH_Thread` | `0x08089B58` | 1 AboveNormal | 4 | 0x400 words, 4 KB | ST's USB host state machine |

All ✓ (`test_tasks.py`). `osThreadCreate` reads the priority as a signed halfword and passes `xTaskCreate`
(`0x08088AD8`) `priority + 3`
(`osPriorityIdle` −3 → 0), except `osPriorityError` 0x84 → 0; it passes the u16 at `+0x10` as the stack depth, which
FreeRTOS counts in 32-bit words. The three app stacks and the USB one (30 KB) come out of the FreeRTOS heap
(`ucHeap`, 0x9000 B, X2), which is consistent with words and not with bytes. `xTaskCreate` has one other caller,
`0x08088CA0` (*inferred*: the scheduler's idle task); no timer task was found.

## 2. The queues

Stock makes five RTOS queues. None of them carries anything between the GUI and the audio task.

| queue | made at | size | posted by | waited on by |
|---|---|---|---|---|
| two binary semaphores | `0x08041A24` / `0x08041A32` (`osSemaphoreCreate(_, 1)` → display object `+0x110` / `+0x114`) | binary, given once at birth ✓ | one is the frame's: the LTDC interrupt gives it (A3); the other not traced | `defaultTask`, once per frame (`0x08041B70`, X6 §2) |
| SD completions | `0x08045918` (`osMessageCreate` `0x08087B80`, def `0x080CFC30`) → `0x24009BF8` | 10 × 2 B ✓ | `0x08045AD8` posts 2, `0x08045AEC` posts 1 (`osMessagePut` `0x08087B8E`) ✓ (ST's `sd_diskio` numbering: 2 write done, 1 read done, *static*) | whichever task reads the card: only `pcmStreamer` (`b2load.c`) |
| card requests | `0x08070C16`, in `0x08070BF4` → sample system `+0x47D0` | 128 × 4 B (*static*) | the file commands (X6) | `pcmStreamer`'s loop `0x080743B0`, **polled** with timeout 0 (`0x080743E8`) |
| object `0x24001F90`'s | `0x08041456`, called from `0x080410B4` → `+0x14` | 8 × 4 B (*static*) | not traced | `0x080414E4`, with a 2 000-tick timeout. The object is not identified |
| USB host events | `0x08089454` | not read | ST's host stack | `USBH_Thread` |

`osSemaphoreCreate` (`0x08087AB0`) makes binary semaphores only: count 1 → `xQueueGenericCreate(1, 0, 3)`
(`0x080883BE`) then one give (`xQueueGenericSend`, `0x08088402`); any other count returns NULL ✓. The receive under
all of them is `0x08088756` (`xQueueGenericReceive`, the fork's `fw_receive` in `cpu.c`).

**The GUI and the audio task meet on memory, not on RTOS queues** (from X1, X3, X6, A6, all executed there): the app
→ engine ring at engine `+0xD7E0` (indices `+0xDDE0` / `+0xDDE4`), drained at the top of each audio tick; the engine
→ app message ring `ctx + 0x15238` (`0x8d`); the panel object's two button rings (X6 §2); and the pad stores the
app writes and the pads read (X3 §A). No lock guards any of them.

## 3. What this settles: Q17

The audio task runs at FreeRTOS priority 6, above the GUI (3), the card task (3) and the USB thread (4) ✓. FreeRTOS
runs the highest-priority ready task, so the audio block can start while the GUI's app pass or the card task's
preset load is half-way through a store update (X3 t11: the defaults' 59 adds; LpStr and LpEnd as two writes). The
reverse cannot happen: neither of them runs while the audio block does. That makes the race one-directional, and
the rule X3 already draws holds: **the audio side validates what it reads and keeps the last good pair; the app side
needs no guard against the audio task.** The GUI and the card task share priority 3, so they time-slice (a preset
load can interleave with an app pass). `USBH_Thread` preempts both.

Not run: the preemption itself (no scheduler under Unicorn: X5 §3) and `configUSE_PREEMPTION` (not read). The
priorities are run facts; that the scheduler acts on them is FreeRTOS's documented behaviour.

## How this was checked

- `test_tasks.py` (29 checks, in `check.sh`): stock's `osThreadCreate` on the four definitions with `xTaskCreate`
  stubbed (the name, entry, depth, argument and priority that reach FreeRTOS, and the returned handle); the priority
  rule on four defs of our own (0x84, −3, 2, 0x10003); `osMessageCreate` on `0x080CFC30`; `osSemaphoreCreate` with
  count 1 and 2; both SD callbacks over a stand-in queue handle.
- Static (capstone and the 3.1.9 Ghidra project, a temp copy): `main`'s decompile and literal pool, the `bl` callers
  of `xTaskCreate`, `osThreadCreate`, `osSemaphoreCreate`, `osMessageCreate`, `xQueueGenericCreate` and
  `xQueueGenericReceive` (`findbl.py`), each call site's arguments.
- `ghidra/stock_types.py` places `os_thread_def[3]` at `0x080CFBB0`, `os_thread_def` at `0x080EAF08` and
  `os_messageq_def` at `0x080CFC30`, names the functions above, and its `check` decompiles `osThreadCreate`.
