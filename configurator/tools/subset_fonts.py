#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""Write the page's fonts: a Latin subset of IBM Plex Sans and Mono (OFL-1.1) as WOFF2.

"Plex" is a reserved font name of that licence, and a subset is a modified version, so the files carry the names
KB Sans and KB Mono; the copyright and licence entries of the originals stay inside each file. Needs fonttools and
brotli. Usage: subset_fonts.py FOLDER_WITH_THE_TTF_FILES (then sri.py --write and bundle_offline.py)
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parent.parent / "vendor" / "ibm-plex-subset"
FONTS = {"kb-sans-400": ("IBMPlexSans-Regular", "KB Sans", "Regular"),
         "kb-sans-600": ("IBMPlexSans-SemiBold", "KB Sans", "SemiBold"),
         "kb-mono-400": ("IBMPlexMono-Regular", "KB Mono", "Regular"),
         "kb-mono-600": ("IBMPlexMono-SemiBold", "KB Mono", "SemiBold")}
# Latin with accents, punctuation, and the signs the page and the project files use.
TEXT = [*range(0x20, 0x7F), *range(0xA0, 0x180), *range(0x2010, 0x2027), 0x2032, 0x2033, 0x20AC, 0x2122, 0x3A9, 0x2126,
        *range(0x2190, 0x2195), 0x2212, 0x2248, 0x2260, 0x2264, 0x2265, 0x2713]


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    for name, (source, family, style) in FONTS.items():
        font = TTFont(Path(argv[0]) / f"{source}.ttf", recalcTimestamp=False)
        opt = subset.Options()
        opt.layout_features = ["kern", "mark", "mkmk", "tnum", "zero"]
        opt.hinting = False
        opt.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]
        sub = subset.Subsetter(opt)
        sub.populate(unicodes=TEXT)
        sub.subset(font)
        new = {1: f"{family} {style}", 2: "Regular", 3: name, 4: f"{family} {style}",
               6: f"{family.replace(' ', '')}-{style}"}
        for record in font["name"].names:
            if record.nameID in new:
                record.string = new[record.nameID]
        font.flavor = "woff2"
        font.save(OUT / f"{name}.woff2")
        print(f"subset_fonts: {name}.woff2 {(OUT / f'{name}.woff2').stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
