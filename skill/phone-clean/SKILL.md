---
name: phone-clean
description: Clean an Android phone over Wireless debugging (ADB) with no root - scan storage, clear app caches, prune WhatsApp media and old chat backups, remove duplicates, build a private "files to review" list, and disable preinstalled bloat with a one-line restore. Use when the user asks to clean, free up space on, or debloat an Android phone, or types /phone-clean.
---

# phone-clean

Scripts live in the CleanYourPhone repo. Set `REPO` to its path (clone https://github.com/PratyushMishra-2nd/CleanYourPhone if missing) and run everything from there with bash. Needs `adb` (platform-tools) and Python 3.

## Hard rules

1. **Scan first, change nothing** until the user has seen the report and said which actions to run.
2. **Every deletion goes through a list the user approved.** Never delete by pattern on the fly.
3. **Never `pm uninstall`.** Only `pm disable-user` via `scripts/clean.sh disable`, so `scripts/restore.sh` can undo it. Never edit `lists/never-touch.txt` to get past a block.
4. **The review list is neutral.** It merges big files and the local classifier's picks with no labels, scores or reasons. Never describe, guess at, or comment on what a file in it contains. Never open, view or display those images. Present rows as file, size, date, and ask keep or delete.
5. **Private data stays local.** Images stream from the phone straight into `review_scan.py` in memory (`stream_review.sh`); nothing is written to disk but paths. Nothing is uploaded. Reports and logs are git-ignored.
6. **App-private data is out of reach without root** (WhatsApp message text, other apps' storage). Say so and give tap steps instead of trying.
7. Clean up temp files on the phone (`/data/local/tmp/cyp*`) and the computer when done.

## Flow

### 1. Connect
- Already paired: `scripts/connect.sh` prints the serial (finds the changing port over mDNS). Export it as `ANDROID_SERIAL`.
- Not paired: the user opens Developer options > Wireless debugging > Pair device with pairing code and tells you the 6-digit code. Find the pairing port with `adb mdns services` (`_adb-tls-pairing`), run `adb pair IP:PORT CODE`, then `scripts/connect.sh`.
- Tell the user to keep the screen unlocked: many phones switch Wireless debugging off on lock. On `device offline` or refused, re-run `scripts/connect.sh`.

### 2. Scan (read-only)
```
scripts/scan.sh          # storage, folders, WhatsApp, chat backups, caches, APKs, bloat -> reports/<id>/scan.txt
scripts/dupes.sh         # byte-identical files, hashed on the phone
```
Optional, only if the user agrees to the private review pass:
```
scripts/stream_review.sh ~/cyp-work/candidates.csv <venv-python>   # streams phone -> classifier, nothing hits disk
python -I scripts/build_review.py "$(cat reports/LATEST)" ~/cyp-work/candidates.csv
(fallback if streaming breaks: scripts/pull_images.sh ~/cyp-work, then review_scan.py on the tar, then delete the tar)
```
Without it: `python -I scripts/build_review.py "$(cat reports/LATEST)"` (big files only).

### 3. Report
One table, biggest win first: category, space, risk, what happens. Categories:

| Category | Action | Risk |
|---|---|---|
| App caches | `clean.sh caches` | none (apps feel slower for a day while they rebuild; say so, and don't suggest doing it often) |
| Thumbnail caches (`.thumbnails`) | approved list | none, regenerate |
| Game asset packs (`Android/obb`) | report only; delete only if the game is uninstalled or the user accepts a re-download | low |
| Old WhatsApp chat backups (`Databases/msgstore-YYYY-MM-DD.*`) | delete all but `msgstore.db.crypt14` | none |
| WhatsApp media older than N days | approved list | user reviews |
| WhatsApp `Sent/` copies | approved list | low, the recipient still has them |
| Exact duplicates | `dupes-extra-copies.txt` (one copy always kept, the one in DCIM/Pictures/Documents first; hidden app folders never scanned) | none |
| Files to review (big files + classifier picks, merged) | per-row keep/delete | user decides each |
| Old APKs, downloads older than 90 days | approved list | low |
| Preinstalled bloat | `clean.sh disable`, `safe` rows by default, `ask` rows only if the user says | low, reversible |

End with total space recoverable and free space before -> after.

### 4. Act on what the user approved
- Write the approved paths to a list file in the report folder, run `scripts/clean.sh --dry-run files <list>`, show the count and MB, then `scripts/clean.sh files <list>`.
- Inside `while read` loops, every `adb` call needs `</dev/null` or it eats the rest of the list.
- Offer `scripts/clean.sh move <list> <pc folder>` for anything the user is unsure about.
- For the review list: show `review.md`, collect the numbers to delete, write only those paths.
- Bloat: write chosen packages to a file, `scripts/clean.sh disable <file>`. Report the undo command.

### 5. Verify and close
Re-run the storage line of `scan.sh` (or `adb shell df -h /storage/emulated`), report before -> after, list what was done, delete temp files.

### Optional extras (offer, never default)
- Ad-blocking Private DNS: `adb shell settings put global private_dns_mode hostname` and `adb shell settings put global private_dns_specifier dns.adguard-dns.com`. Undo: `private_dns_mode opportunistic`. Ask first: some work/college Wi-Fi blocks custom DNS.
- Battery: point the user to Settings > Battery > usage per app before disabling anything for battery reasons.
- Never suggest RAM cleaners or task killers; Android manages memory itself.

## Things only the user can do (give steps)
- Delete whole dead WhatsApp chats: WhatsApp > Settings > Storage and data > Manage storage > pick chat > select all > delete. Or long-press chat > Delete chat.
- Clear one app's private storage: Settings > Apps > app > Storage > Clear storage (logs out of that app).
