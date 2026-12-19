<div align="center">

# 🧹 CleanYourPhone

### Talk to your phone's storage. It listens.

**Free up gigabytes on any Android phone by saying what you want, in plain words.**<br>
No root. No app to install. Nothing uploaded. Nothing deleted without your yes.

[![CI](https://github.com/PratyushMishra-2nd/CleanYourPhone/actions/workflows/ci.yml/badge.svg)](https://github.com/PratyushMishra-2nd/CleanYourPhone/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Android](https://img.shields.io/badge/android-any%20phone-3DDC84?logo=android&logoColor=white)
![Root](https://img.shields.io/badge/root-not%20needed-success)
![Privacy](https://img.shields.io/badge/images-never%20leave%20your%20PC-blueviolet)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)

</div>

---

> *"What's eating my storage since last month?"*<br>
> *"Delete old WhatsApp videos I sent, but keep my Aadhaar and passport photos."*<br>
> *"Which chats are the biggest?"*

Your phone is full of things you'll never open again: forwarded videos, ten copies of the same meme, chat
backups from last year, cache from apps you forgot. Storage apps give you a pie chart and a "Clean" button
that clears 200 MB of cache. **CleanYourPhone gives you a coding assistant that actually understands your
storage**, finds the gigabytes, shows you exactly what goes, and protects what matters.

Inspired by [CleanYourTV](https://github.com/Gathin23/cleanyourtv), which does the same for Android TVs.

## ✨ Why it's different

| | Typical cleaner app | **CleanYourPhone** |
|---|---|---|
| How you ask | Tap through menus | **Say it in plain words** |
| What it sees | Cache and "junk" | Every file: size, date, app, folder, duplicates, documents |
| ID documents | Deleted with everything else | **Detected and kept out of every delete list automatically** |
| Your photos | Often uploaded for "AI" | **Read in memory on your own computer, never uploaded** |
| Preinstalled bloat | Can't touch it | Disabled (never uninstalled), one-line restore |
| Undo | Hope | Dry run first, manifest of every change, restore command |
| Install on phone | Yes, with permissions | **Nothing.** Just USB or Wi-Fi debugging |

## 🗣️ Say it, it happens

Run `cyp index` once (about 10 seconds for 30,000 files). Then just talk. The assistant turns your words into
filters, shows totals and sample file names, and deletes only after you say yes.

| You say | What runs |
|---|---|
| "What's taking space since last month?" | `cyp find --since 1m --group-by app` |
| "Delete old WhatsApp videos I sent." | `cyp find --app whatsapp --kind video --tag sent-copy --before 6m --out list.txt` |
| "Keep my passport and Aadhaar photos, delete other document scans." | `cyp find --kind image --check-content --tag document --not-tag 'id-*' --out list.txt` |
| "Which chats are the biggest?" | `cyp wa-chats` lists WhatsApp chats by size |
| "Delete everything from groups I left." | Chat-by-chat sizes plus the exact taps (WhatsApp's chat database is encrypted without root) |

`--check-content` reads **only** the images your filters matched, each **once** (results are cached), with
OCR that runs on your computer.

### 🛡️ The ID guard

Every `cyp clean files` run first checks the images in its list for **Aadhaar, PAN, passport, driving
licence and voter ID** documents and takes them out (saved to `logs/<stamp>-guarded-list.txt`). If the check
can't finish (phone disconnected, an image couldn't be read), the delete is **refused**: an error never looks
like "no ID here". `--no-id-guard` exists for when you really mean it.

## 🧽 What it cleans

The scan reports every category with its size before anything is touched. On most phones the biggest wins
are app caches and old messenger media.

| What | How | Risk |
|---|---|---|
| App caches | `pm trim-caches`: apps rebuild what they need | None |
| Old WhatsApp chat backups | WhatsApp keeps a daily local copy; only the newest is needed | None |
| Old messenger media (WhatsApp, WhatsApp Business, Telegram) | Files older than a cutoff you choose, from a list you approve | You review |
| Big files | Listed for review, you pick | You review |
| Exact duplicates | Hashed on the phone; the copy in your own folders (DCIM, Pictures...) is always kept | None |
| Near-duplicates and blurry photos | Found locally, listed for review | You review |
| Thumbnails, partial downloads, old APKs | Listed, you pick | Low |
| Preinstalled bloat | `pm disable-user`, one-line restore; lists for Samsung, Xiaomi, OnePlus, Oppo/Realme, Vivo, Motorola | Low, reversible |

Plus a **Files to review** list: large files and anything a local classifier thinks you may want to look at
privately, merged into one neutral list (file, size, date). No labels, no previews, nothing deleted unless
you mark it.

## ⚙️ How it works

```mermaid
flowchart LR
    A["📱 Phone<br/>USB or Wi-Fi debugging"] -- "adb: file list,<br/>tar stream" --> B["💻 Your computer"]
    B --> C["🗂️ Local index<br/>paths, sizes, dates, tags"]
    B --> D["🔍 Local OCR + classifier<br/>in memory, GPU if you have one"]
    C --> E["🤖 Your assistant<br/>plain words → filters"]
    D --> C
    E --> F["📋 List + totals<br/>+ dry run"]
    F -- "your yes" --> G["🛡️ ID guard"] --> H["🗑️ Delete / move / disable<br/>with manifest + restore"]
```

- **The index** is a local SQLite file (`reports/index.db`, git-ignored): paths, sizes, dates and tags. Never
  file contents, never text from your images.
- **Images** stream from the phone as one `tar` over adb straight into memory: no copies on disk, no
  per-file round trips.
- **`cyp find` never deletes.** `--out` writes a list for `cyp clean files`, which has `--dry-run` and
  refuses protected paths.

## ⚡ Fast, and it gets faster

Reading text in thousands of images is heavy, so the pipeline is built to do as little as possible:

- Only the images a query or delete list is about. Never "scan everything".
- Each image is read **once, ever** (cached by path, size and date). Byte-identical copies reuse the result.
- No text found? It stops after detection. Images under 200 px are skipped.
- Big JPEGs decode at reduced size straight from the file.
- Phone stream, decoding and OCR run **at the same time**.
- Phone dropped the connection? It waits and **carries on** where it stopped.

**Have a graphics card? Use it.** `cyp` picks it up by itself:

| Hardware | Setup | Measured |
|---|---|---|
| NVIDIA | `pip uninstall -y onnxruntime && pip install "onnxruntime-gpu[cuda,cudnn]"` (2-3 GB) | ~20x the CPU on text-heavy images (RTX 4050 laptop); 7.6 images/s on a mixed WhatsApp set |
| AMD / Intel on Windows | `pip uninstall -y onnxruntime && pip install onnxruntime-directml` | ~4x the CPU |
| Apple silicon | standard `onnxruntime` (Core ML) | untested |

Any image the GPU can't handle is read on the CPU instead. Details and measurements:
[docs/performance.md](docs/performance.md).

## 🚀 Quick start

You need a computer (Windows, macOS or Linux) with `adb` ([platform-tools](https://developer.android.com/tools/releases/platform-tools)),
Python 3.10 or newer, and a coding assistant (Claude Code, Codex, Gemini CLI...). USB or Wi-Fi both work.

1. **On the phone:** Settings > About phone > tap **Build number** 7 times. Then Developer options >
   **Wireless debugging** on > **Pair device with pairing code**. Keep the screen unlocked during the run.
2. **On the computer:** `git clone https://github.com/PratyushMishra-2nd/CleanYourPhone && cd CleanYourPhone`,
   open your assistant there, paste [`PROMPT.md`](PROMPT.md) with your phone model and pairing code.
3. **Read the report, pick what goes.** The assistant runs only what you approve, then shows before and after.

**Claude Code users:** copy `skill/phone-clean` into `~/.claude/skills/` and type `/phone-clean`.

## ⌨️ By hand

```bash
pip install .                          # or run from the repo with `python -m cyp`; add .[review] for the image features
adb pair <IP:PORT> <CODE>              # first time only (Wireless debugging)
cyp connect                            # prints the serial of the phone (USB or Wi-Fi)
cyp scan                               # read-only report -> reports/<phone>-<date>/scan.txt
cyp dupes                              # duplicates -> dupes-extra-copies.txt
cyp review --out cand.csv              # optional: local image pass (needs .[review])
cyp review-list --candidates cand.csv  # neutral list of files to review (path, size, date)
cyp index                              # local index of every file (metadata only)
cyp find --since 1m --group-by app     # what grew recently; see `cyp find --help`
cyp wa-chats                           # WhatsApp chats by size (opens WhatsApp's storage screen)
cyp clean caches                       # clear app caches
cyp clean files   my-list.txt          # delete paths you approved (ID guard runs first)
cyp clean move    my-list.txt ~/phone-backup   # copy to computer, verify, then delete on the phone
cyp clean disable lists/my-bloat.txt   # disable packages
cyp restore all                        # re-enable everything disabled from this computer
```

Every `clean` and `restore` command takes `--dry-run`. Reports go to `reports/`, logs and change manifests to
`logs/` (both git-ignored). `--serial` picks a device when several are connected.

Run the tests (no phone needed, adb is mocked): `pip install .[dev] && pytest -q`.

## 🔒 Safety, by design

- `clean files` refuses paths outside shared storage (`/sdcard/`), app-private folders and the live WhatsApp chat database.
- `clean disable` refuses anything in [`lists/never-touch.txt`](lists/never-touch.txt) and your current
  launcher, SMS, dialer, browser, assistant and keyboard. Packages are disabled, never uninstalled.
- The ID guard runs before every file delete and refuses when it can't finish.
- Every real run writes a manifest of what changed.
- Text read from your images is never stored or printed, only tags like `document` or `id-aadhaar`.
- Reports and logs contain your file paths and stay on your computer (git-ignored).

## 🙅 What it can't do

Without root, Android keeps each app's private data locked. It can't delete single WhatsApp chats
(the message text is encrypted inside WhatsApp) or clear another app's private storage. The space is almost
always in the media, which it can reach. For the rest, it gives you the exact taps.

## 🩹 Troubleshooting

| Problem | Fix |
|---|---|
| `device offline` or connection refused after a while | Many phones switch Wireless debugging off when the screen locks. Keep the screen on, or use a USB cable. Re-run `cyp connect`: it finds the new port itself. |
| Phone not listed over USB | Set USB mode to **File transfer** in the notification shade, accept "Allow USB debugging?", try another cable or port. |
| `adb pair` fails with `protocol fault` | The pairing dialog closed or timed out. Open it again and pair while it is on screen. |
| Long content check stops halfway | Re-run the same command: finished images are saved and skipped. |

## 🤝 Contributing

- **Bloat packages:** add them to `lists/bloat-<brand>.txt` (create the file for a new brand) with a `safe` or `ask`
  verdict and a short note. Only list packages you disabled and then used the phone for a few days without problems.
- **Speed-ups:** see the open ideas and the rejected ones (with numbers) in [docs/performance.md](docs/performance.md).
- **Never** include scan reports, file paths, or anything from your own storage.

<div align="center">

**MIT licensed.** Built for everyone whose phone says *"Storage almost full"*.

</div>
