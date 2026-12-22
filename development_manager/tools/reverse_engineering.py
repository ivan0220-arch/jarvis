from __future__ import annotations

import hashlib
from pathlib import Path

from development_manager.core.tool import Tool, ToolRequest, ToolResult
from development_manager.security.path_policy import FileAccessPolicy


SANDBOX_DIR = Path("development_manager/storage/sandbox").absolute()
SANDBOX_DIR.mkdir(parents=True, exist_ok=True)

# #196: максимальный размер файла для анализа (100 МБ)
MAX_FILE_SIZE = 100 * 1024 * 1024


MAX_STRING_LENGTH = 4096
MAX_STRINGS_RESULTS = 1000
READ_CHUNK_SIZE = 65536


def _bounded_int(value, name: str, maximum: int) -> int:
    if isinstance(value, str):
        if (
            not value.isascii()
            or not value.isdecimal()
            or len(value) > 10
        ):
            raise ValueError(f"Invalid {name}")

        value = int(value)

    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(
            f"{name} must be between 1 and {maximum}"
        )

    return value


def _iter_file_chunks(path: Path):
    total = 0

    with path.open("rb") as stream:
        while True:
            remaining = MAX_FILE_SIZE - total

            chunk = stream.read(
                min(READ_CHUNK_SIZE, remaining + 1)
            )

            if not chunk:
                break

            total += len(chunk)

            if total > MAX_FILE_SIZE:
                raise ValueError("File size limit exceeded")

            yield chunk



def _validate_path(raw: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("A valid 'path' is required")

    try:
        root = SANDBOX_DIR.absolute()

        if not root.is_dir():
            raise ValueError("Sandbox directory is unavailable")

        if (
            root.is_symlink()
            or root.is_junction()
            or root.resolve(strict=True) != root
        ):
            raise ValueError("Sandbox directory was redirected")

        policy = FileAccessPolicy(root)
        candidate = policy.resolve_read_path(raw)

        if not candidate.is_file():
            raise ValueError("Path is not a file")

        size = candidate.stat().st_size

        if size > MAX_FILE_SIZE:
            raise ValueError(
                f"File too large: {size} bytes (max {MAX_FILE_SIZE})"
            )

        return candidate

    except FileNotFoundError:
        raise ValueError("File not found in sandbox") from None

    except PermissionError as exc:
        raise ValueError(
            f"Path outside sandbox or forbidden: {exc}"
        ) from None

    except OSError as exc:
        raise ValueError(f"Sandbox access failed: {exc}") from None


MAX_BINARY_PARSE_BYTES = 16 * 1024 * 1024
MAX_BINARY_SECTIONS = 256
MAX_BINARY_LIBRARIES = 256
MAX_BINARY_IMPORTS = 4096
MAX_BINARY_NAME_LENGTH = 256


def _bounded_binary_name(value) -> str:
    if isinstance(value, bytes):
        value = value.decode(errors="ignore")

    if not isinstance(value, str):
        raise ValueError("Invalid binary name")

    if len(value) > MAX_BINARY_NAME_LENGTH:
        raise ValueError("Binary name length limit exceeded")

    return value


class BinaryInfoTool(Tool):
    """Inspect bounded PE and ELF file snapshots."""

    name = "binary_info"

    def _failure(self, error: str) -> ToolResult:
        return ToolResult(
            tool=self.name,
            success=False,
            error=error,
        )

    async def run(self, request: ToolRequest) -> ToolResult:
        try:
            path = _validate_path(
                request.arguments.get("path", "")
            )

            limit = min(
                MAX_FILE_SIZE,
                MAX_BINARY_PARSE_BYTES,
            )

            with path.open("rb") as stream:
                data = stream.read(limit + 1)

            if len(data) > limit:
                return self._failure(
                    "Binary parse size limit exceeded"
                )

        except (ValueError, OSError) as exc:
            return self._failure(str(exc))

        magic = data[:4]

        if magic[:2] == b"MZ":
            return self._pe_info(data)

        if magic == b"\\x7fELF":
            return self._elf_info(data)

        return self._failure(
            f"Unknown format (magic: {magic.hex()})"
        )

    def _pe_info(self, data: bytes) -> ToolResult:
        try:
            from contextlib import closing
            import pefile

            with closing(
                pefile.PE(data=data, fast_load=True)
            ) as pe:

                if len(pe.sections) > MAX_BINARY_SECTIONS:
                    raise ValueError("PE section limit exceeded")

                sections = []
                total_section_bytes = 0

                for section in pe.sections:
                    size = section.SizeOfRawData

                    if size < 0:
                        raise ValueError("Invalid PE section size")

                    total_section_bytes += size

                    if total_section_bytes > len(data):
                        raise ValueError(
                            "PE section bytes limit exceeded"
                        )

                    sections.append({
                        "name": _bounded_binary_name(
                            section.Name
                        ).strip("\\x00"),
                        "size": size,
                        "entropy": round(
                            section.get_entropy(), 2
                        ),
                    })

                imports = []
                total_imports = 0

                for index, entry in enumerate(
                    getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])
                ):
                    if index >= MAX_BINARY_LIBRARIES:
                        raise ValueError(
                            "PE library limit exceeded"
                        )

                    functions = []

                    for imp in entry.imports:
                        total_imports += 1

                        if total_imports > MAX_BINARY_IMPORTS:
                            raise ValueError(
                                "PE import limit exceeded"
                            )

                        if imp.name:
                            functions.append(
                                _bounded_binary_name(imp.name)
                            )

                    imports.append({
                        "dll": _bounded_binary_name(entry.dll),
                        "functions": functions,
                    })

                return ToolResult(
                    tool=self.name,
                    success=True,
                    output={
                        "format": "PE",
                        "machine": hex(pe.FILE_HEADER.Machine),
                        "timestamp": pe.FILE_HEADER.TimeDateStamp,
                        "sections": sections,
                        "imports": imports,
                        "is_dll": bool(
                            pe.FILE_HEADER.Characteristics & 0x2000
                        ),
                    },
                )

        except Exception as exc:
            return self._failure(f"PE parse failed: {exc}")

    def _elf_info(self, data: bytes) -> ToolResult:
        try:
            from io import BytesIO
            from elftools.elf.elffile import ELFFile

            with BytesIO(data) as stream:
                elf = ELFFile(stream)

                if elf.num_sections() > MAX_BINARY_SECTIONS:
                    raise ValueError("ELF section limit exceeded")

                sections = []

                for section in elf.iter_sections():
                    if len(sections) >= MAX_BINARY_SECTIONS:
                        raise ValueError(
                            "ELF section limit exceeded"
                        )

                    sections.append(
                        _bounded_binary_name(section.name)
                    )

                return ToolResult(
                    tool=self.name,
                    success=True,
                    output={
                        "format": "ELF",
                        "class": elf.elfclass,
                        "machine": elf["e_machine"],
                        "entry": hex(elf["e_entry"]),
                        "sections": sections,
                    },
                )

        except Exception as exc:
            return self._failure(f"ELF parse failed: {exc}")


