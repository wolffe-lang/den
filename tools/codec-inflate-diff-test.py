#!/usr/bin/env python3
"""Differential verification and work-count gate for zlib inflate.

1. Work row (red on bit-by-bit inflate, green on bit-buffered table inflate):
   Instruments src/zlib/inflate.lu in a temporary copy of src/ to count every
   read from the compressed input buffer `src` during inflate of dynamic and
   fixed streams. A bit-by-bit decoder reads `src` ~8x per compressed byte;
   a bit-buffered decoder reads `src` at most ~1.25x per compressed byte.
2. Differential verification against the start commit's bit-by-bit decoder
   embedded in `zlib-inflate-diff-test`:
   - every loose and packed object of every repository under target/corpus;
   - Python zlib streams across all levels (0..9), strategies (DEFAULT,
     FILTERED, HUFFMAN_ONLY, RLE, FIXED), window sizes (9..15 and raw -9..-15),
     both exact and followed by trailing junk bytes (proving unused read-ahead
     bytes are returned);
   - every byte split of inflate_resume on stored, fixed, flushed and dynamic
     streams;
   - 300,000 mutated and truncated streams.
"""
import argparse
import hashlib
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]


def instrument_src_reads(wolf: str, tier: str) -> tuple[int, int, int, int]:
    """Compile a marked copy of src/zlib counting every `src[...]` read before adler32."""
    with tempfile.TemporaryDirectory(prefix="zlib-work-", dir=str(ROOT / "target")) as tmp:
        td = Path(tmp)
        zdir = td / "zlib"
        shutil.copytree(ROOT / "src/zlib", zdir)
        inf_path = zdir / "inflate.lu"
        text = inf_path.read_text()
        cut = text.index("/// Unsigned Adler-32")
        head, tail = text[:cut], text[cut:]

        # Count every `src[expr]` read outside comments in the inflate half.
        def rewrite_line(line: str) -> str:
            code, *rest = line.split("//", 1)
            out = []
            i = 0
            while i < len(code):
                if code[i:i + 4] == "src[" and (i == 0 or not (code[i - 1].isalnum() or code[i - 1] == "_")):
                    depth = 1
                    j = i + 4
                    while j < len(code) and depth > 0:
                        if code[j] == "[":
                            depth += 1
                        elif code[j] == "]":
                            depth -= 1
                        j += 1
                    expr = code[i + 4:j - 1]
                    out.append(f"work_src_byte(src, {expr})")
                    i = j
                else:
                    out.append(code[i])
                    i += 1
            rebuilt = "".join(out)
            return rebuilt + ("//" + rest[0] if rest else "")

        marked_head = "\n".join(rewrite_line(ln) for ln in head.splitlines()) + "\n"
        helper = (
            "\nvar work_src_reads: int = 0\n\n"
            "fn work_src_byte(data: List[byte], idx: int) -> byte {\n"
            "    // # Safety: single-threaded measurement harness.\n"
            "    unsafe { work_src_reads += 1 }\n"
            "    data[idx]\n"
            "}\n\n"
            "/// Reset input-byte read counter.\n"
            "pub fn work_reads_reset() {\n"
            "    // # Safety: single-threaded measurement harness.\n"
            "    unsafe { work_src_reads = 0 }\n"
            "}\n\n"
            "/// Return input-byte read count.\n"
            "pub fn work_reads_get() -> int {\n"
            "    // # Safety: single-threaded measurement harness.\n"
            "    unsafe { work_src_reads }\n"
            "}\n\n"
        )
        inf_path.write_text(marked_head + helper + tail)

        # Standalone test driver
        (td / "wolf.pkg").write_text(
            'pkg {\n    name: "work",\n    edition: "1",\n    capabilities: [fs, env],\n'
            '    deps: {zlib: {path: "zlib"}},\n}\n'
        )
        (td / "main.lu").write_text(
            '//! member: false\n'
            'use zlib\n'
            'fn main() -> int ! {io, invalid, truncated, bad_header, dictionary, checksum, limit} {\n'
            '    let args = env_args()\n'
            '    let dyn_in = fs_read_bytes(args[0]) else |_| { return io }\n'
            '    let fix_in = fs_read_bytes(args[1]) else |_| { return io }\n'
            '    zlib.work_reads_reset()\n'
            '    let d = zlib.inflate(dyn_in, 1048576)?\n'
            '    let dyn_reads = zlib.work_reads_get()\n'
            '    zlib.work_reads_reset()\n'
            '    let f = zlib.inflate(fix_in, 1048576)?\n'
            '    let fix_reads = zlib.work_reads_get()\n'
            '    print("{dyn_in.len} {d.data.len} {dyn_reads} {fix_in.len} {f.data.len} {fix_reads}")\n'
            '    0\n'
            '}\n'
        )

        # Generate deterministic dynamic and fixed streams
        rng = random.Random(0x1951)
        words = [b"tree ", b"parent ", b"author ", b"committer ", b"commit ", b"subject ", b"line\n"]
        dyn_raw = b"".join(rng.choice(words) + f"{i:04d} ".encode() for i in range(4000))
        c_dyn = zlib.compressobj(6, zlib.DEFLATED, 15)
        dyn_z = c_dyn.compress(dyn_raw) + c_dyn.flush()
        c_fix = zlib.compressobj(6, zlib.DEFLATED, 15, 8, zlib.Z_FIXED)
        fix_z = c_fix.compress(dyn_raw[:16384]) + c_fix.flush()
        dyn_f = td / "dyn.z"
        fix_f = td / "fix.z"
        dyn_f.write_bytes(dyn_z)
        fix_f.write_bytes(fix_z)

        exe = td / "work-bin"
        flag = ["--release"] if tier == "release" else []
        subprocess.run([wolf, "build", *flag, "--deny-warnings", str(td / "main.lu"), "-o", str(exe)], check=True)
        res = subprocess.run([str(exe), str(dyn_f), str(fix_f)], capture_output=True, text=True, check=True)
        dyn_in_len, dyn_out_len, dyn_reads, fix_in_len, fix_out_len, fix_reads = map(int, res.stdout.split())
        assert dyn_in_len == len(dyn_z) and dyn_out_len == len(dyn_raw)
        assert fix_in_len == len(fix_z) and fix_out_len == 16384
        return dyn_in_len, dyn_reads, fix_in_len, fix_reads


