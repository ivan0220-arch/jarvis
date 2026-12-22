import pytest

from development_manager.tools import reverse_engineering as re_tools


@pytest.fixture
def secure_sandbox(tmp_path, monkeypatch):
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()

    monkeypatch.setattr(re_tools, "SANDBOX_DIR", sandbox)

    return sandbox


def test_re_allows_sandbox_file(secure_sandbox):
    target = secure_sandbox / "sample.bin"
    target.write_bytes(b"test")

    assert re_tools._validate_path("sample.bin") == target


def test_re_rejects_sibling_directory(secure_sandbox):
    external = secure_sandbox.parent / "sandbox_backup"
    external.mkdir()

    target = external / "sample.bin"
    target.write_bytes(b"test")

    with pytest.raises(ValueError):
        re_tools._validate_path("../sandbox_backup/sample.bin")


def test_re_rejects_absolute_external_path(secure_sandbox):
    external = secure_sandbox.parent / "outside.bin"
    external.write_bytes(b"test")

    with pytest.raises(ValueError):
        re_tools._validate_path(str(external))


def test_re_rejects_parent_traversal(secure_sandbox):
    (secure_sandbox / "nested").mkdir()
    (secure_sandbox / "sample.bin").write_bytes(b"test")

    with pytest.raises(ValueError):
        re_tools._validate_path("nested/../sample.bin")


@pytest.mark.parametrize(
    "filename",
    [
        ".env",
        "keys.sqlite3",
        "private.pem",
        "application.log",
    ],
)
def test_re_rejects_sensitive_files(secure_sandbox, filename):
    (secure_sandbox / filename).write_bytes(b"test")

    with pytest.raises(ValueError):
        re_tools._validate_path(filename)


@pytest.mark.parametrize("value", [None, 42, True, [], {}])
def test_re_rejects_invalid_path_type(secure_sandbox, value):
    with pytest.raises(ValueError):
        re_tools._validate_path(value)


from development_manager.core.tool import ToolRequest


async def run_strings(secure_sandbox, data, **arguments):
    target = secure_sandbox / "strings.bin"
    target.write_bytes(data)

    return await re_tools.StringsExtractTool().run(
        ToolRequest(
            name="strings_extract",
            arguments={"path": target.name, **arguments},
        )
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {"min_length": 0},
        {"min_length": 4097},
        {"min_length": True},
        {"min_length": 1.5},
        {"max_results": 0},
        {"max_results": 1001},
        {"max_results": True},
        {"max_results": "invalid"},
    ],
)
async def test_re_strings_invalid_limits(
    secure_sandbox, arguments
):
    result = await run_strings(
        secure_sandbox,
        b"example\x00",
        **arguments,
    )

    assert result.success is False


async def test_re_strings_preserves_eof(secure_sandbox):
    result = await run_strings(
        secure_sandbox,
        b"first\x00last",
    )

    assert result.success is True
    assert result.output["strings"] == ["first", "last"]


async def test_re_strings_bounded_length(secure_sandbox):
    result = await run_strings(
        secure_sandbox,
        b"A" * 10000 + b"\x00",
    )

    assert result.success is True
    assert result.output["count"] == 1
    assert len(result.output["strings"][0]) == 4096


async def test_re_strings_numeric_arguments(secure_sandbox):
    result = await run_strings(
        secure_sandbox,
        b"first\x00second\x00",
        min_length="4",
        max_results="1",
    )

    assert result.success is True
    assert result.output["count"] == 1


async def test_re_strings_result_boundary(secure_sandbox):
    result = await run_strings(
        secure_sandbox,
        b"first\x00second\x00third\x00",
        max_results=2,
    )

    assert result.success is True
    assert result.output["count"] == 2


