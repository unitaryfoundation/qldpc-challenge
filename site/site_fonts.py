"""The site's three font families, served from the site itself (issue #14060).

Shared with the Decoder and Synthesis Challenges' site builders, same maintainers.
The repository takes no binary files, so the fonts are not committed. The deploy downloads each file once,
at a versioned address, checks it against the SHA-256 pinned here and publishes it with the pages; a reader's
browser asks no other server for them. A build without them (the default, so a local build needs no network)
uses the reader's system fonts. Manrope, Space Grotesk and Space Mono are under the SIL Open Font License 1.1,
which asks for its text and the copyright notices with every copy: fonts-OFL.txt, published as fonts/OFL.txt.
"""

import hashlib
import http.client
import pathlib
import time
import urllib.request

LICENCE = pathlib.Path(__file__).resolve().parent / "fonts-OFL.txt"
_GSTATIC = "https://fonts.gstatic.com/s/"
# The characters each subset covers, as Google Fonts splits them: a browser loads a subset only when a page uses it.
_RANGES = {
    "latin": "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,"
    "U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD",
    "latin-ext": "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,"
    "U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,U+A720-A7FF",
    "greek": "U+0370-0377,U+037A-037F,U+0384-038A,U+038C,U+038E-03A1,U+03A3-03FF",
}
# (published name, family, weights, subset, path below _GSTATIC, SHA-256). A range of weights is a variable font.
FONTS = (
    (
        "manrope-latin.woff2",
        "Manrope",
        "400 700",
        "latin",
        "manrope/v23/xn7gYHE41ni1AdIRggexSvfedN4.woff2",
        "8bd97e6bbbc1f602a8f791530eed1064c9a357d5731bbc76e3fc587fb068728f",
    ),
    (
        "manrope-latin-ext.woff2",
        "Manrope",
        "400 700",
        "latin-ext",
        "manrope/v23/xn7gYHE41ni1AdIRggmxSvfedN62Zw.woff2",
        "27eccb1f8944bc26f6511601bac9284786feb5e5bbb0c8035ff09ac63aaf7c52",
    ),
    (
        "manrope-greek.woff2",
        "Manrope",
        "400 700",
        "greek",
        "manrope/v23/xn7gYHE41ni1AdIRggSxSvfedN62Zw.woff2",
        "6b478f45d63e18352735fd427e92ae4704800a998ec3337c01b59e4f6ef87d44",
    ),
    (
        "space-grotesk-latin.woff2",
        "Space Grotesk",
        "500 700",
        "latin",
        "spacegrotesk/v22/V8mDoQDjQSkFtoMM3T6r8E7mPbF4C_k3HqU.woff2",
        "a0d054c4af557de20afd6ca59f47ab353bcaec49c63ff04b6c9d39d0f8910557",
    ),
    (
        "space-grotesk-latin-ext.woff2",
        "Space Grotesk",
        "500 700",
        "latin-ext",
        "spacegrotesk/v22/V8mDoQDjQSkFtoMM3T6r8E7mPb94C_k3HqUtEw.woff2",
        "054c266fbb441ee059365dba0885d206f67ca05b375de869b88e02ebfccc9b9d",
    ),
    (
        "space-mono-latin.woff2",
        "Space Mono",
        "400",
        "latin",
        "spacemono/v17/i7dPIFZifjKcF5UAWdDRYEF8RXi4EwQ.woff2",
        "e0c8e616bda27642f4c3cebaecff6525d901e73afc8a227cbbb0f2af4810f300",
    ),
    (
        "space-mono-latin-ext.woff2",
        "Space Mono",
        "400",
        "latin-ext",
        "spacemono/v17/i7dPIFZifjKcF5UAWdDRYE98RXi4EwSsbg.woff2",
        "b4f90459adf4851575a46d9a492c17ee34c97fe40d56979521de67d1ee77d75a",
    ),
    (
        "space-mono-bold-latin.woff2",
        "Space Mono",
        "700",
        "latin",
        "spacemono/v17/i7dMIFZifjKcF5UAWdDRaPpZUFWaHi6WZ3Q.woff2",
        "af7cf6d2b897ec453acdcdacde4e9bcc8410718af5914de865b453e09f10eebc",
    ),
    (
        "space-mono-bold-latin-ext.woff2",
        "Space Mono",
        "700",
        "latin-ext",
        "spacemono/v17/i7dMIFZifjKcF5UAWdDRaPpZUFuaHi6WZ3S_Yg.woff2",
        "512458b32bf452ac0e4b33fd6277bf4f07821acefb59db2d1498aa107679a1a6",
    ),
)


def _download(url):
    for wait in (2, 8, None):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.read()
        except (OSError, http.client.HTTPException):  # the second: a response cut short
            if wait is None:
                raise
            time.sleep(wait)


def write_fonts(docs, download=_download):
    """Download every font into ``docs``/fonts. A file that does not match its pin stops the build."""
    folder = pathlib.Path(docs) / "fonts"
    folder.mkdir(parents=True, exist_ok=True)
    for name, _, _, _, path, sha256 in FONTS:
        data = download(_GSTATIC + path)
        if hashlib.sha256(data).hexdigest() != sha256:
            raise SystemExit(f"font {name}: the download does not match its pinned SHA-256")
        (folder / name).write_bytes(data)
    (folder / "OFL.txt").write_bytes(LICENCE.read_bytes())


def font_css():
    """Return the @font-face rules for the files write_fonts publishes, relative to style.css."""
    return "/* Manrope, Space Grotesk and Space Mono: SIL Open Font License 1.1, fonts/OFL.txt */\n" + "".join(
        f"@font-face{{font-family:'{family}';font-style:normal;font-weight:{weight};font-display:swap;"
        f"src:url(fonts/{name}) format('woff2');unicode-range:{_RANGES[subset]}}}\n"
        for name, family, weight, subset, _, _ in FONTS
    )
