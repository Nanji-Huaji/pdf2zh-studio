import math
from functools import lru_cache

import pymupdf


@lru_cache(maxsize=1)
def sample_pdf():
    ink = (0.09, 0.16, 0.14)
    green = (0.10, 0.43, 0.31)
    sections = [
        ("Sampling a continuous signal", "Sampling turns a continuous signal into a sequence of measurements. The interval between two measurements is the sampling period. A shorter period reveals more of the original waveform.",
         "A smooth signal and evenly spaced observations", "The curve represents the underlying signal. Each dot marks one measurement. The distance between adjacent dots is constant."),
        ("Choosing a sampling rate", "A faster sampling rate can distinguish changes that a slower rate misses. Two signals may produce the same observations if their samples are too far apart.",
         "Fewer observations of the same signal", "The underlying curve is identical to the one on the previous page. Only the distance between observations has changed."),
    ]
    with pymupdf.open() as doc:
        for index, (title, body, caption, note) in enumerate(sections):
            page = doc.new_page(width=480, height=625)
            page.insert_text((46, 56), "SIGNAL PROCESSING  /  READING NOTE", fontsize=9, color=green)
            page.draw_line((46, 70), (434, 70), color=green, width=0.8)
            page.insert_text((46, 120), title, fontname="Times-Bold", fontsize=24, color=ink)
            page.insert_textbox((46, 147, 430, 245), body, fontname="Times-Roman", fontsize=13, lineheight=1.45, color=ink)
            curve = [(58 + i * 3.6, 319 - 44 * math.sin(i / 12.5)) for i in range(101)]
            page.draw_line((58, 319), (421, 319), color=(0.65, 0.70, 0.68), width=0.7)
            page.draw_polyline(curve, color=green, width=1.8)
            for x, y in curve[::(6 if index == 0 else 16)]:
                page.draw_circle((x, y), 2.8, color=green, fill=green)
            page.insert_text((46, 400), caption, fontname="Times-Italic", fontsize=12, color=green)
            page.insert_textbox((46, 431, 430, 514), note, fontname="Times-Roman", fontsize=13, lineheight=1.45, color=ink)
            page.insert_text((46, 583), "Sampling notes", fontsize=9, color=green)
            page.insert_text((426, 583), str(index + 1), fontsize=9, color=green)
        return doc.tobytes(deflate=True)