def collect_corpus_cases(buf: bytearray) -> int:
    """Append every loose and packed object zlib stream from target/corpus."""
    corpus_dir = ROOT / "target/corpus"
    if not corpus_dir.is_dir():
        return 0
    count = 0

    def add_case(mode: int, cap: int, start: int, payload: bytes):
        nonlocal count
        buf.extend(struct.pack(">IIII", mode, cap, start, len(payload)))
        buf.extend(payload)
        count += 1

    for repo in sorted(corpus_dir.iterdir()):
        if not repo.is_dir():
            continue
        for obj in sorted((repo / ".git/objects").glob("[0-9a-f][0-9a-f]/*")):
            raw = obj.read_bytes()
            dec = zlib.decompress(raw)
            add_case(0, len(dec), 0, raw)
            # Also behind prefix & with trailing junk through inflate_sized
            add_case(2, len(dec), 3, b"\xa5\x5a\x33" + raw + b"\xde\xad\xbe\xef\x11")
        for pack in sorted((repo / ".git/objects/pack").glob("*.pack")):
            data = pack.read_bytes()
            if len(data) < 32 or data[:8] != b"PACK\0\0\0\2":
                continue
            n_obj = struct.unpack_from(">I", data, 8)[0]
            pos = 12
            for _ in range(n_obj):
                b = data[pos]
                pos += 1
                kind = (b >> 4) & 7
                size = b & 15
                shift = 4
                while b & 128:
                    b = data[pos]
                    pos += 1
                    size |= (b & 127) << shift
                    shift += 7
                if kind == 6:
                    b = data[pos]
                    pos += 1
                    while b & 128:
                        b = data[pos]
                        pos += 1
                elif kind == 7:
                    pos += 20
                d = zlib.decompressobj()
                body = d.decompress(data[pos:])
                consumed = len(data) - pos - len(d.unused_data)
                assert len(body) == size
                # Pass stream with real following pack bytes intact (verifies exact unread-byte return!)
                tail_end = min(len(data), pos + consumed + 16)
                add_case(2, size, 0, data[pos:tail_end])
                pos += consumed
    return count