async def test_re_hash_rejects_file_growth(
    secure_sandbox, monkeypatch
):
    target = secure_sandbox / "growing.bin"
    target.write_bytes(b"123456789")

    monkeypatch.setattr(re_tools, "MAX_FILE_SIZE", 8)
    monkeypatch.setattr(
        re_tools, "_validate_path", lambda raw: target
    )

    result = await re_tools.HashFileTool().run(
        ToolRequest(
            name="hash_file",
            arguments={"path": target.name},
        )
    )

    assert result.success is False


async def test_re_strings_rejects_file_growth(
    secure_sandbox, monkeypatch
):
    target = secure_sandbox / "growing.bin"
    target.write_bytes(b"\x00" * 9)

    monkeypatch.setattr(re_tools, "MAX_FILE_SIZE", 8)
    monkeypatch.setattr(
        re_tools, "_validate_path", lambda raw: target
    )

    result = await re_tools.StringsExtractTool().run(
        ToolRequest(
            name="strings_extract",
            arguments={"path": target.name},
        )
    )

    assert result.success is False



@pytest.fixture
def fake_capstone(monkeypatch):
    import sys
    from types import SimpleNamespace

    calls = []

    class FakeCs:
        def __init__(self, arch, mode):
            calls.append(("init", arch, mode))

        def disasm(self, data, address):
            calls.append(("read", len(data)))
            return iter(())

    monkeypatch.setitem(
        sys.modules,
        "capstone",
        SimpleNamespace(
            Cs=FakeCs,
            CS_ARCH_X86=1,
            CS_MODE_32=2,
            CS_MODE_64=3,
        ),
    )

    return calls


@pytest.mark.parametrize(
    "arguments",
    [
        {"arch": "arm"},
        {"arch": None},
        {"arch": True},
        {"arch": []},
        {"max": 0},
        {"max": 1001},
        {"max": True},
        {"max": 1.5},
        {"max": "invalid"},
    ],
)
async def test_re_disassemble_invalid_arguments(
    secure_sandbox, fake_capstone, arguments
):
    target = secure_sandbox / "sample.bin"
    target.write_bytes(b"\x00" * 16)

    result = await re_tools.DisassembleTool().run(
        ToolRequest(
            name="disassemble",
            arguments={"path": target.name, **arguments},
        )
    )

    assert result.success is False
    assert fake_capstone == []


async def test_re_disassemble_bounded_read(
    secure_sandbox, fake_capstone, monkeypatch
):
    from pathlib import Path

    target = secure_sandbox / "sample.bin"
    target.write_bytes(b"\x00" * 8192)

    def forbidden_read_bytes(self):
        raise AssertionError("Unbounded read_bytes is forbidden")

    monkeypatch.setattr(
        Path, "read_bytes", forbidden_read_bytes
    )

    result = await re_tools.DisassembleTool().run(
        ToolRequest(
            name="disassemble",
            arguments={
                "path": target.name,
                "arch": "x64",
                "max": 10,
            },
        )
    )

    assert result.success is True
    assert ("read", 4096) in fake_capstone


async def test_re_disassemble_numeric_argument(
    secure_sandbox, fake_capstone
):
    target = secure_sandbox / "sample.bin"
    target.write_bytes(b"\x00" * 16)

    result = await re_tools.DisassembleTool().run(
        ToolRequest(
            name="disassemble",
            arguments={
                "path": target.name,
                "arch": "x86",
                "max": "10",
            },
        )
    )

    assert result.success is True



@pytest.fixture
def fake_pe_parser(monkeypatch):
    import sys
    from types import SimpleNamespace

    calls = []

    pe = SimpleNamespace(
        FILE_HEADER=SimpleNamespace(
            Machine=0x8664,
            TimeDateStamp=0,
            Characteristics=0,
        ),
        sections=[],
        DIRECTORY_ENTRY_IMPORT=[],
        close=lambda: calls.append("closed"),
    )

    def parse(*args, **kwargs):
        calls.append((args, kwargs))
        return pe

    monkeypatch.setitem(
        sys.modules,
        "pefile",
        SimpleNamespace(PE=parse),
    )

    return pe, calls