class StringsExtractTool(Tool):
    """Извлечение печатных строк (ASCII, min length 4)."""

    name = "strings_extract"

    async def run(self, request: ToolRequest) -> ToolResult:
        try:
            path = _validate_path(request.arguments.get("path", ""))

            min_len = _bounded_int(
                request.arguments.get("min_length", 4),
                "min_length",
                MAX_STRING_LENGTH,
            )

            max_results = _bounded_int(
                request.arguments.get("max_results", 200),
                "max_results",
                MAX_STRINGS_RESULTS,
            )

            strings: list[str] = []
            current = bytearray()

            for chunk in _iter_file_chunks(path):
                for byte in chunk:
                    if 32 <= byte < 127:
                        if len(current) < MAX_STRING_LENGTH:
                            current.append(byte)
                    else:
                        if len(current) >= min_len:
                            strings.append(current.decode("ascii"))

                        current.clear()

                        if len(strings) >= max_results:
                            break

                if len(strings) >= max_results:
                    break
            else:
                if len(current) >= min_len:
                    strings.append(current.decode("ascii"))

            return ToolResult(
                tool=self.name,
                success=True,
                output={
                    "count": len(strings),
                    "strings": strings,
                },
            )

        except (ValueError, OSError) as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=str(exc),
            )


class HashFileTool(Tool):
    """MD5, SHA1, SHA256 файла."""

    name = "hash_file"

    async def run(self, request: ToolRequest) -> ToolResult:
        try:
            path = _validate_path(request.arguments.get("path", ""))

            md5 = hashlib.md5()
            sha1 = hashlib.sha1()
            sha256 = hashlib.sha256()
            total = 0

            for chunk in _iter_file_chunks(path):
                total += len(chunk)

                md5.update(chunk)
                sha1.update(chunk)
                sha256.update(chunk)

            return ToolResult(
                tool=self.name,
                success=True,
                output={
                    "path": path.name,
                    "size_bytes": total,
                    "md5": md5.hexdigest(),
                    "sha1": sha1.hexdigest(),
                    "sha256": sha256.hexdigest(),
                },
            )

        except (ValueError, OSError) as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=str(exc),
            )


class DisassembleTool(Tool):
    """Дизассемблирование x86/x64 через capstone (первые N байт)."""

    name = "disassemble"

    async def run(self, request: ToolRequest) -> ToolResult:
        def failure(error: str) -> ToolResult:
            return ToolResult(
                tool=self.name,
                success=False,
                error=error,
            )

        try:
            path = _validate_path(
                request.arguments.get("path", "")
            )

            arch_name = request.arguments.get("arch", "x64")

            if not isinstance(arch_name, str) or arch_name not in (
                "x86", "x64"
            ):
                return failure("Unsupported architecture")

            max_instructions = _bounded_int(
                request.arguments.get("max", 50),
                "max",
                1000,
            )

            with path.open("rb") as stream:
                data = stream.read(
                    min(4096, MAX_FILE_SIZE + 1)
                )

            if len(data) > MAX_FILE_SIZE:
                return failure("File size limit exceeded")

        except (ValueError, OSError) as exc:
            return failure(str(exc))

        try:
            from itertools import islice
            from capstone import Cs, CS_ARCH_X86, CS_MODE_32, CS_MODE_64

        except ImportError:
            return failure("capstone not installed")

        try:
            mode = (
                CS_MODE_64 if arch_name == "x64"
                else CS_MODE_32
            )

            md = Cs(CS_ARCH_X86, mode)

            instructions = [
                f"0x{insn.address:x}: {insn.mnemonic} {insn.op_str}"
                for insn in islice(
                    md.disasm(data, 0x1000),
                    max_instructions,
                )
            ]

        except Exception as exc:
            return failure(f"Disassembly failed: {exc}")

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "arch": arch_name,
                "count": len(instructions),
                "instructions": instructions,
            },
        )
