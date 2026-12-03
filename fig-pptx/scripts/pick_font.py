#!/usr/bin/env python3
"""Pick an installed font that matches the figure's lettering.

Does not fall back to another style. A comic figure stays on a comic family.
When --cjk is set, Latin-only families such as Liberation Sans are skipped.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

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


def installed_families():
    try:
        raw = subprocess.check_output(["fc-list", ":", "family"], text=True, errors="replace")
    except FileNotFoundError:
        sys.exit("需要 fontconfig 的 fc-list 才能核对字体。")
    fams = []
    seen = set()
    for line in raw.splitlines():
        for part in line.split(","):
            part = part.strip()
            key = part.lower()
            if part and key not in seen:
                seen.add(key)
                fams.append(part)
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
