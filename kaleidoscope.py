#!/usr/bin/env python3
"""
ASCII Kaleidoscope — type words, watch them bloom into mirrored patterns.
Controls:
  Any text + Enter  →  new pattern from your input
  +/-               →  zoom in/out
  s                 →  cycle through symbol sets
  a                 →  toggle animation
  q / Ctrl-C        →  quit
"""

import sys
import time
import math
import itertools
import os
import tty
import termios
import select
import threading

# ── symbol palettes ──────────────────────────────────────────────────────────
PALETTES = [
    list("@#%&*+=:;,.·"),
    list("█▓▒░│─┼╬╪╫╬"),
    list("◆◇●○■□▲△▼▽"),
    list("✦✧★☆✸✺✹✶✵✴"),
    list("♠♥♦♣♪♫♬♭♮♯"),
]

# ── ANSI helpers ──────────────────────────────────────────────────────────────
RESET  = "\x1b[0m"
HIDE   = "\x1b[?25l"
SHOW   = "\x1b[?25h"
CLEAR  = "\x1b[2J\x1b[H"

def color(r, g, b, text):
    return f"\x1b[38;2;{r};{g};{b}m{text}{RESET}"

def move(row, col):
    return f"\x1b[{row};{col}H"

def term_size():
    cols, rows = os.get_terminal_size()
    return rows, cols

# ── core maths ───────────────────────────────────────────────────────────────
def word_to_values(word):
    """Map each character to a float 0–1 based on position in the word."""
    if not word:
        return [0.5]
    return [ord(c) / 127.0 for c in word]

def pattern_value(x, y, values, t, zoom):
    """
    Compute a scalar 0–1 for grid position (x, y) by mixing the word's
    character values with sin/cos waves and the current time t.
    """
    v = 0.0
    n = len(values)
    for i, val in enumerate(values):
        freq = (i + 1) * math.pi * zoom
        phase = t * (0.3 + val * 0.5)
        v += math.sin(x * freq * val + phase) * math.cos(y * freq * (1 - val) + phase * 0.7)
    v /= n
    # fold into 0–1
    return (math.sin(v * math.pi) + 1) / 2

def get_char(value, palette):
    idx = int(value * (len(palette) - 1))
    return palette[min(idx, len(palette) - 1)]

def hue_to_rgb(h):
    """HSV (h, 1, 1) → (r, g, b), h in 0–1."""
    h6 = h * 6
    i = int(h6) % 6
    f = h6 - int(h6)
    q = 1 - f
    table = [(1,f,0),(q,1,0),(0,1,f),(0,q,1),(f,0,1),(1,0,q)]
    r, g, b = table[i]
    return int(r * 255), int(g * 255), int(b * 255)

# ── renderer ─────────────────────────────────────────────────────────────────
def render(word, t, zoom, palette_idx):
    rows, cols = term_size()
    values = word_to_values(word)
    palette = PALETTES[palette_idx % len(PALETTES)]

    # reserve bottom 2 rows for the input line
    draw_rows = rows - 2
    draw_cols = cols

    cx = draw_cols / 2
    cy = draw_rows / 2

    buf = [move(1, 1)]  # start at top-left after clear

    for row in range(1, draw_rows + 1):
        for col in range(1, draw_cols + 1):
            # Normalise to [-1, 1] then fold (kaleidoscope symmetry)
            nx = abs((col - cx) / cx)
            ny = abs((row - cy) / cy)

            v = pattern_value(nx, ny, values, t, zoom)
            ch = get_char(v, palette)

            # colour: hue driven by angle + time
            angle = math.atan2(ny + 1e-9, nx + 1e-9) / math.pi  # 0–1
            hue = (angle + v * 0.4 + t * 0.05) % 1.0
            r, g, b = hue_to_rgb(hue)

            buf.append(color(r, g, b, ch))
        buf.append("\n")

    return "".join(buf)

# ── non-blocking keyboard reader ─────────────────────────────────────────────
class KeyReader:
    def __init__(self):
        self._q = []
        self._lock = threading.Lock()
        self._fd = sys.stdin.fileno()
        self._old = termios.tcgetattr(self._fd)
        tty.setraw(self._fd)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while True:
            r, _, _ = select.select([sys.stdin], [], [], 0.05)
            if r:
                ch = sys.stdin.read(1)
                with self._lock:
                    self._q.append(ch)

    def read_all(self):
        with self._lock:
            keys, self._q = self._q[:], []
        return keys

    def restore(self):
        termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)

# ── main loop ────────────────────────────────────────────────────────────────
def main():
    word        = "kaleidoscope"
    zoom        = 1.0
    palette_idx = 0
    animated    = True
    t           = 0.0
    input_buf   = ""
    fps         = 20

    reader = KeyReader()
    sys.stdout.write(HIDE + CLEAR)
    sys.stdout.flush()

    try:
        while True:
            t_start = time.monotonic()

            # ── process keys ─────────────────────────────────────
            for key in reader.read_all():
                if key in ("\x03", "\x04", "q", "Q"):
                    raise KeyboardInterrupt
                elif key == "\r":          # Enter → commit word
                    if input_buf.strip():
                        word = input_buf.strip()
                    input_buf = ""
                elif key == "\x7f":        # Backspace
                    input_buf = input_buf[:-1]
                elif key == "+":
                    zoom = min(zoom + 0.1, 4.0)
                elif key == "-":
                    zoom = max(zoom - 0.1, 0.2)
                elif key == "s":
                    palette_idx = (palette_idx + 1) % len(PALETTES)
                elif key == "a":
                    animated = not animated
                elif key.isprintable():
                    input_buf += key

            # ── draw ─────────────────────────────────────────────
            frame = render(word if not input_buf else input_buf, t, zoom, palette_idx)
            rows, cols = term_size()

            # status bar
            anim_label = "LIVE" if animated else "PAUSED"
            status = (
                f" word: \x1b[1m{word}\x1b[0m"
                f"  |  zoom: {zoom:.1f}"
                f"  |  palette: {palette_idx+1}/{len(PALETTES)}"
                f"  |  [{anim_label}]"
                f"  |  [+/-] zoom  [s] symbols  [a] pause  [q] quit"
            )
            input_line = f"\x1b[{rows};1H\x1b[2K type a word: \x1b[1m{input_buf}\x1b[0m▏"
            status_line = f"\x1b[{rows-1};1H\x1b[2K{status}"

            sys.stdout.write(CLEAR + frame + status_line + input_line)
            sys.stdout.flush()

            if animated:
                t += 1.0 / fps

            # ── pace to target fps ────────────────────────────────
            elapsed = time.monotonic() - t_start
            sleep = max(0, 1.0 / fps - elapsed)
            time.sleep(sleep)

    except KeyboardInterrupt:
        pass
    finally:
        reader.restore()
        sys.stdout.write(SHOW + CLEAR)
        sys.stdout.flush()
        print("Goodbye!")

if __name__ == "__main__":
    main()
