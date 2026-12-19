# ScreenChalk

**ScreenChalk** is a lightweight screen annotation tool for macOS — chalk for
your screen. Draw directly over anything during presentations, screen shares,
tutorials, and chart analysis. Inspired by the classic Windows freeware
[Pointofix](https://www.pointofix.de/).

Single-file Python app built on PyQt6. No Electron, no background services.

![ScreenChalk toolbar and canvas](docs/screenshot.png)

> **Note:** ScreenChalk is an independent project and is not affiliated with
> or endorsed by the authors of the original Pointofix.

## Features

- **Two modes** — *Frozen* (capture the screen as a still canvas, like the
  original Pointofix) and *Live* (transparent overlay; video and scrolling
  content keep moving underneath)
- **Drawing tools** — freehand pen, line, polyline (TradingView-style path),
  full-width horizontal/vertical line, arrow, double arrow, rectangle,
  ellipse (outline/filled), text, check / cross stamps, step-number stamps
- **Colors** — 6 vivid pen colors, black, three grays and white, plus a custom color picker, 8 neon
  highlighter colors, five pen sizes (also scales text, stamps, and numbers).
  The pen icon, filled-shape icons and size dots preview the current color
- **Editing** — eraser, clear all, undo/redo (40 steps) with
  Cmd+Z / Cmd+Shift+Z
- **Presentation** — spotlight (dim everything except the cursor area), a
  fading laser pointer, **fading ink** (strokes vanish after a few seconds),
  **whiteboard / blackboard / grid paper** backgrounds, and a **countdown
  timer**
- **Mosaic** — drag over passwords, emails or other private info to pixelate
  it before sharing (frozen mode)
- **Keyboard shortcuts** — single-key tools and colors (ZoomIt style), press
  **?** for the cheat sheet
- **Zoom / color picker** — wheel-zoom up to 8x, drag to pan, live coordinates
  and hex color readout, Shift+click copies the hex value
- **Export** — copy to clipboard, save as PNG/JPEG, one-click quick-save to
  Desktop with a timestamped filename; all exports respect the area selection
- **Pause & resume** — hide the canvas to use other apps, come back with all
  annotations intact
- **Global hotkey** — **F6** toggles: idle -> freeze & start, drawing -> pause,
  paused -> resume (requires `pynput`)
- **Multi-monitor** — the canvas opens on the screen under your cursor

## Install

```bash
pip3 install -r requirements.txt
python3 screenchalk.py
```

Requires Python 3.10+ and macOS. `pynput` is optional — without it everything
works except the F6 global hotkey.

## Permissions (first run)

macOS will require you to grant permissions to your terminal (or Python):

| Permission | Needed for |
|---|---|
| **Screen Recording** | Frozen mode, and exporting in live mode |
| **Accessibility** | F6 global hotkey (pynput) |

Both are under *System Settings -> Privacy & Security*. Restart the app after
granting.

Until Screen Recording is granted, ScreenChalk will not start drawing: the
start buttons (and F6) are disabled, an orange **!** button appears on the
strip, and the Screen Recording settings page opens. Click **!** to open it
again. The strip unlocks by itself once the permission takes effect. Without
this, macOS captures only the desktop wallpaper, and its permission dialog
would open under the full-screen canvas where it can't be clicked.

## Usage

A small floating strip appears at the top-right of your screen (drag to move,
right-click to quit):

- **snowflake** start in frozen mode &nbsp; **play** start in live mode
  &nbsp; **resume** (shown while paused)

While drawing, a narrow two-column toolbar sits on the left (drag by the
• • handle). Top to bottom: help (**?**) and Done, pen sizes, the color
button, drawing tools, editing tools, presentation tools, and capture /
export actions. The color button shows the current color; click it to open
the color panel beside the toolbar (picking a color, clicking elsewhere or
Esc closes it). The mode is chosen on the strip before you start; to switch
modes, click Done and start again. Hover any button to see its tooltip and
shortcut key.

<img src="docs/toolbar.png" alt="Toolbar" width="46">

### Keyboard shortcuts

Press **?** while drawing to show this list on screen.

| Key | Action | Key | Action |
|---|---|---|---|
| P | Pen | S | Spotlight |
| L | Line | O | Laser pointer |
| U | Polyline | Z | Zoom / color picker |
| - | Full-width line | F | Fading ink on/off |
| A | Arrow | W | Whiteboard |
| D | Double arrow | K | Blackboard |
| R | Rectangle | G | Grid paper |
| E | Ellipse | Q | Select area |
| T | Text | M | Mosaic |
| N | Step number | 1–9, 0 | Pen colors |
| V | Check mark | H | Next highlighter color |
| X | Eraser | [ / ] | Pen size −/+ (also Cmd+scroll) |
| Cmd+Z / Cmd+Shift+Z | Undo / redo | Delete | Clear all (undoable) |
| Cmd+C | Copy image | Cmd+S | Save image |
| Esc | Close color panel / help / cancel / close canvas | F6 | Start / pause / resume (global) |

### Tool notes

- **Polyline** — click to add points, double-click or right-click to
  finish, ESC to cancel, Shift snaps each segment to 45°
- **H/V line** — one click drops a horizontal line across the whole screen
  (great for support/resistance levels); Shift+click drops a vertical line
- **Text** — type, click anywhere to move the box, press Enter to place,
  ESC to cancel
- **Step numbers** — each click stamps the next number; right-click resets
  the counter
- **Shift** constrains lines/arrows to 45° steps and rectangles/ellipses to
  squares/circles
- **Area** — drag to select a region; copy/save then export only that
  region; single click clears the selection
- **Mosaic** — drag a rectangle to pixelate it (Shift: square); larger pen
  sizes give coarser blocks; undo removes it. Not available in live mode
- **Fading ink** — while on, pen strokes and shapes stay for 2.5 s then fade
  out; text and stamps stay permanent
- **Board** — click to cycle off → white → black → grid, or use W / K / G;
  exports include the board
- **Timer** — click to start/stop, scroll over the button to change the
  minutes (default 5); turns orange in the last minute and red in the last
  10 seconds

## License

MIT — see [LICENSE](LICENSE).
