# CrateUtils-Comfy

Utility nodes for ComfyUI that run your workflow on their own and save it the way you want:

| Node | What it does |
|---|---|
| **Task Scheduler** | Runs the workflow at a date and time, then repeats it: every N seconds / minutes / hours / days / weeks, a set number of times, on chosen weekdays, until an end date. |
| **Folder Watcher** | A hot folder: runs the workflow when files are added to (or changed or removed in) a folder, and outputs the file's path. |
| **File Watcher** | Runs the workflow when one file changes, e.g. every time you save a sketch or a prompt text file. |
| **Webhook Trigger** | Runs the workflow when a secret URL is called (phone shortcut, Stream Deck, script, bot); what the caller sends comes out as JSON. |
| **Folder Batch** | Runs the workflow once for every file already in a folder, one at a time, pausable. |
| **Load Image (Path)** | Loads an image from a path, such as the path a watcher outputs. |
| **SVG Page (Inkscape)** | Draws one page of an Inkscape `.svg` in the browser, shows it on the node, and outputs it as an image. |
| **Font** | Picks one font from your font folder and shows it on the node. Connect it to Font Select. |
| **Font Select** | Replaces the fonts an SVG names with the connected font, then feeds an SVG Page node. |
| **JSON Field** | Picks one value out of JSON, e.g. a webhook's payload. |
| **Copy / Move Files** | Copies or moves files to another folder: finished exports to a share, a processed input into "done". |
| **Notify** | A Windows toast, Discord message or ntfy push (with the picture) when the workflow finishes, and when it fails. |
| **Export File** | Saves images as PNG (8/16-bit), JPEG, WebP, AVIF, TIFF (8/16/32-bit), JPEG 2000, EXR (half/float), BMP, TGA, ICO; a batch as an animated GIF / WebP / APNG or a multi-page PDF; as MP4 (H.264/H.265), WebM (VP9 with alpha), MOV (ProRes 4444) or MKV (FFV1 lossless) with optional audio; or audio alone as WAV, FLAC, MP3, Opus or AAC. Quality presets from lossless to small, or every setting by hand. |

Plus the **Triggers** side panel: every armed trigger with pause, fire and disarm, its run
history, and a CSV log of every triggered run.

Version 0.7.0. Changes are in [CHANGELOG.md](CHANGELOG.md).

## Install

```
cd ComfyUI/custom_nodes
git clone https://github.com/jevan2000/crateutils-comfy
```

Restart ComfyUI. The nodes are under **CrateUtils-Comfy** in the node menu. Nothing to pip install:
it uses numpy and Pillow, which ComfyUI already has. Optional extras:

- **ffmpeg** on PATH (or `CRATEUTILS_COMFY_FFMPEG`) for the video formats.
- **opencv-python-headless** for 16-bit and 32-bit TIFF (16-bit PNG and EXR need nothing).
- Pillow 11.3 or newer for AVIF.

Tested with ComfyUI 0.34.0 and 0.42.5 on Windows (Python 3.11).

## Triggers: Task Scheduler, Folder Watcher, File Watcher, Webhook Trigger, Folder Batch

1. Build the workflow and add a trigger node. Wire its outputs into the workflow where they
   matter: a watcher's `path` into **Load Image (Path)**, the scheduler's `seed` into a sampler,
   `run_index` into a filename, and so on.
2. Queue it once by hand to test it. A hand-queued run is a *manual* run: `run_index` is 0, and a
   Folder Watcher outputs the newest matching file.
3. Press **Arm** on the node. The server stores the workflow and runs it in the background
   from then on, even with the browser closed. Armed triggers survive a ComfyUI restart.
4. The button shows the status (`● Armed, next 09:00, 2/5 runs`). Press it again to **Disarm**.
   **Fire now** queues one test run without counting it.
5. The **Triggers** tab in the side bar (clock icon) lists every armed trigger, including those
   from other workflows, with Pause / Resume, Fire now, Disarm, Show node and the last 20 runs
   (status, time taken, output files). **Run log (CSV)** downloads every triggered run.

Arming takes a snapshot of the workflow: after you change the workflow, press Disarm and
Arm again. Deleting the node does not disarm it (switching workflows also removes nodes from
the canvas), so disarm first.

