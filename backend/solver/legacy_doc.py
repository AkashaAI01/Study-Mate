"""Text of an old Word .doc file (Word 97-2003), in plain Python. Macros are never run."""

import re
import struct

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
END = 0xFFFFFFFA  # sector numbers from here up are markers


def _streams(data: bytes) -> dict[str, bytes]:
    """The named streams inside the OLE container."""
    size = 1 << struct.unpack_from("<H", data, 0x1E)[0]
    mini = 1 << struct.unpack_from("<H", data, 0x20)[0]
    fat_count, directory, _, cutoff, mini_start, _, difat, difat_count = struct.unpack_from("<8I", data, 0x2C)

    def sector(number: int) -> bytes:
        return data[(number + 1) * size : (number + 2) * size]

    def ints(raw: bytes) -> list[int]:
        return list(struct.unpack(f"<{len(raw) // 4}I", raw[: len(raw) // 4 * 4]))

    places = ints(data[0x4C:0x200])
    for _ in range(min(difat_count, 1000)):
        entries = ints(sector(difat))
        places, difat = places + entries[:-1], entries[-1]
    fat = [n for place in places[:fat_count] if place < END for n in ints(sector(place))]

    def chain(start: int, table: list[int], read) -> bytes:
        parts, seen = [], set()
        while start < END and start < len(table) and start not in seen:
            seen.add(start)
            parts.append(read(start))
            start = table[start]
        return b"".join(parts)

    entries = chain(directory, fat, sector)
    found = []
    for offset in range(0, len(entries) - 127, 128):
        length, kind = struct.unpack_from("<HB", entries, offset + 0x40)
        if kind in (2, 5):
            name = entries[offset : offset + max(0, length - 2)].decode("utf-16-le", "replace")
            start, stream_size = struct.unpack_from("<II", entries, offset + 0x74)
            found.append((name, kind, start, stream_size))
    root = next(e for e in found if e[1] == 5)
    mini_data = chain(root[2], fat, sector)
    mini_fat = ints(chain(mini_start, fat, sector))
    streams = {}
    for name, kind, start, stream_size in found:
        if kind != 2:
            continue
        if stream_size < cutoff:
            raw = chain(start, mini_fat, lambda n: mini_data[n * mini : (n + 1) * mini])
        else:
            raw = chain(start, fat, sector)
        streams[name] = raw[:stream_size]
    return streams


def doc_text(data: bytes) -> str:
    """Raises ValueError if this is not a readable Word document."""
    streams = _streams(data)
    word = streams.get("WordDocument")
    if not word or struct.unpack_from("<H", word, 0)[0] != 0xA5EC:
        raise ValueError("not a Word 97-2003 document")
    flags = struct.unpack_from("<H", word, 0x0A)[0]
    if flags & 0x0100:
        raise ValueError("password protected")
    table = streams["1Table" if flags & 0x0200 else "0Table"]
    body_length = struct.unpack_from("<I", word, 0x4C)[0]
    start, length = struct.unpack_from("<II", word, 0x01A2)
    clx = table[start : start + length]
    at = 0
    while at < len(clx) and clx[at] == 1:  # formatting blocks come before the piece table
        at += 3 + struct.unpack_from("<H", clx, at + 1)[0]
    if at >= len(clx) or clx[at] != 2:
        raise ValueError("no piece table")
    size = struct.unpack_from("<I", clx, at + 1)[0]
    pieces = clx[at + 5 : at + 5 + size]
    count = (len(pieces) - 4) // 12
    positions = struct.unpack_from(f"<{count + 1}I", pieces, 0)
    text = []
    for i in range(count):
        chars = min(positions[i + 1], body_length) - positions[i]
        if chars <= 0:
            continue
        place = struct.unpack_from("<I", pieces, 4 * (count + 1) + 8 * i + 2)[0]
        if place & 0x40000000:  # one byte per character
            begin = (place & 0x3FFFFFFF) // 2
            text.append(word[begin : begin + chars].decode("cp1252", "replace"))
        else:
            text.append(word[place : place + 2 * chars].decode("utf-16-le", "replace"))
    return _clean("".join(text))


def _clean(text: str) -> str:
    text = re.sub(r"\x13[^\x13\x14\x15]*\x14?", "", text)  # field codes: keep only the result
    text = text.replace("\x07\x07", "\n").replace("\x07", " | ")  # table cells and rows
    text = re.sub(r"[\r\x0b\x0c]", "\n", text)
    return re.sub(r"[\x00-\x08\x0e-\x1f]", "", text)