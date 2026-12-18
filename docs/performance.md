# Performance: image content checks

Goal: a plain-language query or a delete list should finish its content check in seconds to a few minutes,
on any laptop, without sending images anywhere.

## Measured (RTX 4050 laptop, 24 threads, WhatsApp images)

| Setup | Text-heavy image | Notes |
|---|---|---|
| CPU, onnxruntime | 15-30 s | all cores busy |
| NVIDIA GPU, onnxruntime-gpu, HEURISTIC cuDNN search | ~0.8 s | GPU only ~21% busy: pipeline is serial |
| Mixed WhatsApp set on GPU | ~1.2 images/s | includes photos skipped by the quick pass |

## Done

- Read only the images a query or delete list matches (`find --check-content`, ID guard), never the whole phone.
- Cache by path + size + mtime (`ocr_seen`): each image is read once, ever.
- Quick pass: text detection only at 640 px; under 3 text boxes -> skip recognition.
- Batches of 150, committed as they finish: a dropped connection keeps finished work.
- Stream images with `tar` over `adb exec-out` into memory (no files on disk, no per-file adb call).
- Use the NVIDIA GPU when onnxruntime-gpu is installed; all three OCR sessions on CUDA, HEURISTIC search.

## Speed-ups, status

1. **Done: overlapped pipeline.** A thread streams from the phone and decodes; the main thread runs OCR.
2. **Done: estimate before reading.** "N images not read before, about X min" from the measured rate
   (`meta.ocr_rate`); above 1,000 it suggests narrowing the query.
3. **Rejected: stop reading long pages early.** On the 20 real ID images the ID rule fired as late as line 96
   of 109; a 60-line cap would have missed that one. A cap high enough to be safe saves almost nothing.
4. **Rejected: skip recognition by text layout.** One real ID card has big text (median box height 16% of
   the image), so "big text = meme" would skip it; IDs had as few as 13 boxes, too close to raise the
   threshold safely.
5. **Done: cheaper decode.** Image size is read from the header; big JPEGs decode at 1/2, 1/4 or 1/8 straight
   from the file (never below the 1280 px read size).
6. **Done: other GPUs.** DirectML (any DirectX 12 GPU on Windows, `onnxruntime-directml`) measured about 4x
   the CPU here; Core ML on Apple silicon uses the same code path but is untested. Any image the GPU fails on
   is read on the CPU.
7. **Done: survive disconnects.** Waits up to 2 minutes for the phone and continues.
8. **Done: fewer images.** Images under 200 px are skipped (no readable text); byte-identical copies (same
   md5) reuse the first result. Results are keyed by `RULES_VERSION`, so a rule change re-reads.
9. **Done: one read per image.** RapidOCR 1.2.3 ignores `use_det/use_cls/use_rec`, so the old "quick pass"
   was a full read and text images were read twice. Now its steps run directly: detect once, stop under
   3 boxes, else crop, angle-classify, recognize. On 170 real images: same tags (one gained "document"),
   20/20 IDs, 3.2 images/s on the GPU without the pipeline overlap.

## Lessons

- The GPU's default power-of-two memory arena fragments when every image has a different size; a 4 GB card
  ran out after about an hour. Now: `kSameAsRequested`, a 3 GB cap, and the CPU for any single image the GPU fails on.
- An image whose OCR fails is **failed**, not "read": it is not marked seen and the ID guard refuses to run
  on an incomplete check. Never let an error look like "no ID document here".
