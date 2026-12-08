#!/usr/bin/env python3
"""Local OCR text detection + deterministic local background erasure for fig-pptx.

Replaces fragile image-generation text erasure on solid/card-based academic figures:
1. Detects text bounding boxes and strings directly from source.png via:
   - macOS Vision framework (zero third-party Python deps, via cached Swift helper)
   - RapidOCR (cross-platform Python fallback)
   - Tesseract CLI (cross-platform CLI fallback)
   - boxes-json (precomputed boxes for testing/offline pipelines)
2. Optionally aligns OCR strings against FigureSpec visible_text (--spec) so
   math symbols / Greek letters / typos are corrected automatically without
   manual "TODO" filling.
3. Deterministically erases each text box to produce clean.png:
   - Uniform border ring (p90 Chebyshev deviation <= threshold): flat median fill
     (zero distortion, zero pixel drift on cards/icons/arrows).
   - Non-uniform border ring (line-crossing / gradient): stroke-mask local
     boundary interpolation so underlying borders/lines stay intact.
4. Emits layout.json ready for layout_guard.py --strict and compose_pptx.py.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


SWIFT_HELPER_SOURCE = r'''
import Foundation
import Vision
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

struct OCRBox: Codable {
    var text: String
    var confidence: Double
    var bbox: [Int]
}

struct OCRResult: Codable {
    var width: Int
    var height: Int
    var boxes: [OCRBox]
}

struct EraseInputBox: Codable {
    var bbox: [Int]
}

struct EraseBoxMeta: Codable {
    var color: String
    var bg_hex: String
    var ring_p90_dev: Double
    var mode: String
}

struct EraseResult: Codable {
    var width: Int
    var height: Int
    var boxes: [EraseBoxMeta]
}

func fail(_ msg: String) -> Never {
    fputs("Error: \(msg)\n", stderr)
    exit(2)
}

func loadCGImage(path: String) -> CGImage {
    let url = URL(fileURLWithPath: path)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
          let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
        fail("Failed to load image: \(path)")
    }
    return img
}

func runOCR(imagePath: String, langs: [String]) {
    let cgImg = loadCGImage(path: imagePath)
    let w = cgImg.width
    let h = cgImg.height
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = true
    if !langs.isEmpty {
        req.recognitionLanguages = langs
    }
    let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
    do {
        try handler.perform([req])
    } catch {
        fail("Vision OCR failed: \(error.localizedDescription)")
    }
    var boxes: [OCRBox] = []
    for obs in (req.results ?? []) {
        guard let cand = obs.topCandidates(1).first else { continue }
        let s = cand.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty { continue }
        let bb = obs.boundingBox
        let x0 = max(0, Int(floor(bb.origin.x * Double(w))))
        let y0 = max(0, Int(floor((1.0 - bb.origin.y - bb.size.height) * Double(h))))
        let x1 = min(w, Int(ceil((bb.origin.x + bb.size.width) * Double(w))))
        let y1 = min(h, Int(ceil((1.0 - bb.origin.y) * Double(h))))
        let bw = max(1, x1 - x0)
        let bh = max(1, y1 - y0)
        boxes.append(OCRBox(text: s, confidence: Double(cand.confidence), bbox: [x0, y0, bw, bh]))
    }
    let out = OCRResult(width: w, height: h, boxes: boxes)
    let enc = JSONEncoder()
    enc.outputFormatting = [.withoutEscapingSlashes]
    guard let data = try? enc.encode(out), let str = String(data: data, encoding: .utf8) else {
        fail("Failed to encode OCR JSON")
    }
    print(str)
}

func medianInt(_ arr: inout [Int]) -> Int {
    guard !arr.isEmpty else { return 255 }
    arr.sort()
    return arr[arr.count / 2]
}

func hexColor(_ r: Int, _ g: Int, _ b: Int) -> String {
    let cr = max(0, min(255, r))
    let cg = max(0, min(255, g))
    let cb = max(0, min(255, b))
    return String(format: "#%02x%02x%02x", cr, cg, cb)
}

func runErase(imagePath: String, boxesPath: String, outCleanPath: String, pad: Int, ringWidth: Int, uniformThresh: Double) {
    let cgImg = loadCGImage(path: imagePath)
    let w = cgImg.width
    let h = cgImg.height
    let bytesPerPixel = 4
    let bytesPerRow = w * bytesPerPixel
    var srcBuf = [UInt8](repeating: 0, count: h * bytesPerRow)
    let cs = CGColorSpaceCreateDeviceRGB()
    let bitmapInfo = CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue
    guard let ctx = CGContext(
        data: &srcBuf,
        width: w,
        height: h,
        bitsPerComponent: 8,
        bytesPerRow: bytesPerRow,
        space: cs,
        bitmapInfo: bitmapInfo
    ) else {
        fail("Failed to create CGContext")
    }
    ctx.draw(cgImg, in: CGRect(x: 0, y: 0, width: w, height: h))
    var outBuf = srcBuf

    guard let rawData = try? Data(contentsOf: URL(fileURLWithPath: boxesPath)),
          let inBoxes = try? JSONDecoder().decode([EraseInputBox].self, from: rawData) else {
        fail("Failed to read boxes JSON: \(boxesPath)")
    }

    // Build occupancy grid so border-ring sampling skips pixels belonging to other text boxes.
    var occ = [UInt8](repeating: 0, count: w * h)
    for b in inBoxes {
        if b.bbox.count < 4 { continue }
        let x0 = max(0, b.bbox[0])
        let y0 = max(0, b.bbox[1])
        let x1 = min(w - 1, b.bbox[0] + b.bbox[2] - 1)
        let y1 = min(h - 1, b.bbox[1] + b.bbox[3] - 1)
        if x1 < x0 || y1 < y0 { continue }
        for y in y0...y1 {
            let rowOff = y * w
            for x in x0...x1 {
                occ[rowOff + x] = 1
            }
        }
    }

    var metas: [EraseBoxMeta] = []
    for b in inBoxes {
        guard b.bbox.count >= 4 else { continue }
        let bx = max(0, b.bbox[0])
        let by = max(0, b.bbox[1])
        let bw = max(1, min(w - bx, b.bbox[2]))
        let bh = max(1, min(h - by, b.bbox[3]))

        let ex0 = max(0, bx - pad)
        let ey0 = max(0, by - pad)
        let ex1 = min(w - 1, bx + bw - 1 + pad)
        let ey1 = min(h - 1, by + bh - 1 + pad)

        let rx0 = max(0, ex0 - ringWidth)
        let ry0 = max(0, ey0 - ringWidth)
        let rx1 = min(w - 1, ex1 + ringWidth)
        let ry1 = min(h - 1, ey1 + ringWidth)

        var ringR: [Int] = []
        var ringG: [Int] = []
        var ringB: [Int] = []
        var ringA: [Int] = []
        var ringAllR: [Int] = []
        var ringAllG: [Int] = []
        var ringAllB: [Int] = []
        var ringAllA: [Int] = []

        for y in ry0...ry1 {
            for x in rx0...rx1 {
                if x >= ex0 && x <= ex1 && y >= ey0 && y <= ey1 {
                    continue
                }
                let off = (y * w + x) * 4
                let a = Int(srcBuf[off + 3])
                let r = a > 0 ? min(255, Int(srcBuf[off]) * 255 / a) : 0
                let g = a > 0 ? min(255, Int(srcBuf[off + 1]) * 255 / a) : 0
                let bl = a > 0 ? min(255, Int(srcBuf[off + 2]) * 255 / a) : 0
                ringAllR.append(r)
                ringAllG.append(g)
                ringAllB.append(bl)
                ringAllA.append(a)
                if occ[y * w + x] == 0 {
                    ringR.append(r)
                    ringG.append(g)
                    ringB.append(bl)
                    ringA.append(a)
                }
            }
        }
        if ringA.isEmpty {
            ringR = ringAllR
            ringG = ringAllG
            ringB = ringAllB
            ringA = ringAllA
        }
        var copyA = ringA
        let ma = copyA.isEmpty ? 255 : medianInt(&copyA)
        var sortedA = ringA.sorted()
        let p90A: Int = sortedA.isEmpty ? 255 : sortedA[min(sortedA.count - 1, Int(0.90 * Double(sortedA.count)))]
        var aDevs = ringA.map { abs($0 - ma) }.sorted()
        let p95ADev: Double = aDevs.isEmpty ? 0.0 : Double(aDevs[min(aDevs.count - 1, Int(0.95 * Double(aDevs.count)))])

        var opaqueR: [Int] = []
        var opaqueG: [Int] = []
        var opaqueB: [Int] = []
        for i in 0..<ringA.count {
            if ringA[i] > 16 {
                opaqueR.append(ringR[i])
                opaqueG.append(ringG[i])
                opaqueB.append(ringB[i])
            }
        }
        var copyR = opaqueR.isEmpty ? ringR : opaqueR
        var copyG = opaqueG.isEmpty ? ringG : opaqueG
        var copyB = opaqueB.isEmpty ? ringB : opaqueB
        let mr = copyR.isEmpty ? 255 : medianInt(&copyR)
        let mg = copyG.isEmpty ? 255 : medianInt(&copyG)
        let mb = copyB.isEmpty ? 255 : medianInt(&copyB)

        let isTransparentBg = (ma <= 16 && p90A <= 48)
        var devs: [Int] = []
        if !isTransparentBg {
            let refR = opaqueR.isEmpty ? ringR : opaqueR
            let refG = opaqueG.isEmpty ? ringG : opaqueG
            let refB = opaqueB.isEmpty ? ringB : opaqueB
            devs.reserveCapacity(refR.count)
            for i in 0..<refR.count {
                let d = max(abs(refR[i] - mr), max(abs(refG[i] - mg), abs(refB[i] - mb)))
                devs.append(d)
            }
            devs.sort()
        }
        let p90Dev: Double = devs.isEmpty ? 0.0 : Double(devs[min(devs.count - 1, Int(0.90 * Double(devs.count)))])
        let p95Dev: Double = devs.isEmpty ? 0.0 : Double(devs[min(devs.count - 1, Int(0.95 * Double(devs.count)))])
        let maxDev: Double = devs.isEmpty ? 0.0 : Double(devs[devs.count - 1])
        let isVerticalBox = Double(bh) > Double(bw) * 1.4

        // Sample foreground text color from visible high-contrast or high-alpha pixels inside original bbox.
        var fgPixels: [(Int, Int, Int, Int)] = []
        let bx1 = min(w - 1, bx + bw - 1)
        let by1 = min(h - 1, by + bh - 1)
        for y in by...by1 {
            for x in bx...bx1 {
                let off = (y * w + x) * 4
                let a = Int(srcBuf[off + 3])
                if a < 48 { continue }
                let r = min(255, Int(srcBuf[off]) * 255 / a)
                let g = min(255, Int(srcBuf[off + 1]) * 255 / a)
                let bl = min(255, Int(srcBuf[off + 2]) * 255 / a)
                if isTransparentBg {
                    fgPixels.append((a, r, g, bl))
                } else {
                    let d = max(abs(r - mr), max(abs(g - mg), abs(bl - mb)))
                    if d >= 24 {
                        fgPixels.append((d, r, g, bl))
                    }
                }
            }
        }
        var fgHex = "#1e293b"
        if !fgPixels.isEmpty {
            fgPixels.sort { $0.0 < $1.0 }
            let startIdx = Int(Double(fgPixels.count) * 0.65)
            var fr: [Int] = []
            var fg: [Int] = []
            var fb: [Int] = []
            for i in startIdx..<fgPixels.count {
                fr.append(fgPixels[i].1)
                fg.append(fgPixels[i].2)
                fb.append(fgPixels[i].3)
            }
            fgHex = hexColor(medianInt(&fr), medianInt(&fg), medianInt(&fb))
        }

        let mode: String
        let bgHexOut: String
        if isTransparentBg {
            mode = "transparent"
            bgHexOut = "transparent"
            for y in ey0...ey1 {
                for x in ex0...ex1 {
                    let off = (y * w + x) * 4
                    outBuf[off] = 0
                    outBuf[off + 1] = 0
                    outBuf[off + 2] = 0
                    outBuf[off + 3] = 0
                }
            }
        } else if p95Dev <= uniformThresh && maxDev <= 70.0 && p95ADev <= 24.0 && !isVerticalBox {
            mode = "solid"
            bgHexOut = hexColor(mr, mg, mb)
            let ua = UInt8(max(0, min(255, ma)))
            let ur = UInt8(max(0, min(255, mr * Int(ua) / 255)))
            let ug = UInt8(max(0, min(255, mg * Int(ua) / 255)))
            let ub = UInt8(max(0, min(255, mb * Int(ua) / 255)))
            for y in ey0...ey1 {
                for x in ex0...ex1 {
                    let off = (y * w + x) * 4
                    outBuf[off] = ur
                    outBuf[off + 1] = ug
                    outBuf[off + 2] = ub
                    outBuf[off + 3] = ua
                }
            }
        } else {
            mode = "inpaint"
            bgHexOut = hexColor(mr, mg, mb)
            let ew = ex1 - ex0 + 1
            let eh = ey1 - ey0 + 1
            var interpR = [Double](repeating: Double(mr * ma) / 255.0, count: ew * eh)
            var interpG = [Double](repeating: Double(mg * ma) / 255.0, count: ew * eh)
            var interpB = [Double](repeating: Double(mb * ma) / 255.0, count: ew * eh)
            var interpA = [Double](repeating: Double(ma), count: ew * eh)
            var stroke = [UInt8](repeating: 0, count: ew * eh)

            // Premultiplied RGBA inverse-distance boundary interpolation preserves transparent alpha edges cleanly.
            let lx = max(0, ex0 - 1)
            let rx = min(w - 1, ex1 + 1)
            let ty = max(0, ey0 - 1)
            let byEdge = min(h - 1, ey1 + 1)

            for ly in 0..<eh {
                let y = ey0 + ly
                let offL = (y * w + lx) * 4
                let offR = (y * w + rx) * 4
                for lxIdx in 0..<ew {
                    let x = ex0 + lxIdx
                    let offT = (ty * w + x) * 4
                    let offB = (byEdge * w + x) * 4

                    let wL = 1.0 / Double(lxIdx + 1)
                    let wR = 1.0 / Double(ew - lxIdx)
                    let wT = 1.0 / Double(ly + 1)
                    let wB = 1.0 / Double(eh - ly)
                    let wSum = wL + wR + wT + wB

                    let ir = (wL * Double(srcBuf[offL]) + wR * Double(srcBuf[offR]) + wT * Double(srcBuf[offT]) + wB * Double(srcBuf[offB])) / wSum
                    let ig = (wL * Double(srcBuf[offL + 1]) + wR * Double(srcBuf[offR + 1]) + wT * Double(srcBuf[offT + 1]) + wB * Double(srcBuf[offB + 1])) / wSum
                    let ib = (wL * Double(srcBuf[offL + 2]) + wR * Double(srcBuf[offR + 2]) + wT * Double(srcBuf[offT + 2]) + wB * Double(srcBuf[offB + 2])) / wSum
                    let ia = (wL * Double(srcBuf[offL + 3]) + wR * Double(srcBuf[offR + 3]) + wT * Double(srcBuf[offT + 3]) + wB * Double(srcBuf[offB + 3])) / wSum

                    let idx = ly * ew + lxIdx
                    interpR[idx] = ir
                    interpG[idx] = ig
                    interpB[idx] = ib
                    interpA[idx] = ia

                    let off = (y * w + x) * 4
                    let d = max(
                        max(abs(Double(srcBuf[off]) - ir), abs(Double(srcBuf[off + 1]) - ig)),
                        max(abs(Double(srcBuf[off + 2]) - ib), abs(Double(srcBuf[off + 3]) - ia))
                    )
                    if d >= 22.0 {
                        stroke[idx] = 1
                    }
                }
            }
            var dilated = stroke
            for ly in 0..<eh {
                for lxIdx in 0..<ew {
                    if stroke[ly * ew + lxIdx] == 1 {
                        for dy in -1...1 {
                            let ny = ly + dy
                            if ny < 0 || ny >= eh { continue }
                            for dx in -1...1 {
                                let nx = lxIdx + dx
                                if nx < 0 || nx >= ew { continue }
                                dilated[ny * ew + nx] = 1
                            }
                        }
                    }
                }
            }
            for ly in 0..<eh {
                let y = ey0 + ly
                for lxIdx in 0..<ew {
                    let idx = ly * ew + lxIdx
                    if dilated[idx] == 1 {
                        let x = ex0 + lxIdx
                        let off = (y * w + x) * 4
                        let outA = max(0, min(255, Int(round(interpA[idx]))))
                        outBuf[off] = UInt8(max(0, min(outA, Int(round(interpR[idx])))))
                        outBuf[off + 1] = UInt8(max(0, min(outA, Int(round(interpG[idx])))))
                        outBuf[off + 2] = UInt8(max(0, min(outA, Int(round(interpB[idx])))))
                        outBuf[off + 3] = UInt8(outA)
                    }
                }
            }
        }
        metas.append(EraseBoxMeta(color: fgHex, bg_hex: bgHexOut, ring_p90_dev: p90Dev, mode: mode))
    }

    guard let outCtx = CGContext(
        data: &outBuf,
        width: w,
        height: h,
        bitsPerComponent: 8,
        bytesPerRow: bytesPerRow,
        space: cs,
        bitmapInfo: bitmapInfo
    ), let outImg = outCtx.makeImage() else {
        fail("Failed to build output CGImage")
    }
    let outURL = URL(fileURLWithPath: outCleanPath)
    guard let dest = CGImageDestinationCreateWithURL(outURL as CFURL, UTType.png.identifier as CFString, 1, nil) else {
        fail("Failed to create PNG destination: \(outCleanPath)")
    }
    CGImageDestinationAddImage(dest, outImg, nil)
    if !CGImageDestinationFinalize(dest) {
        fail("Failed to write PNG: \(outCleanPath)")
    }

    let res = EraseResult(width: w, height: h, boxes: metas)
    let enc = JSONEncoder()
    enc.outputFormatting = [.withoutEscapingSlashes]
    guard let data = try? enc.encode(res), let str = String(data: data, encoding: .utf8) else {
        fail("Failed to encode erase JSON")
    }
    print(str)
}

let args = CommandLine.arguments
if args.count < 3 {
    fail("Usage: vision_helper ocr <image> [langs_csv] | erase <image> <boxes.json> <out.png> <pad> <ring> <uniform_thresh>")
}
let cmd = args[1]
if cmd == "ocr" {
    let img = args[2]
    let langs = args.count >= 4 ? args[3].split(separator: ",").map(String.init) : ["zh-Hans", "en-US"]
    runOCR(imagePath: img, langs: langs)
} else if cmd == "erase" {
    if args.count < 8 {
        fail("erase requires 6 arguments")
    }
    runErase(
        imagePath: args[2],
        boxesPath: args[3],
        outCleanPath: args[4],
        pad: Int(args[5]) ?? 3,
        ringWidth: Int(args[6]) ?? 3,
        uniformThresh: Double(args[7]) ?? 18.0
    )
} else {
    fail("Unknown command: \(cmd)")
}
'''


def _swift_helper_binary() -> Path:
    """Compile (once) and return the cached macOS Vision+CoreGraphics Swift helper."""

    digest = hashlib.sha256(SWIFT_HELPER_SOURCE.encode("utf-8")).hexdigest()[:12]
    cache_dir = Path(tempfile.gettempdir()) / "fig_pptx_vision_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    bin_path = cache_dir / f"vision_helper_{digest}"
    if bin_path.is_file() and os.access(bin_path, os.X_OK):
        return bin_path

    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise RuntimeError("swiftc not found; install Xcode Command Line Tools or use --backend rapidocr/tesseract")

    src_path = cache_dir / f"vision_helper_{digest}.swift"
    src_path.write_text(SWIFT_HELPER_SOURCE, encoding="utf-8")
    tmp_bin = cache_dir / f"vision_helper_{digest}.{os.getpid()}.tmp"
    module_cache = cache_dir / "module_cache"
    module_cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["CLANG_MODULE_CACHE_PATH"] = str(module_cache)
    proc = subprocess.run(
        [
            swiftc,
            "-O",
            "-module-cache-path",
            str(module_cache),
            str(src_path),
            "-o",
            str(tmp_bin),
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to compile macOS Vision helper:\n{proc.stderr.strip()}")
    os.replace(tmp_bin, bin_path)
    return bin_path


def _ocr_vision(source_path: Path, langs: str = "zh-Hans,en-US") -> tuple[int, int, list[dict[str, Any]]]:
    helper = _swift_helper_binary()
    proc = subprocess.run(
        [str(helper), "ocr", str(source_path.resolve()), langs],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"macOS Vision OCR failed (exit {proc.returncode}): {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    return int(data["width"]), int(data["height"]), list(data["boxes"])


def _ocr_rapidocr(source_path: Path) -> tuple[int, int, list[dict[str, Any]]]:
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(f"Pillow is required for rapidocr backend ({exc})") from exc

    engine = None
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore

        engine = RapidOCR()
    except ImportError:
        try:
            from rapidocr import RapidOCR  # type: ignore

            engine = RapidOCR()
        except ImportError as exc:
            raise RuntimeError(
                "rapidocr_onnxruntime (or rapidocr) is not installed. "
                "Install with: pip install rapidocr-onnxruntime"
            ) from exc

    with Image.open(source_path) as im:
        w, h = im.size
    result, _ = engine(str(source_path))
    boxes: list[dict[str, Any]] = []
    if result:
        for item in result:
            poly, text, conf = item[0], str(item[1]).strip(), float(item[2])
            if not text:
                continue
            xs = [p[0] for p in poly]
            ys = [p[1] for p in poly]
            x0 = max(0, int(round(min(xs))))
            y0 = max(0, int(round(min(ys))))
            x1 = min(w, int(round(max(xs))))
            y1 = min(h, int(round(max(ys))))
            boxes.append(
                {
                    "text": text,
                    "confidence": conf,
                    "bbox": [x0, y0, max(1, x1 - x0), max(1, y1 - y0)],
                }
            )
    return w, h, boxes


def _ocr_tesseract(source_path: Path) -> tuple[int, int, list[dict[str, Any]]]:
    tess = shutil.which("tesseract")
    if not tess:
        raise RuntimeError("tesseract CLI not found on PATH")
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(f"Pillow is required for tesseract backend ({exc})") from exc

    with Image.open(source_path) as im:
        w, h = im.size

    proc = subprocess.run(
        [tess, str(source_path), "stdout", "--psm", "11", "tsv"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"tesseract failed: {proc.stderr.strip()}")

    # Group words by (block_num, par_num, line_num)
    lines: dict[tuple[str, str, str], list[tuple[int, int, int, int, str, float]]] = {}
    for row in proc.stdout.splitlines()[1:]:
        parts = row.split("\t")
        if len(parts) < 12:
            continue
        text = parts[11].strip()
        if not text:
            continue
        try:
            conf = float(parts[10])
            x, y, bw, bh = int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9])
        except ValueError:
            continue
        if conf < 0 or bw <= 0 or bh <= 0:
            continue
        key = (parts[2], parts[3], parts[4])
        lines.setdefault(key, []).append((x, y, bw, bh, text, conf / 100.0))

    boxes: list[dict[str, Any]] = []
    for words in lines.values():
        x0 = min(item[0] for item in words)
        y0 = min(item[1] for item in words)
        x1 = max(item[0] + item[2] for item in words)
        y1 = max(item[1] + item[3] for item in words)
        joined = " ".join(item[4] for item in words)
        avg_conf = sum(item[5] for item in words) / len(words)
        boxes.append(
            {
                "text": joined,
                "confidence": round(avg_conf, 4),
                "bbox": [x0, y0, max(1, x1 - x0), max(1, y1 - y0)],
            }
        )
    return w, h, boxes


def _image_dimensions_stdlib(path: Path) -> tuple[int, int]:
    """Read PNG or JPEG dimensions using only Python stdlib."""

    data = path.read_bytes()
    # PNG
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        return w, h
    # JPEG
    if data[:2] == b"\xff\xd8":
        idx = 2
        n = len(data)
        while idx + 4 < n:
            if data[idx] != 0xFF:
                idx += 1
                continue
            while idx < n and data[idx] == 0xFF:
                idx += 1
            if idx >= n:
                break
            marker = data[idx]
            idx += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if idx + 2 > n:
                break
            seg_len = int.from_bytes(data[idx : idx + 2], "big")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if idx + 7 <= n:
                    h = int.from_bytes(data[idx + 3 : idx + 5], "big")
                    w = int.from_bytes(data[idx + 5 : idx + 7], "big")
                    return w, h
            idx += seg_len
    try:
        from PIL import Image

        with Image.open(path) as im:
            return im.size
    except ImportError as exc:
        raise RuntimeError(f"Cannot determine image dimensions for {path}: {exc}") from exc


def _ocr_boxes_json(source_path: Path, boxes_json: Path) -> tuple[int, int, list[dict[str, Any]]]:
    w, h = _image_dimensions_stdlib(source_path)
    raw = json.loads(boxes_json.read_text(encoding="utf-8"))
    items = raw["boxes"] if isinstance(raw, dict) and "boxes" in raw else raw
    boxes: list[dict[str, Any]] = []
    for item in items:
        bbox = [int(round(v)) for v in item["bbox"]]
        boxes.append(
            {
                "text": str(item.get("text", "")),
                "confidence": float(item.get("confidence", 1.0)),
                "bbox": bbox,
            }
        )
    return w, h, boxes


def detect_ocr_boxes(
    source_path: Path,
    *,
    backend: str = "auto",
    langs: str = "en-US,zh-Hans",
    boxes_json: Path | None = None,
) -> tuple[int, int, list[dict[str, Any]], str]:
    """Run OCR and return ``(width, height, boxes, backend_used)``."""

    if backend == "boxes-json":
        if not boxes_json:
            raise ValueError("--boxes-json is required when --backend boxes-json")
        w, h, boxes = _ocr_boxes_json(source_path, boxes_json)
        return w, h, boxes, "boxes-json"

    if backend == "vision":
        w, h, boxes = _ocr_vision(source_path, langs=langs)
        return w, h, boxes, "vision"

    if backend == "rapidocr":
        w, h, boxes = _ocr_rapidocr(source_path)
        return w, h, boxes, "rapidocr"

    if backend == "tesseract":
        w, h, boxes = _ocr_tesseract(source_path)
        return w, h, boxes, "tesseract"

    # auto order: macOS Vision -> rapidocr -> tesseract
    errors: list[str] = []
    if sys.platform == "darwin" and shutil.which("swiftc"):
        try:
            w, h, boxes = _ocr_vision(source_path, langs=langs)
            return w, h, boxes, "vision"
        except Exception as exc:
            errors.append(f"vision: {exc}")

    for name, fn in (("rapidocr", _ocr_rapidocr), ("tesseract", _ocr_tesseract)):
        try:
            w, h, boxes = fn(source_path)
            return w, h, boxes, name
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    raise RuntimeError("No working OCR backend available:\n  - " + "\n  - ".join(errors))


def extract_spec_strings(spec_data: Any) -> list[str]:
    """Collect visible text candidates from a FigureSpec JSON or string list."""

    out: list[str] = []
    seen: set[str] = set()

    def add(val: Any) -> None:
        if isinstance(val, str):
            s = " ".join(val.split()).strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)

    if isinstance(spec_data, list):
        for item in spec_data:
            add(item)
        return out

    if not isinstance(spec_data, dict):
        return out

    # Explicit visible_text list (highest priority)
    vt = spec_data.get("visible_text")
    if isinstance(vt, list):
        for item in vt:
            if isinstance(item, str):
                add(item)
            elif isinstance(item, dict):
                add(item.get("text") or item.get("label"))
    elif isinstance(vt, dict):
        for val in vt.values():
            if isinstance(val, list):
                for item in val:
                    add(item)
            else:
                add(val)

    # Common FigureSpec fields
    for key in ("title", "subtitle", "caption", "panel_title"):
        add(spec_data.get(key))

    # Canonical FigureSpec@1 topology.* hierarchy
    topology = spec_data.get("topology")
    if isinstance(topology, dict):
        for group in topology.get("groups", []) if isinstance(topology.get("groups"), list) else []:
            if isinstance(group, dict):
                for key in ("label", "title", "heading"):
                    add(group.get(key))
        for comp in topology.get("components", []) if isinstance(topology.get("components"), list) else []:
            if isinstance(comp, dict):
                for key in ("label", "title", "text", "sublabel"):
                    add(comp.get(key))
                comp_vt = comp.get("visible_text")
                if isinstance(comp_vt, list):
                    for item in comp_vt:
                        add(item)
        for conn in topology.get("connections", []) if isinstance(topology.get("connections"), list) else []:
            if isinstance(conn, dict):
                add(conn.get("label") or conn.get("text"))

    for zone in spec_data.get("zones", []) if isinstance(spec_data.get("zones"), list) else []:
        if not isinstance(zone, dict):
            continue
        for key in ("title", "label", "subtitle", "heading"):
            add(zone.get(key))
        for node in zone.get("nodes", []) if isinstance(zone.get("nodes"), list) else []:
            if isinstance(node, dict):
                for key in ("label", "title", "text", "sublabel"):
                    add(node.get(key))
            else:
                add(node)

    for node in spec_data.get("nodes", []) if isinstance(spec_data.get("nodes"), list) else []:
        if isinstance(node, dict):
            for key in ("label", "title", "text", "sublabel"):
                add(node.get(key))

    for edge in spec_data.get("edges", []) if isinstance(spec_data.get("edges"), list) else []:
        if isinstance(edge, dict):
            add(edge.get("label") or edge.get("text"))

    for item in spec_data.get("legend", []) if isinstance(spec_data.get("legend"), list) else []:
        if isinstance(item, dict):
            add(item.get("label") or item.get("text"))
        else:
            add(item)

    return out


_NORM_TRANS = str.maketrans(
    {
        "（": "(",
        "）": ")",
        "，": ",",
        "：": ":",
        "；": ";",
        "－": "-",
        "—": "-",
        "–": "-",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
    }
)


def _normalize_for_match(text: str) -> str:
    s = text.translate(_NORM_TRANS).lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def align_boxes_with_spec(
    boxes: list[dict[str, Any]],
    spec_strings: list[str],
    *,
    min_ratio: float = 0.62,
) -> int:
    """Fuzzy-match OCR text against FigureSpec strings in place. Returns match count."""

    if not spec_strings or not boxes:
        return 0

    norm_specs = [_normalize_for_match(s) for s in spec_strings]
    pairs: list[tuple[float, int, int]] = []
    for b_idx, box in enumerate(boxes):
        raw = str(box.get("text", "")).strip()
        if not raw:
            continue
        norm_raw = _normalize_for_match(raw)
        for s_idx, norm_spec in enumerate(norm_specs):
            if not norm_spec:
                continue
            ratio = difflib.SequenceMatcher(None, norm_raw, norm_spec).ratio()
            if norm_raw == norm_spec:
                ratio = 1.0
            if ratio >= min_ratio:
                pairs.append((ratio, b_idx, s_idx))

    pairs.sort(key=lambda item: item[0], reverse=True)
    used_boxes: set[int] = set()
    used_specs: set[int] = set()
    matched = 0
    for ratio, b_idx, s_idx in pairs:
        if b_idx in used_boxes or s_idx in used_specs:
            continue
        used_boxes.add(b_idx)
        used_specs.add(s_idx)
        boxes[b_idx]["ocr_raw"] = boxes[b_idx]["text"]
        boxes[b_idx]["text"] = spec_strings[s_idx]
        boxes[b_idx]["spec_match_ratio"] = round(ratio, 3)
        matched += 1
    return matched


_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_LATIN_OR_MATH_RE = re.compile(r"[A-Za-z0-9()\[\]=+\-*/<>~]")
_MATH_UNICODE_RE = re.compile(r"[\u0370-\u03FF\u2070-\u209F\u2200-\u22FF±×÷∑∏∫√∂∇]")
_MATH_OP_RE = re.compile(r"(?:[~<>]|\barg\s*(?:max|min)\b|\bsoftmax\b)", re.IGNORECASE)
_FLAT_SCRIPT_RE = re.compile(
    r"(?:"
    r"\b[A-Za-z][A-Za-z0-9]*[+-][0-9]+\b"
    r"|\b[A-Za-z]{1,2}_[A-Za-z0-9{\\]"
    r"|\^[A-Za-z0-9{\\]"
    r"|\b[xXyYwWqQkKvVzZpP][0-9]{1,2}\b"
    r"|\b(?:[xXyYzZcCkKdDhHqQ][tT]|[dD][nNhHcC]|[kK][rR]|[wW][oO])\b"
    r"|\b[A-Za-z0-9]+\s*\(\s*[xXyYzZtT·.,\s*0-9]+\s*\)"
    r")"
)


def assess_box_review(
    box: dict[str, Any],
    *,
    review_conf_thresh: float = 0.85,
) -> list[str]:
    """Return review reason tags when a box likely contains math/scripts or noisy OCR."""

    reasons: list[str] = []
    text = str(box.get("text", "")).strip()
    raw_text = str(box.get("ocr_raw", text)).strip()
    conf = float(box.get("confidence", 1.0))

    if conf < review_conf_thresh:
        reasons.append("low_confidence")

    match_ratio = box.get("spec_match_ratio")
    if match_ratio is not None and float(match_ratio) < 0.92:
        reasons.append("fuzzy_spec_match")

    for sample in (text, raw_text):
        if _CYRILLIC_RE.search(sample) and (_LATIN_OR_MATH_RE.search(sample) or len(sample) <= 3):
            if "cyrillic_or_garbled_glyph" not in reasons:
                reasons.append("cyrillic_or_garbled_glyph")

    for open_ch, close_ch in (("(", ")"), ("[", "]"), ("{", "}")):
        if text.count(open_ch) != text.count(close_ch):
            reasons.append("unbalanced_brackets")
            break

    stripped = text.lstrip()
    has_inline_eq = "=" in stripped[1:] if stripped.startswith("=") else ("=" in stripped)
    has_leading_dollar_glyph = stripped.startswith("$") and len(stripped) > 1 and not stripped[1].isspace()
    if (
        _MATH_UNICODE_RE.search(text)
        or _MATH_OP_RE.search(text)
        or _FLAT_SCRIPT_RE.search(text)
        or has_inline_eq
        or has_leading_dollar_glyph
    ):
        reasons.append("math_or_script_notation")

    return reasons


def _erase_python(
    source_path: Path,
    boxes: list[dict[str, Any]],
    out_clean_path: Path,
    *,
    pad: int = 3,
    ring_width: int = 3,
    uniform_thresh: float = 18.0,
) -> list[dict[str, Any]]:
    """Deterministic RGBA alpha-preserving border-ring median + stroke-mask interpolation."""

    import numpy as np
    from PIL import Image

    with Image.open(source_path) as im:
        src_rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    has_alpha = bool(np.any(src_rgba[:, :, 3] < 255))
    h, w = src_rgba.shape[:2]
    out_rgba = src_rgba.copy()

    occ = np.zeros((h, w), dtype=bool)
    for b in boxes:
        bx, by, bw, bh = [int(v) for v in b["bbox"]]
        x0 = max(0, bx)
        y0 = max(0, by)
        x1 = min(w, bx + bw)
        y1 = min(h, by + bh)
        if x1 > x0 and y1 > y0:
            occ[y0:y1, x0:x1] = True

    metas: list[dict[str, Any]] = []
    for b in boxes:
        bx, by, bw, bh = [int(v) for v in b["bbox"]]
        bx = max(0, bx)
        by = max(0, by)
        bw = max(1, min(w - bx, bw))
        bh = max(1, min(h - by, bh))

        ex0 = max(0, bx - pad)
        ey0 = max(0, by - pad)
        ex1 = min(w - 1, bx + bw - 1 + pad)
        ey1 = min(h - 1, by + bh - 1 + pad)

        rx0 = max(0, ex0 - ring_width)
        ry0 = max(0, ey0 - ring_width)
        rx1 = min(w - 1, ex1 + ring_width)
        ry1 = min(h - 1, ey1 + ring_width)

        ring_mask = np.ones((ry1 - ry0 + 1, rx1 - rx0 + 1), dtype=bool)
        ring_mask[(ey0 - ry0) : (ey1 - ry0 + 1), (ex0 - rx0) : (ex1 - rx0 + 1)] = False
        ring_occ = occ[ry0 : ry1 + 1, rx0 : rx1 + 1]
        clean_ring = ring_mask & (~ring_occ)
        ring_patch = src_rgba[ry0 : ry1 + 1, rx0 : rx1 + 1]
        ring_px = ring_patch[clean_ring] if np.any(clean_ring) else ring_patch[ring_mask]

        if len(ring_px) == 0:
            med_rgb = np.array([255.0, 255.0, 255.0], dtype=np.float32)
            med_a = 255.0
            p90_a = 255.0
            p95_a_dev = 0.0
            p90_dev = 0.0
            p95_dev = 0.0
            max_dev = 0.0
        else:
            ring_a = ring_px[:, 3].astype(np.float32)
            med_a = float(np.median(ring_a))
            p90_a = float(np.percentile(ring_a, 90))
            p95_a_dev = float(np.percentile(np.abs(ring_a - med_a), 95))
            opaque_px = ring_px[ring_px[:, 3] > 16, :3].astype(np.float32)
            sample_rgb = opaque_px if len(opaque_px) > 0 else ring_px[:, :3].astype(np.float32)
            med_rgb = np.median(sample_rgb, axis=0)
            if med_a <= 16.0 and p90_a <= 48.0:
                p90_dev, p95_dev, max_dev = 0.0, 0.0, 0.0
            else:
                devs = np.max(np.abs(sample_rgb - med_rgb), axis=1)
                p90_dev = float(np.percentile(devs, 90))
                p95_dev = float(np.percentile(devs, 95))
                max_dev = float(np.max(devs))

        is_transparent_bg = med_a <= 16.0 and p90_a <= 48.0
        is_vertical_box = float(bh) > float(bw) * 1.4
        mr, mg, mb = int(round(med_rgb[0])), int(round(med_rgb[1])), int(round(med_rgb[2]))
        ma = int(round(med_a))

        # Sample foreground color inside original bbox from visible pixels
        sub_rgba = src_rgba[by : by + bh, bx : bx + bw]
        vis_sub = sub_rgba[sub_rgba[:, :, 3] >= 48]
        fg_hex = "#1e293b"
        if len(vis_sub) > 0:
            vis_rgb = vis_sub[:, :3].astype(np.float32)
            if is_transparent_bg:
                scores = vis_sub[:, 3].astype(np.float32)
                fg_mask = scores >= 48.0
            else:
                scores = np.max(np.abs(vis_rgb - med_rgb), axis=1)
                fg_mask = scores >= 24.0
            if np.any(fg_mask):
                fg_scores = scores[fg_mask]
                fg_vals = vis_rgb[fg_mask]
                cutoff = np.percentile(fg_scores, 65)
                strong = fg_vals[fg_scores >= cutoff]
                fg_med = np.median(strong if len(strong) > 0 else fg_vals, axis=0)
                fg_hex = "#{:02x}{:02x}{:02x}".format(
                    int(round(fg_med[0])), int(round(fg_med[1])), int(round(fg_med[2]))
                )

        if is_transparent_bg:
            mode = "transparent"
            bg_hex = "transparent"
            out_rgba[ey0 : ey1 + 1, ex0 : ex1 + 1] = np.array([0, 0, 0, 0], dtype=np.uint8)
        elif p95_dev <= uniform_thresh and max_dev <= 70.0 and p95_a_dev <= 24.0 and not is_vertical_box:
            mode = "solid"
            bg_hex = f"#{mr:02x}{mg:02x}{mb:02x}"
            out_rgba[ey0 : ey1 + 1, ex0 : ex1 + 1] = np.array([mr, mg, mb, ma], dtype=np.uint8)
        else:
            mode = "inpaint"
            bg_hex = f"#{mr:02x}{mg:02x}{mb:02x}"
            eh = ey1 - ey0 + 1
            ew = ex1 - ex0 + 1
            lx = max(0, ex0 - 1)
            rx = min(w - 1, ex1 + 1)
            ty = max(0, ey0 - 1)
            by_e = min(h - 1, ey1 + 1)

            # Premultiply RGB by alpha/255 for clean alpha-aware edge interpolation
            def _to_premul(arr: np.ndarray) -> np.ndarray:
                f = arr.astype(np.float32)
                a = f[..., 3:4] / 255.0
                return np.concatenate([f[..., :3] * a, f[..., 3:4]], axis=-1)

            left_col = _to_premul(src_rgba[ey0 : ey1 + 1, lx])[:, None, :]
            right_col = _to_premul(src_rgba[ey0 : ey1 + 1, rx])[:, None, :]
            top_row = _to_premul(src_rgba[ty, ex0 : ex1 + 1])[None, :, :]
            bot_row = _to_premul(src_rgba[by_e, ex0 : ex1 + 1])[None, :, :]

            xs = np.arange(ew, dtype=np.float32)[None, :, None]
            ys = np.arange(eh, dtype=np.float32)[:, None, None]
            w_l = 1.0 / (xs + 1.0)
            w_r = 1.0 / (ew - xs)
            w_t = 1.0 / (ys + 1.0)
            w_b = 1.0 / (eh - ys)
            interp_pm = (w_l * left_col + w_r * right_col + w_t * top_row + w_b * bot_row) / (w_l + w_r + w_t + w_b)

            patch_pm = _to_premul(src_rgba[ey0 : ey1 + 1, ex0 : ex1 + 1])
            diff = np.max(np.abs(patch_pm - interp_pm), axis=2)
            stroke = diff >= 22.0
            dilated = stroke.copy()
            if eh > 1:
                dilated[1:, :] |= stroke[:-1, :]
                dilated[:-1, :] |= stroke[1:, :]
            if ew > 1:
                dilated[:, 1:] |= dilated[:, :-1]
                dilated[:, :-1] |= dilated[:, 1:]

            ia = np.clip(interp_pm[..., 3:4], 0.0, 255.0)
            safe_a = np.where(ia > 1.0, ia / 255.0, 1.0)
            irgb = np.where(ia > 1.0, interp_pm[..., :3] / safe_a, 0.0)
            interp_straight = np.concatenate([irgb, ia], axis=-1)
            interp_u8 = np.clip(np.round(interp_straight), 0, 255).astype(np.uint8)

            out_patch = out_rgba[ey0 : ey1 + 1, ex0 : ex1 + 1]
            out_patch[dilated] = interp_u8[dilated]

        metas.append(
            {
                "color": fg_hex,
                "bg_hex": bg_hex,
                "ring_p90_dev": round(p90_dev, 2),
                "mode": mode,
            }
        )

    out_clean_path.parent.mkdir(parents=True, exist_ok=True)
    if has_alpha or bool(np.any(out_rgba[:, :, 3] < 255)):
        Image.fromarray(out_rgba, mode="RGBA").save(out_clean_path)
    else:
        Image.fromarray(out_rgba[:, :, :3], mode="RGB").save(out_clean_path)
    return metas


def _erase_swift(
    source_path: Path,
    boxes: list[dict[str, Any]],
    out_clean_path: Path,
    *,
    pad: int = 3,
    ring_width: int = 3,
    uniform_thresh: float = 18.0,
) -> list[dict[str, Any]]:
    helper = _swift_helper_binary()
    out_clean_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        json.dump([{"bbox": b["bbox"]} for b in boxes], tf)
        boxes_tmp = Path(tf.name)
    try:
        proc = subprocess.run(
            [
                str(helper),
                "erase",
                str(source_path.resolve()),
                str(boxes_tmp),
                str(out_clean_path.resolve()),
                str(pad),
                str(ring_width),
                str(uniform_thresh),
            ],
            capture_output=True,
            text=True,
        )
    finally:
        boxes_tmp.unlink(missing_ok=True)

    if proc.returncode != 0:
        raise RuntimeError(f"macOS CoreGraphics erase failed: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    return list(data["boxes"])


def erase_and_build_layout(
    source_path: Path,
    out_clean_path: Path,
    *,
    backend: str = "auto",
    erase_engine: str = "auto",
    langs: str = "en-US,zh-Hans",
    font: str = "Helvetica Neue",
    spec_path: Path | None = None,
    boxes_json: Path | None = None,
    pad: int = 3,
    ring_width: int = 3,
    uniform_thresh: float = 18.0,
    min_confidence: float = 0.25,
    review_conf_thresh: float = 0.85,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run OCR + deterministic local erasure and return ``(layout_dict, report_dict)``."""

    w, h, raw_boxes, backend_used = detect_ocr_boxes(
        source_path,
        backend=backend,
        langs=langs,
        boxes_json=boxes_json,
    )

    boxes = [
        b
        for b in raw_boxes
        if str(b.get("text", "")).strip()
        and float(b.get("confidence", 1.0)) >= min_confidence
        and b["bbox"][2] >= 4
        and b["bbox"][3] >= 6
    ]

    spec_matched = 0
    if spec_path is not None:
        spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
        spec_strings = extract_spec_strings(spec_data)
        spec_matched = align_boxes_with_spec(boxes, spec_strings)

    # Choose erase engine: prefer python if Pillow+numpy installed and requested,
    # else use zero-dep macOS Swift CoreGraphics helper on Darwin.
    has_pil_np = False
    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401

        has_pil_np = True
    except ImportError:
        has_pil_np = False

    if erase_engine == "python":
        if not has_pil_np:
            raise RuntimeError("--erase-engine python requires Pillow and numpy")
        metas = _erase_python(
            source_path,
            boxes,
            out_clean_path,
            pad=pad,
            ring_width=ring_width,
            uniform_thresh=uniform_thresh,
        )
        engine_used = "python"
    elif erase_engine == "swift":
        metas = _erase_swift(
            source_path,
            boxes,
            out_clean_path,
            pad=pad,
            ring_width=ring_width,
            uniform_thresh=uniform_thresh,
        )
        engine_used = "swift"
    else:
        if has_pil_np:
            metas = _erase_python(
                source_path,
                boxes,
                out_clean_path,
                pad=pad,
                ring_width=ring_width,
                uniform_thresh=uniform_thresh,
            )
            engine_used = "python"
        elif sys.platform == "darwin" and shutil.which("swiftc"):
            metas = _erase_swift(
                source_path,
                boxes,
                out_clean_path,
                pad=pad,
                ring_width=ring_width,
                uniform_thresh=uniform_thresh,
            )
            engine_used = "swift"
        else:
            raise RuntimeError(
                "No image erasure engine available: install pillow + numpy "
                "(e.g., uv run --with pillow,numpy ...) or run on macOS with Xcode Command Line Tools."
            )

    texts: list[dict[str, Any]] = []
    solid_count = 0
    transparent_count = 0
    inpaint_count = 0
    needs_review_count = 0
    for box, meta in zip(boxes, metas):
        bx, by, bw, bh = [int(v) for v in box["bbox"]]
        text_str = str(box["text"])
        line_count = max(1, text_str.count("\n") + 1)
        is_vertical = bh > bw * 1.4 and len(text_str) >= 3 and line_count == 1
        if is_vertical:
            pad_x = max(1, min(4, bw // 6))
            pad_y = max(2, min(8, bw // 4))
            size_px = max(8, int(round(bw * 0.80)))
        else:
            line_bh = bh / float(line_count)
            pad_x = max(2, min(8, int(round(line_bh)) // 4))
            pad_y = max(1, min(4, int(round(line_bh)) // 6))
            size_px = max(8, int(round(line_bh * 0.80)))
        px0 = max(0, bx - pad_x)
        py0 = max(0, by - pad_y)
        pw = min(w - px0, bw + 2 * pad_x)
        ph = min(h - py0, bh + 2 * pad_y)
        if meta["mode"] == "solid":
            solid_count += 1
        elif meta["mode"] == "transparent":
            transparent_count += 1
        else:
            inpaint_count += 1
        entry: dict[str, Any] = {
            "text": text_str,
            "x": round(px0 / w, 6),
            "y": round(py0 / h, 6),
            "w": round(pw / w, 6),
            "h": round(ph / h, 6),
            "source_bbox": [px0, py0, pw, ph],
            "size_px": size_px,
            "color": meta["color"],
            "bold": False,
            "align": "center",
            "valign": "middle",
            "font": font,
            "erase_mode": meta["mode"],
        }
        if is_vertical:
            entry["rotated"] = True
        if min(size_px * 0.75, size_px * 540.0 / max(1, h)) < 6.2:
            entry["small_text_ok"] = True
        review_reasons = assess_box_review(box, review_conf_thresh=review_conf_thresh)
        if review_reasons:
            entry["needs_review"] = True
            entry["review_reasons"] = review_reasons
            needs_review_count += 1
        texts.append(entry)

    texts.sort(key=lambda it: (it["source_bbox"][1] // 16, it["source_bbox"][0]))

    layout: dict[str, Any] = {
        "units": "fraction",
        "ref_width": w,
        "ref_height": h,
        "background": out_clean_path.name,
        "needs_review_count": needs_review_count,
        "texts": texts,
    }
    report = {
        "backend": backend_used,
        "erase_engine": engine_used,
        "image_size": [w, h],
        "boxes_detected": len(texts),
        "solid_erased": solid_count,
        "transparent_erased": transparent_count,
        "inpaint_erased": inpaint_count,
        "spec_matched": spec_matched,
        "needs_review": needs_review_count,
        "complex_bg_ratio": round(inpaint_count / max(1, len(texts)), 4),
    }
    return layout, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Original figure image with text")
    parser.add_argument("--out-clean", required=True, type=Path, help="Output text-erased clean.png path")
    parser.add_argument("--out-layout", required=True, type=Path, help="Output draft layout.json path")
    parser.add_argument("--font", default="Helvetica Neue", help="Font family from pick_font.py")
    parser.add_argument("--spec", type=Path, default=None, help="Optional FigureSpec JSON for OCR string alignment")
    parser.add_argument(
        "--backend",
        choices=("auto", "vision", "rapidocr", "tesseract", "boxes-json"),
        default="auto",
        help="OCR backend (default: auto -> macOS Vision -> rapidocr -> tesseract)",
    )
    parser.add_argument(
        "--erase-engine",
        choices=("auto", "python", "swift"),
        default="auto",
        help="Pixel erasure engine (default: auto)",
    )
    parser.add_argument("--boxes-json", type=Path, default=None, help="Precomputed boxes JSON for --backend boxes-json")
    parser.add_argument("--langs", default="en-US,zh-Hans", help="Comma-separated Vision recognition languages")
    parser.add_argument("--pad", type=int, default=3, help="Extra px padding around OCR box before erasure")
    parser.add_argument("--ring-width", type=int, default=3, help="Border ring width in px for background sampling")
    parser.add_argument(
        "--uniform-thresh",
        type=float,
        default=18.0,
        help="Max p90 Chebyshev deviation for flat median fill (else local stroke inpainting)",
    )
    parser.add_argument("--min-confidence", type=float, default=0.25, help="Minimum OCR confidence threshold")
    parser.add_argument(
        "--review-conf-thresh",
        type=float,
        default=0.85,
        help="Confidence threshold below which a text box is flagged needs_review (default: 0.85)",
    )
    parser.add_argument("--emit-mask", type=Path, default=None, help="Optional lossless PNG binary edit mask output for Nano Banana 3 masked_edit")
    parser.add_argument("--mask-scope", choices=("review_or_complex", "needs_review", "all"), default="review_or_complex", help="Which text boxes to mark white in --emit-mask")
    parser.add_argument("--json-report", action="store_true", help="Print JSON summary report to stdout")
    args = parser.parse_args(argv)

    if not args.source.is_file():
        print(f"Error: source not found: {args.source}", file=sys.stderr)
        return 2

    try:
        layout, report = erase_and_build_layout(
            args.source,
            args.out_clean,
            backend=args.backend,
            erase_engine=args.erase_engine,
            langs=args.langs,
            font=args.font,
            spec_path=args.spec,
            boxes_json=args.boxes_json,
            pad=args.pad,
            ring_width=args.ring_width,
            uniform_thresh=args.uniform_thresh,
            min_confidence=args.min_confidence,
            review_conf_thresh=args.review_conf_thresh,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    args.out_layout.parent.mkdir(parents=True, exist_ok=True)
    args.out_layout.write_text(json.dumps(layout, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.emit_mask is not None:
        nb_script = Path(__file__).resolve().parents[2] / "fig-draw" / "scripts" / "nano_banana.py"
        import importlib.util
        spec_nb = importlib.util.spec_from_file_location("_nb3_mask_helper", nb_script)
        assert spec_nb and spec_nb.loader
        nb_mod = importlib.util.module_from_spec(spec_nb)
        spec_nb.loader.exec_module(nb_mod)
        mboxes, mnorm = nb_mod.extract_boxes_from_layout(layout, scope=args.mask_scope)
        mask_meta = nb_mod.build_lossless_mask_png(
            int(layout["ref_width"]),
            int(layout["ref_height"]),
            mboxes,
            args.emit_mask,
            normalized=mnorm,
            pad_px=max(2, args.pad),
        )
        report["emitted_mask"] = mask_meta

    if args.json_report:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(
            f"OCR ({report['backend']}, erase={report['erase_engine']}): "
            f"{report['boxes_detected']} box(es) "
            f"[solid={report['solid_erased']}, inpaint={report['inpaint_erased']}, "
            f"spec_matched={report['spec_matched']}, needs_review={report['needs_review']}] "
            f"-> {args.out_clean}, {args.out_layout}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
