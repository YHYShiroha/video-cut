"""MP4/mov 关键帧快速解析：只读 moov 原子，不读媒体数据。

用途：把大视频（如 23GB）的关键帧扫描从"读全文件（约 4 分钟）"降到"毫秒级"。
原理：MP4 的 stss（sync sample 表）+ stts/stsc/stco/stsz 都在 moov 里，
     可直接算出每个关键帧的 PTS 与文件字节偏移，无需触碰 mdat 媒体数据。

任何解析异常一律返回 None，调用方回退到 ffprobe 全量扫描（保证健壮）。
"""

from __future__ import annotations

import struct
from pathlib import Path

from videocut.models import Keyframe


def parse_mp4_keyframes(path: Path) -> list[Keyframe] | None:
    """从 MP4 读取关键帧列表；非 MP4 或解析失败返回 None。"""
    try:
        file_size = Path(path).stat().st_size
        with open(path, "rb") as f:
            moov = _find_moov(f, file_size)
            if moov is None:
                return None
            start, end = moov
            data = _read_at(f, start, end - start)
        return _extract_from_moov(data)
    except Exception:
        return None


# --------------------------------------------------------------------------
# 顶层：定位 moov
# --------------------------------------------------------------------------


def _read_at(f, pos: int, size: int) -> bytes:
    f.seek(pos)
    return f.read(size)


def _find_moov(f, file_size: int) -> tuple[int, int] | None:
    """在顶层 box 链中定位 moov（可跨过巨大的 mdat，只读 box 头）。"""
    pos = 0
    while pos + 8 <= file_size:
        header = _read_at(f, pos, 8)
        if len(header) < 8:
            return None
        size = struct.unpack(">I", header[:4])[0]
        btype = header[4:8]
        header_len = 8
        if size == 1:
            largesize = _read_at(f, pos + 8, 8)
            size = struct.unpack(">Q", largesize)[0]
            header_len = 16
        elif size == 0:
            size = file_size - pos
        if size < header_len or pos + size > file_size:
            return None
        if btype == b"moov":
            return pos, pos + size
        pos += size
    return None


# --------------------------------------------------------------------------
# moov 内部解析
# --------------------------------------------------------------------------


def _boxes(data: bytes, start: int, end: int) -> list[tuple[bytes, int, int]]:
    boxes: list[tuple[bytes, int, int]] = []
    pos = start
    while pos + 8 <= end:
        size = struct.unpack(">I", data[pos:pos + 4])[0]
        btype = data[pos + 4:pos + 8]
        header_len = 8
        if size == 1:
            size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
            header_len = 16
        elif size == 0:
            size = end - pos
        if size < header_len or pos + size > end:
            break
        boxes.append((btype, pos, pos + size))
        pos += size
    return boxes


def _children(data: bytes, box_start: int, box_end: int) -> list[tuple[bytes, int, int]]:
    """迭代容器 box 的子 box（自动跳过容器自身头部）。"""
    if box_end - box_start < 8:
        return []
    size = struct.unpack(">I", data[box_start:box_start + 4])[0]
    header_len = 16 if size == 1 else 8
    return _boxes(data, box_start + header_len, box_end)


def _child(data: bytes, parent_start: int, parent_end: int, want: bytes) -> tuple[int, int] | None:
    for btype, s, e in _children(data, parent_start, parent_end):
        if btype == want:
            return s, e
    return None


def _stbl(data: bytes, trak_start: int, trak_end: int) -> tuple[int, int] | None:
    mdia = _child(data, trak_start, trak_end, b"mdia")
    if mdia is None:
        return None
    minf = _child(data, mdia[0], mdia[1], b"minf")
    if minf is None:
        return None
    return _child(data, minf[0], minf[1], b"stbl")


def _mdhd_timescale(data: bytes, mdhd: tuple[int, int]) -> int | None:
    s, e = mdhd
    if e - s < 24:
        return None
    version = data[s + 8]
    if version == 1:
        off = s + 8 + 4 + 16  # version/flags(4) + creation(8) + modification(8)
    else:
        off = s + 8 + 4 + 8  # version/flags(4) + creation(4) + modification(4)
    if e - off < 4:
        return None
    return struct.unpack(">I", data[off:off + 4])[0]


def _extract_from_moov(data: bytes) -> list[Keyframe] | None:
    if len(data) < 8:
        return None
    traks = [b for b in _children(data, 0, len(data)) if b[0] == b"trak"]
    for _, ts, te in traks:
        stbl = _stbl(data, ts, te)
        if stbl is None:
            continue
        sub = {b[0]: (b[1], b[2]) for b in _children(data, stbl[0], stbl[1])}
        if b"stss" not in sub or b"stts" not in sub or b"stsc" not in sub:
            continue
        stco = sub.get(b"stco") or sub.get(b"co64")
        if stco is None or b"stsz" not in sub:
            continue
        mdhd = _child(data, ts, te, b"mdia")
        mdhd = _child(data, mdhd[0], mdhd[1], b"mdhd") if mdhd else None
        timescale = _mdhd_timescale(data, mdhd) if mdhd else None
        kfs = _build_keyframes(data, sub, stco, timescale)
        if kfs:
            return kfs
    return None


# --------------------------------------------------------------------------
# 各 sample table box 解析
# --------------------------------------------------------------------------


def _full_payload(data: bytes, box: tuple[int, int]) -> bytes:
    s, e = box
    return data[s + 8:e]  # 跳过 size(4)+type(4)


