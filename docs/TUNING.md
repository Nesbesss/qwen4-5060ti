# What was tuned, and what was measured

Everything here was measured on one machine: RTX 5060 Ti 16 GB (PCIe 4.0 x8), Ryzen 5 5600, 32 GB DDR4,
NVMe SSD, Ubuntu with a GNOME desktop on the same card. Basalt 0.7.0, the official `Qwen4-35B-A3B-NVFP4` pack.
Speeds are medians of five runs; run-to-run noise with a desktop in use is about ±5%.

## The command the kit runs

```
basalt serve Qwen4-35B-A3B-NVFP4.basalt --max-context 262144 --kv int8 --max-running 1 --vision dynamic
    --vram-reserve-mib 2000 --checkpoint-pool-mib 512 --pool-workers 4 --prefill-cpu-share 0.45
    --adapt-every 8 --conversation-cache-mib 1024 --prompt-cache-root 1024
    --expert-profile-save profiles/learned.prof  --mmap-experts          (lean)
                                                 --resident-budget-gib 9.5   (max)
```

**On Windows** (Basalt's Windows build), use the same line without `--mmap-experts`: there the mapped model counts
as the engine's own memory, which grows as the model is read until the RAM guard stops requests. See
`windows/start-qwen4.bat`. Untested by us.

## Why each setting

The model has 10,240 experts; about 4,700 of them fit on a 16 GB card next to a desktop. The rest are computed
on the CPU when a token needs them, and that is what the GPU ends up waiting for. Most settings below are about
keeping the right experts on the card and making the misses cheap.

| Setting | Why |
|---|---|
| `--adapt-every 8` | The engine keeps moving experts between the card and RAM to follow the text. The default does this at every decode step. Every 8th step measured about 8% faster and raised cache hits from 94% to 96%. It is also what makes lean mode keep up with max mode. The single biggest gain found. |
| `--mmap-experts` (lean) | Experts the card does not hold are read through the file cache instead of being copied into locked RAM. Locked RAM drops from about 20 GiB (engine default) to about 5 GiB; the file cache is given back to other programs on demand. |
| `--resident-budget-gib 9.5` (max) | Every off-card expert locked in RAM, which lets the engine send misses to the GPU over PCIe as well. A few percent faster on warm content, about 13% on agent work. Budgets between 2.5 and 8 GiB were slower than lean mode, so there are only these two modes. |
| `--vram-reserve-mib 2000` | Video memory left for the desktop. The engine default (700) is too little when a desktop shares the card. |
| `--kv int8` | 8-bit conversation memory: half the video memory of the default, no measurable quality change. |
| `--max-running 1` | One request at a time, so no video memory is set aside for extra slots. |
| `--conversation-cache-mib 1024`, `--prompt-cache-root 1024` | A new agent session reuses its system prompt instead of reading it again (a 5.8K-token prompt: 0.06 s instead of 2.3 s). |
| `--expert-profile-save` | Starts from an expert ranking learned from earlier use and keeps learning. The first code reply after a start went from 131 to about 153 tok/s. The kit ships a starting ranking learned on this card. |
| `--pool-workers 4`, `--prefill-cpu-share 0.45` | What Basalt's own probe measured as best on a 6-core Ryzen 5 5600. Computing an expert on the CPU is limited by RAM speed, so more workers did not help. |
| `--checkpoint-pool-mib 512` | Seven conversation checkpoints instead of fourteen: about 0.5 GiB less locked RAM. |

## Results

Warm benchmark (the same prompt repeated; medians of runs 2 to 5), tokens per second:

| Mode | RAM locked | Code | Reasoning | Chat |
|---|---|---|---|---|
| engine defaults (reserve 2000) | about 20 GiB | 193 | 293 to 314 | 128 to 139 |
| lean, reshuffle every step | 5 GiB | 168 | 232 | 123 |
| **lean (kit default)** | **4.3 to 4.8 GiB** | **204** | **291** | **128** |
| **max** | **14 GiB** | **217** | **301** | **139** |

Real agent work (a fixed set of pi tasks: new chats, reasoning, a tool task with a follow-up, long code; each
call first-time content): about 158 tok/s overall in lean mode and 178 in max mode, with about 87% cache hits.
Single calls ranged from 116 to 228 tok/s.

Long conversations get slower because conversation memory takes over expert slots on the card:

| Conversation length | Reading it cold | Reply speed |
|---|---|---|
| 120K tokens | 23 s | 100 to 164 tok/s |
| 300K tokens (needs `CONTEXT=524288`) | 60 s | about 96 tok/s |
| 450K tokens (needs `CONTEXT=524288`) | 110 s | about 68 tok/s |

Quality against the full-precision model (Basalt's quality suite, 82 conversations, 44,413 positions):
94.3% top-1 agreement, KLD 0.062. Lean and max mode score the same (94.35% and 94.39%).

## Tried, without gain

- Reshuffle every 1, 2 or 4 steps (slower on agent work), every 16 or 32 (same as 8, slower to adapt).
- Bigger or smaller swap batches (`--adapt-swaps`), a longer routing memory (`--adapt-decay 0.95`).
- `--adapt-swaps 0`: cache hits fall to 42%.
- 5 or 6 pool workers.
- The n-gram table in RAM (`--ple-io ram`) or a larger row cache: the SSD reads are not the bottleneck.
- The other drafter (`--drafter mtp`): much slower than the default block drafter.
- `--short-read`, `--prefill` chunk size, a second slot (`--max-running 2`).
- `--relaxed-drafting`, `--route-tail-skip`, `--route-prior`: the engine flags these as lossy; not used.

## Where the limit is

On this card decoding is bound by the GPU: about half of each decode step is spent outside the model layers
(drafter, output head, bookkeeping), and about 12% waits on experts computed by the CPU. The only spare video
memory is what the desktop holds, so freeing it before a start is the remaining lever.

## Measuring your own machine

`./qwen4 bench` runs the warm benchmark (code, reasoning, chat, prompt reading). The monitor page shows cache
hits and drafts kept per request, which tell you why a request was fast or slow.
