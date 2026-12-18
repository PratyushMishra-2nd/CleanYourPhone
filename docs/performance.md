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

## To do, biggest win first

1. **(done) Overlap the pipeline.** Today: fetch -> decode -> detect -> recognize, one image at a time. Run the phone
   stream and decoding in a producer thread (queue of decoded images) and OCR in the consumer; decode in a small
   thread pool. Expect the GPU to go from ~21% busy to most of the time busy.
2. **(done) Estimate before reading.** Print "N images, about X min" from a measured per-device rate (store it in
   `meta`). Over ~1,000 images, suggest narrowing (`--app`, `--in`, `--before`) instead of starting.
3. **Stop early on long pages.** ID cards have ~10-20 text lines. For pages with many boxes, recognize the
   boxes in reading order and stop as soon as an ID rule fires or a cap is reached. Must still catch e-Aadhaar
   letters (long pages); test on the known ID images before enabling.
4. **Skip recognition when the shape says "not a card or a page".** Use box count, box layout and aspect ratio
   from the quick pass; e.g. memes and chat screenshots have text in a few large blocks.
5. **Cheaper first pass for photos.** Decode JPEGs at reduced size (`cv2.IMREAD_REDUCED_COLOR_2/4`) for the quick
   pass; only decode full size when recognition is needed.
6. **Other GPUs.** DirectML (Windows AMD/Intel) and Core ML (Apple silicon) via onnxruntime providers. Needs
   building our own sessions or a newer RapidOCR; pick the provider automatically, fall back to CPU.
7. **(done: waits up to 2 min and resumes) Keep the phone connected.** Long runs drop USB/Wi-Fi. Retry the stream on disconnect instead of exiting;
   only suggest stay-awake settings to the user, never change them without a yes.
8. **Fewer images in the first place.** Skip tiny images (stickers, thumbnails under ~200 px) and known non-photo
   folders before any decode; dedupe exact copies (same md5 from `cyp dupes`) and read one per group.

## Lessons

- The GPU's default power-of-two memory arena fragments when every image has a different size; a 4 GB card
  ran out after about an hour. Now: `kSameAsRequested`, a 3 GB cap, and the CPU for any single image the GPU fails on.
- An image whose OCR fails is **failed**, not "read": it is not marked seen and the ID guard refuses to run
  on an incomplete check. Never let an error look like "no ID document here".