def collect_python_matrix_cases(buf: bytearray) -> int:
    """Streams from Python zlib across all levels, strategies, and small/large windows."""
    rng = random.Random(0x19501951)
    payloads = [
        b"",
        b"x",
        b"hello world\n",
        b"A" * 4096,
        bytes(rng.randrange(256) for _ in range(1500)),
        bytes(rng.randrange(4) for _ in range(4096)),
        b"".join(f"line {i}: repeated text with variation {i % 17}\n".encode() for i in range(400)),
        # Cross-32KiB history
        (b"0123456789abcdef" * 2048) + b"TAIL-MATCH-" + (b"0123456789abcdef" * 64),
    ]
    strategies = [
        zlib.Z_DEFAULT_STRATEGY,
        zlib.Z_FILTERED,
        zlib.Z_HUFFMAN_ONLY,
        zlib.Z_RLE,
        zlib.Z_FIXED,
    ]
    count = 0

    def add_case(mode: int, cap: int, start: int, payload: bytes):
        nonlocal count
        buf.extend(struct.pack(">IIII", mode, cap, start, len(payload)))
        buf.extend(payload)
        count += 1

    for raw in payloads:
        for level in range(0, 10):
            for strat in strategies:
                for wbits in (9, 10, 12, 15, -9, -12, -15):
                    if level == 0 and strat != zlib.Z_DEFAULT_STRATEGY:
                        continue
                    c = zlib.compressobj(level, zlib.DEFLATED, wbits, 8, strat)
                    if len(raw) > 200 and level in (1, 6):
                        mid = len(raw) // 2
                        enc = c.compress(raw[:mid]) + c.flush(zlib.Z_SYNC_FLUSH) + c.compress(raw[mid:]) + c.flush()
                    else:
                        enc = c.compress(raw) + c.flush()
                    is_raw = wbits < 0
                    # Exact stream
                    add_case(1 if is_raw else 0, len(raw), 0, enc)
                    # Followed by 9 trailing junk bytes (must return exact consumed!)
                    add_case(1 if is_raw else 0, len(raw), 0, enc + b"\xfe\xdc\xba\x98\x76\x54\x32\x10\xff")
                    if not is_raw:
                        add_case(2, len(raw), 4, b"\x11\x22\x33\x44" + enc + b"\x99\x88\x77\x66\x55\x44\x33")
                        if len(raw) > 0:
                            # Output cap one byte too small -> limit
                            add_case(0, len(raw) - 1, 0, enc)
                        # Corrupt Adler-32
                        add_case(0, len(raw), 0, enc[:-1] + bytes([enc[-1] ^ 1]))
                        add_case(3, len(raw), 0, enc[:-1] + bytes([enc[-1] ^ 1]))
                    # Truncated at middle and last byte
                    if len(enc) > 2:
                        add_case(1 if is_raw else 0, len(raw), 0, enc[:-1])
                        add_case(1 if is_raw else 0, len(raw), 0, enc[:len(enc) // 2])
    # Full every-byte split resume checks on stored, fixed, flushed, dynamic
    for level, strat, flush_mid in (
        (0, zlib.Z_DEFAULT_STRATEGY, True),
        (6, zlib.Z_FIXED, False),
        (9, zlib.Z_DEFAULT_STRATEGY, True),
        (9, zlib.Z_DEFAULT_STRATEGY, False),
    ):
        raw = payloads[6][:1800]
        c = zlib.compressobj(level, zlib.DEFLATED, 15, 8, strat)
        if flush_mid:
            enc = c.compress(raw[:700]) + c.flush(zlib.Z_FULL_FLUSH) + c.compress(raw[700:]) + c.flush()
        else:
            enc = c.compress(raw) + c.flush()
        add_case(4, len(raw), 0, enc)
    return count


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tier", default="native")
    p.add_argument("--wolf", default=str(ROOT / ".wolf-bin/wolf"))
    p.add_argument("--fuzz-rounds", type=int, default=300000)
    a = p.parse_args()

    diff_bin = ROOT / "target" / a.tier / "zlib-inflate-diff-test"
    assert diff_bin.is_file(), f"missing {diff_bin}"
    failures = 0

    def row(name: str, ok: bool, detail: str):
        nonlocal failures
        if not ok:
            failures += 1
        print(("PASS " if ok else "FAIL ") + f"{name} {detail}", flush=True)

    # 1. Work row: input buffer reads per compressed byte (dynamic and fixed).
    dyn_in, dyn_reads, fix_in, fix_reads = instrument_src_reads(a.wolf, a.tier)
    dyn_ratio = dyn_reads / max(dyn_in, 1)
    fix_ratio = fix_reads / max(fix_in, 1)
    row(
        f"inflate-work-src-reads-{a.tier}",
        dyn_ratio <= 1.25 and fix_ratio <= 1.25,
        f"dynamic={dyn_reads}/{dyn_in} ({dyn_ratio:.2f}x, max 1.25x) fixed={fix_reads}/{fix_in} ({fix_ratio:.2f}x, max 1.25x)",
    )

    # 2. Batch differential: corpus + Python zlib matrix + every-byte resume splits.
    batch = bytearray()
    n_corpus = collect_corpus_cases(batch)
    n_matrix = collect_python_matrix_cases(batch)
    batch_file = ROOT / "target/codec" / f"inflate-diff-batch-{a.tier}.bin"
    batch_file.parent.mkdir(parents=True, exist_ok=True)
    batch_file.write_bytes(bytes(batch))
    res = subprocess.run([str(diff_bin), "--batch", str(batch_file)], capture_output=True, text=True, timeout=300)
    row(
        f"inflate-diff-corpus-matrix-{a.tier}",
        res.returncode == 0 and f"batch={n_corpus + n_matrix}" in res.stdout,
        f"corpus={n_corpus} matrix={n_matrix} exit={res.returncode} out={res.stdout.strip()!r} err={res.stderr.strip()[:120]!r}",
    )

    # 3. 300,000 mutated and truncated streams differential against start-commit decoder.
    res = subprocess.run([str(diff_bin), "--fuzz", str(a.fuzz_rounds)], capture_output=True, text=True, timeout=300)
    row(
        f"inflate-diff-fuzz-{a.tier}",
        res.returncode == 0 and f"rounds={a.fuzz_rounds}" in res.stdout,
        f"rounds={a.fuzz_rounds} exit={res.returncode} out={res.stdout.strip()!r} err={res.stderr.strip()[:120]!r}",
    )

    print(f"codec-inflate-diff: {failures} failures", flush=True)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
