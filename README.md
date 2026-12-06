# Qwen4-35B-A3B on an RTX 5060 Ti 16 GB

A ready-made local setup for running **Qwen4-35B-A3B** fast on one **RTX 5060 Ti 16 GB** with **32 GB of RAM**.
One install command, one start command, and you have an OpenAI-compatible endpoint on your own machine that
any client can use. Setup scripts for two coding agents (pi and DeepSeek Harness) and a live monitor page are included.

It uses the [Basalt](https://github.com/jesdga95/basalt) engine and its official NVFP4 model pack, with settings
tuned and measured on this exact hardware.

![The monitor page](docs/monitor.png)

## What to expect

Measured on an RTX 5060 Ti 16 GB, Ryzen 5 5600, 32 GB DDR4, Ubuntu with the desktop running on the same card:

| | `lean` mode (default) | `max` mode |
|---|---|---|
| RAM locked by the model | about 5 GiB | about 14 GiB |
| RAM left for other programs | about 19 GiB | about 10 GiB |
| Reasoning, warm | about 290 tok/s | about 300 tok/s |
| Code, warm | about 205 tok/s | about 215 tok/s |
| Plain chat, warm | about 130 tok/s | about 139 tok/s |
| Real agent tasks (short, varied calls) | about 158 tok/s | about 178 tok/s |
| Prompt reading | about 4,800 tok/s | about 5,600 tok/s |

"Warm" means repeated, similar content. Real agent work is slower than the warm numbers because every call is
new content; the agent row is the honest everyday figure. Free-form chat stays near 130 tok/s whatever the
settings: on this card it is limited by the GPU.

Quality: the pack agrees with the full-precision model on 94.3% of next-token choices (Basalt's quality suite,
44,413 positions). That is the same, within the error bar, as Unsloth's UD-IQ4_XS GGUF (94.6%).

## Requirements

- An **RTX 50-series** card. Tuned for the 5060 Ti 16 GB; other 16 GB 50-series cards work and are faster.
- **32 GB of RAM** and about **40 GB of free disk**, on an SSD.
- **Linux x86-64** with glibc 2.38 or newer (Ubuntu 24.04+), Python 3.12+, `curl`.
- **NVIDIA driver 580.95.05 or newer** (615.x older than 615.71.09 is broken: replies loop).

No sudo is needed. CUDA does not have to be installed: the installer gets NVIDIA's runtime libraries from their
official Python wheels.

**Native Linux only.** Everything here was built and measured on Linux running directly on the machine.

- **WSL2** can run it, but Windows gives WSL only half of your RAM by default, which is too little. Put
  `memory=28GB` under `[wsl2]` in `%UserProfile%\.wslconfig`, run `wsl --shutdown`, and check `free -g` inside
  WSL before installing. Expect lower speed than the table.
- **Windows without WSL:** the scripts here are for Linux, but the settings work with Basalt's Windows build
  with one change: **leave out `--mmap-experts`**. On Windows that mode makes the engine's memory grow as it
  reads the model, until its RAM guard stops requests with `RAM critical`. Without the flag the engine copies
  the experts that do not fit on the card into RAM once, at start, so close memory-heavy programs first.
  [`windows/start-qwen4.bat`](windows/start-qwen4.bat) is a start script with that change. Nobody behind this
  kit has a Windows machine, so it is untested; if you already have a working start command, just delete
  `--mmap-experts` from it.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/Nesbesss/qwen4-5060ti/main/install.sh | bash
```

or, to look before you run:

```sh
git clone https://github.com/Nesbesss/qwen4-5060ti qwen4-5060ti && cd qwen4-5060ti
./install.sh
```

The installer checks the machine, then downloads the engine (116 MB), the CUDA runtime (450 MB) and the model
(34 GB, resumable, checksum-verified). Everything lands inside the kit folder (`~/qwen4-5060ti` with the one-liner).

Options: `--with-pi` and `--with-dsh` also set up a coding agent, `--no-model` skips the big download,
`--pack FILE` uses a `Qwen4-35B-A3B-NVFP4.basalt` you already have.

## Run

```sh
./qwen4 start        # start the server (about 40 seconds)
./qwen4 status       # running? speed, memory
./qwen4 stop
```

Your endpoint:

| | |
|---|---|
| OpenAI-compatible | `http://127.0.0.1:8080/v1` |
| Anthropic-style | `http://127.0.0.1:8080/v1/messages` |
| API key | any value (none is checked) |
| Model name | any value (one model is served) |
| Context window | 262,144 tokens |

```sh
curl http://127.0.0.1:8080/v1/chat/completions -H "Content-Type: application/json" \
  -d '{"model":"qwen4","messages":[{"role":"user","content":"Say hello in five words."}]}'
```

Point any OpenAI-compatible client at that base URL. Thinking is controlled per request with
`"chat_template_kwargs": {"enable_thinking": false}` or `"reasoning_effort": "low" | "high" | "xhigh"`.
Images work as normal OpenAI image parts.

Other commands: `./qwen4 restart [lean|max]`, `./qwen4 endpoint`, `./qwen4 logs`, `./qwen4 bench`,
`./qwen4 monitor [stop]`.

## Coding agents

Both scripts install the agent if it is missing (and a user-level Node.js if you have none), then add the local
model to its settings. Existing settings are kept.

**pi** ([earendil-works/pi](https://github.com/earendil-works/pi)), a terminal coding agent:

```sh
./harness/pi/setup.sh
cd ~/your-project && pi
```

**DeepSeek Harness** (`dsh`), with a browser UI:

```sh
./harness/dsh/setup.sh
cd ~/your-project && dsh web        # then open http://127.0.0.1:3080
```

Both agents run shell commands and edit files in the folder you start them in. pi does so without asking.
The same raw speed comes out of both; pi finishes tasks sooner because its system prompt is about 1,450 tokens
against about 5,800 for the harness.

## Monitor

`http://127.0.0.1:8090` starts with the server: what the model is doing right now, generation speed, context
window in use, RAM and video memory split by who holds them, temperatures, and a table of recent requests.
It only reads; it follows your light or dark system theme.

## Settings

Edit `config.env`, then `./qwen4 restart`.

| Setting | Default | What it does |
|---|---|---|
| `MODE` | `lean` | `lean`: about 5 GiB of RAM locked. `max`: about 14 GiB locked, roughly 3 to 13% faster. |
| `CONTEXT` | `262144` | Context window. Costs nothing while chats are short; long chats slow down (100 to 160 tok/s at 120K tokens). |
| `VRAM_RESERVE_MIB` | `2000` | Video memory left free for the desktop. On a headless machine use `700`. |
| `VISION` | `dynamic` | `off` saves about 0.9 GiB of RAM. |
| `CONVERSATION_CACHE_MIB` | `1024` | Lets a new agent session reuse its system prompt instead of reading it again. |
| `RAM_RESERVE_MIB` | `2048` | RAM the engine leaves free when it sizes its copy at start (`max` mode), and the level its RAM guard watches while serving. |
| `POOL_WORKERS` | `auto` | CPU threads for experts the GPU does not hold. |
| `PORT`, `HOST` | `8080`, `127.0.0.1` | Where the server listens. |

**Free video memory is speed.** The model keeps as many experts on the card as fit. Close GPU-heavy desktop
programs (chat apps and browsers with hardware acceleration can hold over a gigabyte) before `./qwen4 start`.

**Do not set `VRAM_RESERVE_MIB` below about 1000 on a desktop that shares the card.** The desktop can run out
of video memory and freeze.

What each engine flag does and what was measured: [docs/TUNING.md](docs/TUNING.md).

## Troubleshooting

- **The server stops while starting.** `./qwen4 logs` shows why. Most often another program holds the video
  memory: check `nvidia-smi`.
- **`RAM critical (... MiB free < 1024 MiB hard floor): request stopped` in the log.** The engine stops a request
  rather than let the machine run out of memory. It is not a leak: the machine has too little free RAM.
  - **On Windows:** remove `--mmap-experts` from the start command (see Requirements). This is the usual cause.
  - **On WSL2:** give WSL more RAM (see Requirements).
  - Close memory-heavy programs before starting.
  - In `max` mode, switch to `MODE=lean` (about 9 GiB less locked RAM), or raise `RAM_RESERVE_MIB` so the copy
    made at start is smaller.
  - Long conversations add to it: a parked 50K-token conversation takes about 1 GiB. `CONVERSATION_CACHE_MIB=0`
    turns parking off.
- **Slower than the table.** Check free video memory before starting, and that nothing else is using the GPU.
  The first replies after a start are slower while the model settles which experts to keep on the card.
- **Replies loop or look garbled.** Update the NVIDIA driver (see Requirements).
- **`pi`, `dsh` or `node` not found after a harness setup.** They are linked in `~/.local/bin`; add it to your
  `PATH` or log out and in again.
- **Uninstall.** Stop the server and delete the kit folder. The harness scripts wrote only to `~/.pi/agent`
  and `~/.dsh`.

## What this is and is not

This is a set of scripts and settings around other people's work, shared as-is. It was measured on one machine;
yours will differ a little. It is not affiliated with the Basalt, Qwen, pi or DeepSeek projects.

- Engine: [Basalt](https://github.com/jesdga95/basalt) by jesdga95 and contributors (MIT), release 0.7.0.
- Model: [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) by Qwen (Apache-2.0), as the
  [NVFP4 Basalt pack](https://huggingface.co/jesdga/Qwen4-35B-A3B-Basalt), which carries RadixArk's DFlash 2 drafter.
- CUDA runtime libraries: NVIDIA, from the `nvidia-cuda-runtime` and `nvidia-cublas` wheels under NVIDIA's licence.
- The scripts, monitor page and documentation in this repository: MIT, see [LICENSE](LICENSE).
