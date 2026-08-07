"""scan_folder() walks a source directory and yields FileEntry objects
with destination paths mirroring the source tree under the target root.
"""
from __future__ import annotations

import os

from copyapp import FileEntry, scan_folder


def test_scan_empty_folder(tmp_src, tmp_dst):
    entries, next_id = scan_folder(str(tmp_src), str(tmp_dst), start_id=0)
    assert entries == []
    assert next_id == 0


def test_scan_returns_one_entry_per_file(tmp_src, tmp_dst):
    (tmp_src / "a.txt").write_bytes(b"a")
    (tmp_src / "sub").mkdir()
    (tmp_src / "sub" / "b.txt").write_bytes(b"b" * 5)
    (tmp_src / "sub" / "c.bin").write_bytes(b"c" * 7)

    entries, next_id = scan_folder(str(tmp_src), str(tmp_dst), start_id=0)

    by_name = {os.path.basename(e.src_path): e for e in entries}
    assert set(by_name) == {"a.txt", "b.txt", "c.bin"}
    assert by_name["a.txt"].size == 1
    assert by_name["b.txt"].size == 5
    assert by_name["c.bin"].size == 7
    assert by_name["a.txt"].dst_path == str(tmp_dst / "a.txt")
    assert by_name["b.txt"].dst_path == str(tmp_dst / "sub" / "b.txt")
    assert by_name["c.bin"].dst_path == str(tmp_dst / "sub" / "c.bin")
    # file_id is a monotonic counter starting at start_id
    ids = [e.file_id for e in entries]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert ids[0] == 0
    assert next_id == len(entries)


def test_scan_skips_symlinks(tmp_src, tmp_dst):
    (tmp_src / "real.txt").write_bytes(b"hi")
    try:
        os.symlink(str(tmp_src / "real.txt"), str(tmp_src / "link.txt"))
    except (OSError, NotImplementedError):
        pytest.skip = None  # type: ignore
        return  # symlinks unsupported on this platform
    entries, _ = scan_folder(str(tmp_src), str(tmp_dst), start_id=0)
    names = {os.path.basename(e.src_path) for e in entries}
    assert names == {"real.txt"}
