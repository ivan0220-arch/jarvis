import io
import logging

import pytest

from development_manager.core.log_reader import read_log_tail
from jarvis.core.logger import JarvisLogger


@pytest.mark.parametrize(
    "content,expected",
    [
        (b"", []),
        (b"single", ["single"]),
        (b"one\ntwo\nthree\n", ["two", "three"]),
        (b"one\r\ntwo\r\nthree\r\n", ["two", "three"]),
        (b"one\n\nthree\n", ["", "three"]),
        (b"one\nbad-\xff\n", ["one", "bad-\ufffd"]),
    ],
)
def test_log_tail_formats(tmp_path, content, expected):
    path = tmp_path / "test.log"
    path.write_bytes(content)

    assert read_log_tail(path, 2) == expected


def test_log_tail_utf8(tmp_path):
    path = tmp_path / "unicode.log"

    path.write_text(
        "Первая запись\nВторая запись\nТретья запись\n",
        encoding="utf-8",
    )

    assert read_log_tail(
        path,
        2,
        block_size=7,
    ) == [
        "Вторая запись",
        "Третья запись",
    ]


def test_reads_only_required_blocks():
    reads = []

    class CountingStream(io.BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return super().read(size)

    class CountingPath:
        def open(self, mode):
            return CountingStream(
                b"old-record\n" * 300000
                + b"recent-one\nrecent-two\n"
            )

    result = read_log_tail(CountingPath(), 2)

    assert result == ["recent-one", "recent-two"]
    assert sum(reads) <= 8192


def test_read_limit():
    reads = []

    class CountingStream(io.BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return super().read(size)

    class CountingPath:
        def open(self, mode):
            return CountingStream(b"x" * 1000000)

    result = read_log_tail(
        CountingPath(),
        200,
        max_bytes=4096,
        block_size=512,
    )

    assert sum(reads) == 4096
    assert "exceeds read limit" in result[0]


def test_log_tail_masks_secrets(tmp_path):
    path = tmp_path / "security.log"

    path.write_text(
        "access_token=private-tail-token\n"
        "status=running\n",
        encoding="utf-8",
    )

    assert read_log_tail(path) == [
        "access_token=***",
        "status=running",
    ]


def test_partial_private_key_not_exposed(tmp_path):
    path = tmp_path / "pem.log"

    path.write_text(
        "private-key-material\n"
        "-----END PRIVATE KEY-----\n"
        "status=running\n",
        encoding="utf-8",
    )

    result = "\n".join(read_log_tail(path))

    assert "private-key-material" not in result
    assert "status=running" in result


def test_jarvis_logger_limited_history(tmp_path):
    instance = JarvisLogger.__new__(JarvisLogger)

    instance.logger = logging.Logger("tail-test")
    instance.log_file = tmp_path / "jarvis.log"

    instance.log_file.write_text(
        "first\nsecond\nthird\n",
        encoding="utf-8",
    )

    assert instance.get_logs(lines=2) == "second\nthird"
