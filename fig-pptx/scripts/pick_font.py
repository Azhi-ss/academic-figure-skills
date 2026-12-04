#!/usr/bin/env python3
"""Pick an installed font that matches the figure's lettering.

Does not fall back to another style. A comic figure stays on a comic family.
When --cjk is set, Latin-only families such as Liberation Sans are skipped.
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

# First installed name wins. Order is the preference for that lettering.
COMIC_PACKAGE = "fonts-comic-neue"
STYLES = {
    "comic": ["Comic Neue", "Comic Sans MS", "Chalkboard SE", "Chalkboard"],
    "hand": ["Patrick Hand", "Caveat", "Comic Neue", "Bradley Hand", "Snell Roundhand", "Chalkboard SE"],
    "technical": [
        "Liberation Sans", "DejaVu Sans", "Helvetica Neue", "Arial",
        "Avenir Next", "Microsoft YaHei", "Noto Sans CJK SC",
    ],
    "serif": ["Liberation Serif", "DejaVu Serif", "Times New Roman", "Georgia", "Times"],
}

# Used only with --cjk. Latin-only families are not candidates.
CJK_BY_STYLE = {
    "technical": [
        "Noto Sans CJK SC", "Noto Sans CJK", "Source Han Sans SC", "Source Han Sans", "Noto Sans SC",
        "WenQuanYi Micro Hei", "WenQuanYi Zen Hei", "Droid Sans Fallback",
        "PingFang SC", "Hiragino Sans GB", "Heiti SC", "Microsoft YaHei", "SimHei", "Arial Unicode MS",
    ],
    "serif": [
        "Noto Serif CJK SC", "Noto Serif CJK", "Source Han Serif SC", "Source Han Serif", "Noto Serif SC",
        "Songti SC", "STSong", "SimSun",
    ],
    "comic": ["Kaiti SC", "STKaiti", "YouYuan"],
    "hand": ["Kaiti SC", "STKaiti", "YouYuan"],
}


def has_cjk(text: str) -> bool:
    return any(
        "\u3400" <= ch <= "\u9fff"
        or "\uf900" <= ch <= "\ufaff"
        or "\U00020000" <= ch <= "\U0002ceaf"
        for ch in text
    )


def is_cjk_family(name: str) -> bool:
    key = name.lower()
    tokens = (
        "cjk", "source han", "noto sans sc", "noto serif sc", "wenquanyi", "droid sans fallback",
        "pingfang", "hiragino", "heiti", "songti", "stsong", "stkaiti", "kaiti",
        "yahei", "simhei", "simsun", "youyuan", "arial unicode",
    )
    return any(token in key for token in tokens)


EXTRA_BIN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")

_KNOWN_FONT_STEMS: dict[str, list[str]] = {
    "helveticaneue": ["Helvetica Neue"],
    "helvetica": ["Helvetica"],
    "arial": ["Arial"],
    "arialunicode": ["Arial Unicode MS"],
    "avenirnext": ["Avenir Next"],
    "pingfang": ["PingFang SC"],
    "hiraginosansgb": ["Hiragino Sans GB"],
    "stheiti": ["Heiti SC"],
    "songti": ["Songti SC"],
    "stsong": ["STSong"],
    "kaiti": ["Kaiti SC"],
    "stkaiti": ["STKaiti"],
    "comicsansms": ["Comic Sans MS"],
    "comicneue": ["Comic Neue"],
    "chalkboardse": ["Chalkboard SE"],
    "chalkboard": ["Chalkboard"],
    "bradleyhand": ["Bradley Hand"],
    "snellroundhand": ["Snell Roundhand"],
    "timesnewroman": ["Times New Roman"],
    "times": ["Times"],
    "georgia": ["Georgia"],
    "liberationsans": ["Liberation Sans"],
    "liberationserif": ["Liberation Serif"],
    "dejavusans": ["DejaVu Sans"],
    "dejavuserif": ["DejaVu Serif"],
    "notosanscjk": ["Noto Sans CJK SC", "Noto Sans CJK"],
    "notoserifcjk": ["Noto Serif CJK SC", "Noto Serif CJK"],
    "msyh": ["Microsoft YaHei"],
    "simhei": ["SimHei"],
    "simsun": ["SimSun"],
}


def _find_fc_list() -> str | None:
    found = shutil.which("fc-list")
    if found:
        return found
    for directory in EXTRA_BIN_DIRS:
        candidate = Path(directory) / "fc-list"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _parse_sfnt_name_table(data: bytes, offset: int) -> list[str]:
    """Extract font family names (nameID 1 & 16) from one SFNT face in pure stdlib."""

    names: list[str] = []
    if offset + 12 > len(data):
        return names
    num_tables = struct.unpack_from(">H", data, offset + 4)[0]
    name_off = name_len = 0
    for i in range(num_tables):
        rec = offset + 12 + i * 16
        if rec + 16 > len(data):
            break
        tag = data[rec : rec + 4]
        if tag == b"name":
            name_off, name_len = struct.unpack_from(">II", data, rec + 8)
            break
    if not name_off or name_off + 6 > len(data):
        return names
    count, str_offset = struct.unpack_from(">HH", data, name_off + 2)
    storage = name_off + str_offset
    for i in range(count):
        rec = name_off + 6 + i * 12
        if rec + 12 > len(data):
            break
        plat_id, _enc_id, _lang_id, name_id, length, off = struct.unpack_from(">HHHHHH", data, rec)
        if name_id not in (1, 16):
            continue
        start = storage + off
        end = start + length
        if end > len(data):
            continue
        raw = data[start:end]
        try:
            if plat_id in (0, 3):
                val = raw.decode("utf-16-be", errors="ignore").strip()
            else:
                val = raw.decode("latin-1", errors="ignore").strip()
        except Exception:
            continue
        if val and val not in names:
            names.append(val)
    return names


def _read_font_file_families(path: Path) -> list[str]:
    names: list[str] = []
    try:
        with path.open("rb") as fh:
            head = fh.read(12)
            if len(head) < 12:
                return names
            if head[:4] == b"ttcf":
                num_fonts = struct.unpack_from(">I", head, 8)[0]
                fh.seek(0)
                data = fh.read(min(path.stat().st_size, 4 * 1024 * 1024))
                for idx in range(min(num_fonts, 16)):
                    off_pos = 12 + idx * 4
                    if off_pos + 4 > len(data):
                        break
                    face_off = struct.unpack_from(">I", data, off_pos)[0]
                    for n in _parse_sfnt_name_table(data, face_off):
                        if n not in names:
                            names.append(n)
            elif head[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                fh.seek(0)
                data = fh.read(min(path.stat().st_size, 2 * 1024 * 1024))
                names.extend(_parse_sfnt_name_table(data, 0))
    except OSError:
        return names
    return names


def _system_font_dirs() -> list[Path]:
    if sys.platform == "darwin":
        return [
            Path("/System/Library/Fonts"),
            Path("/System/Library/Fonts/Supplemental"),
            Path("/Library/Fonts"),
            Path.home() / "Library" / "Fonts",
        ]
    if sys.platform.startswith("win"):
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        dirs = [windir / "Fonts"]
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
        return dirs
    return [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path.home() / ".local" / "share" / "fonts",
        Path.home() / ".fonts",
    ]


def scan_system_font_families(font_dirs: list[Path] | None = None) -> list[str]:
    """Scan OS font directories directly without requiring fontconfig/fc-list."""

    fams: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        cleaned = name.strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            fams.append(cleaned)

    exts = {".ttf", ".otf", ".ttc", ".otc"}
    for root in (font_dirs if font_dirs is not None else _system_font_dirs()):
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                p = Path(dirpath) / fname
                if p.suffix.lower() not in exts:
                    continue
                stem_key = "".join(ch for ch in p.stem.lower() if ch.isalnum())
                for mapped in _KNOWN_FONT_STEMS.get(stem_key, []):
                    add(mapped)
                for embedded in _read_font_file_families(p):
                    add(embedded)
                add(p.stem.replace("_", " ").replace("-", " "))
    return fams


def installed_families():
    fc_list = _find_fc_list()
    if fc_list:
        try:
            raw = subprocess.check_output([fc_list, ":", "family"], text=True, errors="replace")
            fams = []
            seen = set()
            for line in raw.splitlines():
                for part in line.split(","):
                    part = part.strip()
                    key = part.lower()
                    if part and key not in seen:
                        seen.add(key)
                        fams.append(part)
            if fams:
                return fams
        except (OSError, subprocess.CalledProcessError):
            pass
    fams = scan_system_font_families()
    if not fams:
        sys.exit("未找到 fc-list 且系统字体目录扫描为空，无法核对已安装字体。")
    return fams


def names_for(style: str, require_cjk: bool = False) -> list[str]:
    names = STYLES.get(style)
    if names is None:
        sys.exit(f"未知风格 {style}。可用: {', '.join(STYLES)}")
    if not require_cjk:
        return list(names)
    preferred = list(CJK_BY_STYLE.get(style, []))
    extra = [name for name in names if is_cjk_family(name) and name not in preferred]
    return preferred + extra


def choose(style: str, families: list[str], require_cjk: bool = False) -> str:
    names = names_for(style, require_cjk=require_cjk)
    have = {name.lower(): name for name in families}
    for name in names:
        if name.lower() in have:
            return have[name.lower()]
    if require_cjk:
        wanted = "、".join(names) if names else "带 CJK 的同风格字体"
        installed = "\n".join(families)
        sys.exit(
            f"风格 {style} 含中文，需要这些字体之一: {wanted}\n"
            "不能改用另一类字体，也不能先落到 Liberation Sans / DejaVu 等西文家族。\n"
            f"已安装字体:\n{installed}"
        )
    wanted = "、".join(names)
    installed = "\n".join(families)
    hint = ""
    if style == "comic":
        if sys.platform == "darwin":
            hint = "\n提示: macOS 可执行 `brew install --cask font-comic-neue` 安装。"
        elif sys.platform.startswith("linux"):
            hint = "\n提示: Debian/Ubuntu 可执行 `sudo apt-get install -y fonts-comic-neue` 或加 `--install-missing`。"
    sys.exit(f"风格 {style} 需要这些字体之一: {wanted}{hint}\n已安装字体:\n{installed}")


def install_comic():
    if not sys.platform.startswith("linux"):
        sys.exit("仅支持在 Linux (apt-get) 上自动安装 fonts-comic-neue。")
    subprocess.check_call(["sudo", "apt-get", "install", "-y", COMIC_PACKAGE])


def self_check():
    assert choose("comic", ["Liberation Sans", "Comic Neue"]) == "Comic Neue"
    assert choose("comic", ["Liberation Sans", "Comic Sans MS"]) == "Comic Sans MS"
    assert choose("technical", ["DejaVu Sans"]) == "DejaVu Sans"
    assert choose("technical", ["Helvetica Neue", "Arial"]) == "Helvetica Neue"
    assert choose("technical", ["Liberation Sans", "Noto Sans CJK SC"], require_cjk=True) == "Noto Sans CJK SC"
    assert choose("technical", ["Liberation Sans", "WenQuanYi Micro Hei"], require_cjk=True) == "WenQuanYi Micro Hei"
    assert choose("technical", ["Helvetica Neue", "PingFang SC"], require_cjk=True) == "PingFang SC"
    assert has_cjk("测试") and not has_cjk("Hello")
    try:
        choose("comic", ["Liberation Sans"])
    except SystemExit as exc:
        assert "Comic Neue" in str(exc)
    else:
        raise AssertionError("comic must not fall back to a sans")
    try:
        choose("technical", ["Liberation Sans", "DejaVu Sans"], require_cjk=True)
    except SystemExit as exc:
        assert "CJK" in str(exc)
    else:
        raise AssertionError("technical --cjk must not fall back to Liberation Sans")
    print("self-check ok")


def main(argv):
    parser = argparse.ArgumentParser(description="按画面字选已安装字体")
    parser.add_argument("--style", choices=sorted(STYLES))
    parser.add_argument(
        "--cjk",
        action="store_true",
        help="文字含中文时必须选到带 CJK 的家族，不先落到西文无衬线",
    )
    parser.add_argument(
        "--install-missing",
        action="store_true",
        help="仅在 Linux 上缺少 Comic Neue 时尝试 apt-get 安装",
    )
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)
    if args.self_check:
        self_check()
        return
    if not args.style:
        sys.exit("用法: pick_font.py --style comic|hand|technical|serif [--cjk]")
    families = installed_families()
    if (
        args.install_missing
        and args.style == "comic"
        and "comic neue" not in {name.lower() for name in families}
    ):
        install_comic()
        families = installed_families()
    print(choose(args.style, families, require_cjk=args.cjk))


if __name__ == "__main__":
    main(sys.argv[1:])