def _parse_stts(data: bytes, box: tuple[int, int]) -> list[tuple[int, int]]:
    payload = _full_payload(data, box)
    if len(payload) < 8:
        return []
    count = struct.unpack(">I", payload[4:8])[0]
    entries: list[tuple[int, int]] = []
    off = 8
    for _ in range(count):
        if off + 8 > len(payload):
            break
        n = struct.unpack(">I", payload[off:off + 4])[0]
        d = struct.unpack(">I", payload[off + 4:off + 8])[0]
        entries.append((n, d))
        off += 8
    return entries


def _parse_stss(data: bytes, box: tuple[int, int]) -> list[int]:
    payload = _full_payload(data, box)
    if len(payload) < 8:
        return []
    count = struct.unpack(">I", payload[4:8])[0]
    nums: list[int] = []
    off = 8
    for _ in range(count):
        if off + 4 > len(payload):
            break
        nums.append(struct.unpack(">I", payload[off:off + 4])[0])
        off += 4
    return nums


def _parse_stsc(data: bytes, box: tuple[int, int]) -> list[tuple[int, int, int]]:
    payload = _full_payload(data, box)
    if len(payload) < 8:
        return []
    count = struct.unpack(">I", payload[4:8])[0]
    entries: list[tuple[int, int, int]] = []
    off = 8
    for _ in range(count):
        if off + 12 > len(payload):
            break
        fc = struct.unpack(">I", payload[off:off + 4])[0]
        spc = struct.unpack(">I", payload[off + 4:off + 8])[0]
        sdi = struct.unpack(">I", payload[off + 8:off + 12])[0]
        entries.append((fc, spc, sdi))
        off += 12
    return entries


def _parse_stco(data: bytes, box: tuple[int, int]) -> list[int]:
    payload = _full_payload(data, box)
    if len(payload) < 8:
        return []
    count = struct.unpack(">I", payload[4:8])[0]
    width = 8 if data[box[0] + 4:box[0] + 8] == b"co64" else 4
    offsets: list[int] = []
    off = 8
    for _ in range(count):
        if off + width > len(payload):
            break
        offsets.append(struct.unpack(">Q" if width == 8 else ">I", payload[off:off + width])[0])
        off += width
    return offsets


def _parse_stsz(data: bytes, box: tuple[int, int]) -> list[int]:
    payload = _full_payload(data, box)
    if len(payload) < 12:
        return []
    sample_size = struct.unpack(">I", payload[4:8])[0]
    count = struct.unpack(">I", payload[8:12])[0]
    if sample_size != 0:
        return [sample_size] * count
    sizes: list[int] = []
    off = 12
    for _ in range(count):
        if off + 4 > len(payload):
            break
        sizes.append(struct.unpack(">I", payload[off:off + 4])[0])
        off += 4
    return sizes


# --------------------------------------------------------------------------
# 组装关键帧
# --------------------------------------------------------------------------


def _build_keyframes(
    data: bytes,
    sub: dict[bytes, tuple[int, int]],
    stco_box: tuple[int, int],
    timescale: int | None,
) -> list[Keyframe] | None:
    stts = _parse_stts(data, sub[b"stts"])
    stss = _parse_stss(data, sub[b"stss"])
    stsc = _parse_stsc(data, sub[b"stsc"])
    stco = _parse_stco(data, stco_box)
    stsz = _parse_stsz(data, sub[b"stsz"])
    if not (stss and stco and stsz and timescale):
        return None

    sample_count = len(stsz)
    if sample_count == 0:
        return None

    # 每个样本的 PTS（由 stts 累加）
    pts = [0.0] * sample_count
    t = 0.0
    idx = 0
    for cnt, delta in stts:
        for _ in range(cnt):
            if idx >= sample_count:
                break
            pts[idx] = t
            t += delta
            idx += 1
    if idx < sample_count:
        return None  # stts 覆盖不满 stsz，数据不一致

    # 每个样本的文件偏移（stsc 映射样本→chunk，stco 给 chunk 偏移，stsz 累加）
    offsets = _sample_offsets(stsc, stco, stsz, sample_count)
    if offsets is None:
        return None

    return [
        Keyframe(pts_time=pts[sample_no - 1] / timescale, pkt_pos=offsets[sample_no - 1])
        for sample_no in stss
        if 1 <= sample_no <= sample_count
    ]


def _sample_offsets(
    stsc: list[tuple[int, int, int]],
    stco: list[int],
    stsz: list[int],
    sample_count: int,
) -> list[int] | None:
    chunks = len(stco)
    if chunks == 0:
        return None
    chunk_first: list[int] = []
    chunk_spc: list[int] = []
    total = 0
    for k, (first_chunk, spc, _sdi) in enumerate(stsc):
        last_chunk = (stsc[k + 1][0] - 1) if k + 1 < len(stsc) else chunks
        for c in range(first_chunk, last_chunk + 1):
            chunk_first.append(total)
            chunk_spc.append(spc)
            total += spc
            if len(chunk_first) >= chunks:
                break
        if len(chunk_first) >= chunks:
            break
    if total != sample_count or len(chunk_first) < chunks:
        return None

    offsets = [0] * sample_count
    for c in range(chunks):
        start = chunk_first[c]
        n = chunk_spc[c]
        off = stco[c]
        for j in range(n):
            idx = start + j
            if idx >= sample_count:
                break
            offsets[idx] = off
            off += stsz[idx]
    return offsets