**Repeated runs and the cache.** ComfyUI skips nodes whose inputs have not changed, so an
identical workflow queued again does nothing. The trigger nodes always run, so anything wired
to them runs again; with `new_seeds` on (the scheduler's default), every `seed` / `noise_seed`
in the workflow also gets a new random value on each run.

With [CrateNode-Comfy](https://github.com/jevan2000/cratenode-comfy) installed, every triggered
run (whatever `new_seeds` is set to) also gets a new set of colours from each Palette Generator
with `new_each_run` on, and a new look from each Fluid Gradient with `randomize` on, as a run
from the browser would. Locked generators and inputs fed by a link are left alone.

### Task Scheduler settings

- `start`: `now`, `in 10 minutes`, `14:30` (today, or tomorrow if that time has passed),
  `2026-12-24 09:00`. Local time.
- `every` + `unit`: time between runs (the shortest is 10 seconds).
- `count`: runs in total; 0 = until you disarm it (or until `end`).
- `days`: empty = any day; `weekdays`, `weekends`, `mon,wed,fri`, `mon-fri`.
- `end` (advanced): stop after this date/time.
- `missed` (advanced): if ComfyUI was off or the PC asleep when a run was due, skip it, or run
  once to catch up.
- `skip_if_busy` (advanced): skip a run while the previous one is still queued.

### Watcher settings

- `folder` / `file`: relative paths are inside ComfyUI's input folder.
- `patterns`: e.g. `*.png;*.jpg`; empty = every file. Temp files (`*.tmp`, `*.part`,
  `*.crdownload`, `~$*`...) are always ignored.
- `events`: added, modified, removed, or any change.
- `settle`: a file must stay unchanged this many seconds before it counts, so files still being
  copied or rendered wait until they are complete.
- `poll`: seconds between checks. Watching is by polling, so it works on network shares too.
- `run_mode`: a run per file, or one run per batch of changes (the `paths` output lists them).
- `max_runs`: stop after this many runs; 0 = keep watching.
- `skip_if_busy` (advanced): hold changes while the previous run is queued, then send them.

Files already in the folder when you arm it are ignored. Changes made while ComfyUI is not
running are not seen. While paused, changes are dropped.

### Webhook Trigger

Arm it, then copy the URL from the Triggers panel (**Copy URL** / **Copy curl**). The URL
carries a secret token; send it as `?token=...`, an `X-CrateUtils-Comfy-Token` header or
`Authorization: Bearer ...`. A JSON or form body and any other query parameters come out as
`payload` (JSON); `text` is the `text` / `prompt` / `message` field or a plain-text body.
Use **JSON Field** (`field` like `prompt` or `settings.steps`) to pick values out.

```
curl -X POST "http://127.0.0.1:8188/crateutils-comfy/hook/<id>?token=<token>" -H "Content-Type: application/json" -d "{\"text\": \"a red fox\"}"
```

Replies: 202 queued, 403 wrong token, 409 paused, 410 out of runs, 413 body over 1 MB, 429 too
many waiting. Calls made while paused wait and run on Resume. Re-arming keeps the URL. The URL
works wherever ComfyUI is reachable: only this PC unless ComfyUI runs with `--listen`. Anyone
who can open ComfyUI can see the token in the panel (they could run any workflow anyway).

### Folder Batch

Press **Start batch**: one run per matching file, sorted by name, oldest or newest first, up to
`max_files`. With `skip_if_busy` on (the default) the next file is queued when the last one
is done, so Pause stops the batch between files; off queues everything at once. A manual run
uses the first file.

## SVG Page (Inkscape)

Point it at an Inkscape `.svg` and it draws one page of it in the browser, shows that page on
the node, and outputs it as `image` and `mask`. `mask` is 1 = transparent, like Load Image;
`image` is RGB, so transparent areas come out black.

- `page` counts from 1; `page_label` wins when it matches a label in Inkscape's Pages panel
  (e.g. `Home Page`). These are the document's Inkscape pages, not layers.
- `width` / `height` in pixels; 0 keeps the page's own size, or the proportions when only one
  of them is set.
- `background`: transparent, white, or the page colour Inkscape shows behind the page.

**The browser draws it, on purpose.** Gradients, filters, masks, patterns and text render the
way Inkscape's SVG engine does in Chrome or Edge, and the picture on the node is the same
render the node outputs. Two consequences:

- A workflow queued from the ComfyUI tab draws the page before the node runs, so it always
  uses the current file. A run with **no browser open** (a watcher, a schedule, the API) uses
  the last picture drawn for that exact file, page and size; when the file has changed since,
  the node stops and says so rather than outputting a stale page.
- Saving in Inkscape repaints the node within a couple of seconds.

**Picking the file:** **Browse for .svg…** opens the Windows Open dialog on the machine running
ComfyUI, starting in the current file's folder. (A browser can only hand over the bytes of a file
you choose, never its path, and this node needs the path so a save in Inkscape repaints it.) If
you pick from a folder that is not allowed yet, the node asks once and adds that folder to
`allowed_folders`; nothing else in the config changes. The button is not saved into the workflow,
so older workflows and the API prompt are unaffected.

**Text:** text is drawn in the fonts Inkscape named. An SVG loaded through an `<img>` cannot see
the page's fonts, so **`fonts`** decides how the node gets them:

- `as drawn` (the default) takes the fonts from the **font folder** and embeds the ones the
  document actually names inside the SVG before the browser draws it. A font that is not in
  the folder and not installed on the PC is drawn in a substitute, and the node says which
  ones (`font not in the font folder and not installed: Montserrat`). It measures the text to
  find out, because `document.fonts.check()` reports fonts as present when they are not.
- For exact type with no substitution at all, use **Text → Object to Path** in Inkscape.

The font folder is one key in the config, beside `allowed_folders`:

```json
{"fonts_folder": "M:/creative-workspace/fonts"}
```

`.ttf` and `.otf` are read recursively, and names come from each font's own `name` table, so no
index file has to be kept in step. Folders starting with `_` are skipped (a staging area, not
the library), and when the same face exists in two folders the shorter path wins. `.ttc`
collections are not used: CSS cannot pick a face inside one. With no `fonts_folder`, the node
behaves exactly as before.

Spot colours (`device-cmyk()`) are reported too, because the browser falls back to the hex
colour beside them.

## Font / Font Select

Draw an SVG's text in a different font than the one it names, without touching the file.

Wire **Font** → **Font Select** → an SVG Page node's `font_map` input.

- **Font** shows every face in your font folder, grouped by style. Clicking the box offers
  Serif, Slab, Sans, Display, Script, Mono, Decorative and Other, each opening to the faces in
  that group, so you can find something like the font you are replacing instead of scrolling a
  list of 136. The groups come from your font library's `catalog.json` where it has them, then
  from the family name, and anything left lands in Other rather than being guessed wrong. The
  node draws a sample in the browser with the face's own bytes, so the preview is the face you
  will get, not a system approximation.
- **Font Select** takes that font and a list of the families to replace, one per line, exactly
  as the SVG names them. `*` replaces every font in the page. Leave the list empty and the node
  changes nothing, so it can sit in a chain doing nothing.
- Point its optional `svg_path` at the same SVG and the node lists the families that file uses,
  so you can copy the names across instead of guessing. That field only feeds the hint; it does
  not change what the node does.

Two Font Select nodes chained through `more` use two different fonts; the one nearer the SVG
Page wins for a family named twice.

The replaced text is drawn in exactly the face you picked, at whatever weight and size the
document asked for — the face is declared for the whole weight range, so a bold heading renders
that face as itself rather than a synthesised bold. Every other family is left alone and still
comes from the font folder as usual. The node's warning line names each replacement
(`font replaced: Montserrat → Anton`), and says so when a family you listed is not in the page.

Mappings are part of the render cache key, so changing a rule redraws the page instead of
serving the old picture.

## Copy / Move Files

`paths` (one per line; e.g. a watcher's `path` or Export File's `paths`) go to `destination`
(relative = inside the output folder). Connect `after` to the step that must finish first:
to move a watched input into `done` after it is processed, wire the watcher's `path` into
`paths` and Export File's `paths` into `after`. `if_exists`: add a number, overwrite, or skip.

## Notify

`destination`: `toast` (a Windows notification on the PC running ComfyUI), a Discord webhook
URL, an ntfy topic URL, or a name from the config (below); several separated by commas. The
first connected image is attached. `message` fills in `{time}`, `{trigger}`, `{run}`, `{file}`
and `{event}`. With `on_failure` (default on) the same destination also hears when the
workflow fails anywhere, with the error. Connect `after` so the message waits for, say, the
export.

Webhook URLs are secrets, so name them in the config instead of typing them into workflows
you share (`ComfyUI/user/crateutils-comfy/config.json`):

```json
{"notify": {"phone": "https://ntfy.sh/my-topic", "team": "https://discord.com/api/webhooks/..."}}
```

## Export File

Pick a `format` and a `preset`:

| Preset | Sets |
|---|---|
| lossless | no loss where the format has it: 16-bit PNG/TIFF, lossless WebP/JPEG 2000, half-float EXR, lossless H.264/H.265/VP9, FFV1; highest quality otherwise (JPEG, AVIF, ProRes) |
| max quality | quality 100, 4:4:4 colour, 16-bit where possible |
| high | quality 92, 4:4:4 colour (the default) |
| balanced | quality 82 |
| small | quality 65, 4:2:0 colour, maximum encoder effort |
| custom | the node's own fields |

Other settings: `max_kb` lowers the quality of lossy still images until each file fits (e.g.
2000 for a YouTube thumbnail); `transparent` keeps alpha where the format has it (connect a
`mask`; Load Image's mask is 1 = transparent, so set `mask_meaning`); `fps` and `loop` for
animations and video; `audio` for video; `embed_workflow` puts the workflow into PNG, APNG,
WebP, AVIF and video files the way Save Image does. EXR is written premultiplied and, by
default, in linear light (`exr_linear`), which is what compositing apps expect.

A batch is saved as one file per image, except for the animation, PDF and video formats, which
make one file from the whole batch.

**Audio:** pick wav, flac, mp3, opus or m4a and connect `audio` (no image needed). WAV is 16,
24 or 32-bit float; FLAC 16 or 24-bit (`compression` sets the FLAC level); MP3 is VBR from
`quality` (or 320 kbps with `lossless`); Opus and AAC bitrates follow `quality`. Needs ffmpeg
(except 16-bit WAV).

## Allowed folders

Workflows are shared files, so CrateUtils-Comfy only reads, watches and writes inside ComfyUI's
input, output and temp folders by default. To allow more, create
`ComfyUI/user/crateutils-comfy/config.json`:

```json
{"allowed_folders": ["D:/Renders", "S:/Shared/Inbox"]}
```

or set `CRATEUTILS_COMFY_ALLOWED_FOLDERS` (`;`-separated on Windows), then restart ComfyUI.

The font folder the SVG Page node draws with is a separate key in the same file, and is not
part of the allowed-folder grant:

```json
{"fonts_folder": "M:/creative-workspace/fonts"}
```

## API

The Arm button calls these routes; scripts can call them too:

- `GET /crateutils-comfy/triggers`: armed triggers and their status.
- `POST /crateutils-comfy/triggers` `{"key", "node_id", "prompt", "extra_pnginfo"?}`: arm the trigger
  node `node_id` of an API-format `prompt`.
- `POST /crateutils-comfy/triggers/disarm` `{"key"}` or `{"all": true}`.
- `POST /crateutils-comfy/triggers/fire` `{"key"}`: one test run.
- `POST /crateutils-comfy/triggers/pause` `{"key", "paused": true|false}`.
- `GET|POST /crateutils-comfy/hook/<id>`: a Webhook Trigger's URL (needs its token).
- `GET /crateutils-comfy/runs.csv`: the run log.
- `GET /crateutils-comfy/svg/fonts`: every font in the font folder, with its family, style, weight,
  style group and the folder's signature. Empty with a note when no `fonts_folder` is set.
- `GET /crateutils-comfy/svg/font?file=<relative path>`: one font's bytes; add `&b64=1` for base64.
  Names are relative to the font folder and a path that escapes it is refused.

The other `svg/*` routes (`source`, `pending`, `render`) are the browser's side of the SVG Page
node and are not meant to be called by hand.

Armed triggers are stored in `ComfyUI/user/crateutils-comfy/triggers.json` and the run log in
`ComfyUI/user/crateutils-comfy/runs.csv` (fired at, trigger, title, kind, run, event, input files,
prompt id, status, seconds, outputs, error).

## Development

```
python -m unittest discover -s tests -v
```

The core (`schedule.py`, `watch.py`, `triggers.py`, `exporter.py`, `paths.py`, `notify.py`, `fileops.py`) has no ComfyUI
imports and is tested on its own.

## Licence

MIT