async def run_binary_info(secure_sandbox, data):
    target = secure_sandbox / "binary.bin"
    target.write_bytes(data)

    return await re_tools.BinaryInfoTool().run(
        ToolRequest(
            name="binary_info",
            arguments={"path": target.name},
        )
    )


async def test_re_binary_parse_size_limit(
    secure_sandbox, fake_pe_parser, monkeypatch
):
    pe, calls = fake_pe_parser

    monkeypatch.setattr(
        re_tools, "MAX_BINARY_PARSE_BYTES", 8,
        raising=False,
    )

    result = await run_binary_info(
        secure_sandbox, b"MZ" + b"\x00" * 10
    )

    assert result.success is False
    assert calls == []


async def test_re_binary_pe_snapshot_and_close(
    secure_sandbox, fake_pe_parser
):
    pe, calls = fake_pe_parser
    data = b"MZ" + b"\x00" * 10

    result = await run_binary_info(secure_sandbox, data)

    assert result.success is True
    assert calls[0][1]["data"] == data
    assert calls[-1] == "closed"


async def test_re_binary_pe_section_limit(
    secure_sandbox, fake_pe_parser, monkeypatch
):
    from types import SimpleNamespace

    pe, calls = fake_pe_parser

    monkeypatch.setattr(
        re_tools, "MAX_BINARY_SECTIONS", 1,
        raising=False,
    )

    section = SimpleNamespace(
        Name=b"test",
        SizeOfRawData=0,
        get_entropy=lambda: 0.0,
    )

    pe.sections = [section, section]

    result = await run_binary_info(
        secure_sandbox, b"MZ" + b"\x00" * 10
    )

    assert result.success is False


async def test_re_binary_pe_import_limit(
    secure_sandbox, fake_pe_parser, monkeypatch
):
    from types import SimpleNamespace

    pe, calls = fake_pe_parser

    monkeypatch.setattr(
        re_tools, "MAX_BINARY_IMPORTS", 1,
        raising=False,
    )

    pe.DIRECTORY_ENTRY_IMPORT = [
        SimpleNamespace(
            dll=b"test.dll",
            imports=[
                SimpleNamespace(name=b"function1"),
                SimpleNamespace(name=b"function2"),
            ],
        )
    ]

    result = await run_binary_info(
        secure_sandbox, b"MZ" + b"\x00" * 10
    )

    assert result.success is False


@pytest.fixture
def fake_elf_parser(monkeypatch):
    import sys
    from types import SimpleNamespace

    class FakeELF:
        elfclass = 64
        sections = []

        def __init__(self, stream):
            self.stream = stream

        def __getitem__(self, key):
            return {
                "e_machine": "EM_X86_64",
                "e_entry": 0,
            }[key]

        def num_sections(self):
            return len(self.sections)

        def iter_sections(self):
            return iter(self.sections)

    monkeypatch.setitem(
        sys.modules,
        "elftools.elf.elffile",
        SimpleNamespace(ELFFile=FakeELF),
    )

    return FakeELF


async def test_re_binary_elf_section_limit(
    secure_sandbox, fake_elf_parser, monkeypatch
):
    from types import SimpleNamespace

    monkeypatch.setattr(
        re_tools, "MAX_BINARY_SECTIONS", 1,
        raising=False,
    )

    fake_elf_parser.sections = [
        SimpleNamespace(name="first"),
        SimpleNamespace(name="second"),
    ]

    result = await run_binary_info(
        secure_sandbox, b"\x7fELF" + b"\x00" * 10
    )

    assert result.success is False


async def test_re_binary_elf_name_limit(
    secure_sandbox, fake_elf_parser
):
    from types import SimpleNamespace

    fake_elf_parser.sections = [
        SimpleNamespace(name="x" * 1000)
    ]

    result = await run_binary_info(
        secure_sandbox, b"\x7fELF" + b"\x00" * 10
    )

    assert result.success is False
