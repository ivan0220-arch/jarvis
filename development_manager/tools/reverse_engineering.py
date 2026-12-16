from __future__ import annotations

import hashlib
from pathlib import Path

from development_manager.core.tool import Tool, ToolRequest, ToolResult


SANDBOX_DIR = Path("development_manager/storage/sandbox")
SANDBOX_DIR.mkdir(parents=True, exist_ok=True)

# #196: максимальный размер файла для анализа (100 МБ)
MAX_FILE_SIZE = 100 * 1024 * 1024


def _validate_path(raw: str) -> Path:
    """Проверяет, что файл внутри sandbox, существует и не слишком большой."""
    if not raw:
        raise ValueError("Argument 'path' is required")

    candidate = (SANDBOX_DIR / raw).resolve()

    if not str(candidate).startswith(str(SANDBOX_DIR.resolve())):
        raise ValueError(f"Path outside sandbox: {raw}")

    if not candidate.is_file():
        raise ValueError(f"File not found in sandbox: {raw}")

    # #196: лимит размера
    size = candidate.stat().st_size
    if size > MAX_FILE_SIZE:
        raise ValueError(
            f"File too large: {size} bytes (max {MAX_FILE_SIZE})"
        )

    return candidate


class BinaryInfoTool(Tool):
    """Анализ заголовка PE (Windows) или ELF (Linux)."""

    name = "binary_info"

    async def run(self, request: ToolRequest) -> ToolResult:
        try:
            path = _validate_path(request.arguments.get("path", ""))
        except ValueError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        try:
            with open(path, "rb") as f:
                magic = f.read(4)
        except OSError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        if magic[:2] == b"MZ":
            return self._pe_info(path)
        if magic == b"\x7fELF":
            return self._elf_info(path)
        return ToolResult(
            tool=self.name,
            success=False,
            error=f"Unknown format (magic: {magic.hex()})",
        )

    def _pe_info(self, path: Path) -> ToolResult:
        try:
            import pefile
            pe = pefile.PE(str(path), fast_load=True)
        except Exception as exc:
            return ToolResult(tool=self.name, success=False, error=f"PE parse failed: {exc}")

        imports = []
        if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
            for entry in pe.DIRECTORY_ENTRY_IMPORT:
                imports.append({
                    "dll": entry.dll.decode(errors="ignore"),
                    "functions": [imp.name.decode(errors="ignore") for imp in entry.imports if imp.name],
                })

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "format": "PE",
                "machine": hex(pe.FILE_HEADER.Machine),
                "timestamp": pe.FILE_HEADER.TimeDateStamp,
                "sections": [
                    {"name": s.Name.decode(errors="ignore").strip("\x00"),
                     "size": s.SizeOfRawData,
                     "entropy": round(s.get_entropy(), 2)}
                    for s in pe.sections
                ],
                "imports": imports,
                "is_dll": bool(pe.FILE_HEADER.Characteristics & 0x2000),
            },
        )

    def _elf_info(self, path: Path) -> ToolResult:
        try:
            from elftools.elf.elffile import ELFFile
            with open(path, "rb") as f:
                elf = ELFFile(f)
                return ToolResult(
                    tool=self.name,
                    success=True,
                    output={
                        "format": "ELF",
                        "class": elf.elfclass,
                        "machine": elf["e_machine"],
                        "entry": hex(elf["e_entry"]),
                        "sections": [s.name for s in elf.iter_sections()],
                    },
                )
        except Exception as exc:
            return ToolResult(tool=self.name, success=False, error=f"ELF parse failed: {exc}")


class StringsExtractTool(Tool):
    """Извлечение печатных строк (ASCII, min length 4)."""

    name = "strings_extract"

    async def run(self, request: ToolRequest) -> ToolResult:
        try:
            path = _validate_path(request.arguments.get("path", ""))
        except ValueError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        min_len = int(request.arguments.get("min_length", 4))
        max_results = int(request.arguments.get("max_results", 200))

        strings: list[str] = []
        current = bytearray()

        try:
            with open(path, "rb") as f:
                while chunk := f.read(65536):
                    for byte in chunk:
                        if 32 <= byte < 127:
                            current.append(byte)
                        else:
                            if len(current) >= min_len:
                                strings.append(current.decode("ascii"))
                                if len(strings) >= max_results:
                                    break
                            current.clear()
                    if len(strings) >= max_results:
                        break
        except OSError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        return ToolResult(
            tool=self.name,
            success=True,
            output={"count": len(strings), "strings": strings},
        )


class HashFileTool(Tool):
    """MD5, SHA1, SHA256 файла."""

    name = "hash_file"

    async def run(self, request: ToolRequest) -> ToolResult:
        try:
            path = _validate_path(request.arguments.get("path", ""))
        except ValueError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        md5 = hashlib.md5()
        sha1 = hashlib.sha1()
        sha256 = hashlib.sha256()

        try:
            with open(path, "rb") as f:
                while chunk := f.read(65536):
                    md5.update(chunk)
                    sha1.update(chunk)
                    sha256.update(chunk)
        except OSError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "path": str(path.name),
                "size_bytes": path.stat().st_size,
                "md5": md5.hexdigest(),
                "sha1": sha1.hexdigest(),
                "sha256": sha256.hexdigest(),
            },
        )


class DisassembleTool(Tool):
    """Дизассемблирование x86/x64 через capstone (первые N байт)."""

    name = "disassemble"

    async def run(self, request: ToolRequest) -> ToolResult:
        try:
            path = _validate_path(request.arguments.get("path", ""))
        except ValueError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        arch_name = request.arguments.get("arch", "x64")
        max_instructions = int(request.arguments.get("max", 50))

        try:
            from capstone import Cs, CS_ARCH_X86, CS_MODE_32, CS_MODE_64
        except ImportError:
            return ToolResult(tool=self.name, success=False, error="capstone not installed")

        arch = CS_ARCH_X86
        mode = CS_MODE_64 if arch_name == "x64" else CS_MODE_32
        md = Cs(arch, mode)

        try:
            data = path.read_bytes()[:4096]
        except OSError as exc:
            return ToolResult(tool=self.name, success=False, error=str(exc))

        instructions = []
        for i, insn in enumerate(md.disasm(data, 0x1000)):
            if i >= max_instructions:
                break
            instructions.append(f"0x{insn.address:x}: {insn.mnemonic} {insn.op_str}")

        return ToolResult(
            tool=self.name,
            success=True,
            output={"arch": arch_name, "count": len(instructions), "instructions": instructions},
        )