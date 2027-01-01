from development_manager.execution.sandbox_prepare import (
    SANDBOX_PREPARE_PROGRAM,
)


PYTEST_IMAGE = (
    "sha256:fe633f279a02f19e56153137cd786d849234f805bc04e003799bcc086ef61e12"
)


_MARKER = """        print(json.dumps({
            "status": "prepared",
            "files": len(seen),
            "syntax_errors": errors,
        }))"""


_TEST_BODY = r'''
        import os
        import stat
        import re
        import subprocess
        import xml.etree.ElementTree as ET

        if errors:
            print(json.dumps({
                "status": "tested",
                "exit_code": 2,
                "passed": 0,
                "failed": 0,
                "errors": len(errors),
                "skipped": 0,
            }))
            raise SystemExit(0)

        test_paths = payload["test_paths"]

        if (
            not isinstance(test_paths, list)
            or not test_paths
            or len(test_paths) > 400
            or any(
                not isinstance(path, str)
                or path.casefold() not in seen
                or not root.joinpath(path).is_file()
                for path in test_paths
            )
            or len(set(test_paths)) != len(test_paths)
        ):
            raise ValueError("Invalid test selection")

        report = root / ".jarvis-report.xml"
        config = root / ".jarvis-pytest.ini"

        config.write_text(
            "[pytest]\nasyncio_mode = auto\n",
            encoding="utf-8",
        )

        launcher = (
            "import pytest, sys; "
            "sys.path.insert(0, sys.argv[1]); "
            "raise SystemExit(pytest.main(sys.argv[2:]))"
        )

        result = subprocess.run(
            [
                sys.executable, "-I", "-B", "-c",
                launcher, str(root),
                "-q",
                "-c", str(config),
                "-p", "no:cacheprovider",
                "-p", "pytest_asyncio.plugin",
                "--junitxml", str(report),
                "--",
                *test_paths,
            ],
            cwd=root,
            env={
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "HOME": "/tmp",
                "TMPDIR": "/tmp",
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                "PYTEST_ADDOPTS": "",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        fd = os.open(
            report,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
        )

        with os.fdopen(fd, "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise ValueError("Invalid report file")

            report_data = file.read(1024 * 1024 + 1)

        if len(report_data) > 1024 * 1024:
            raise ValueError("Report too large")

        xml = ET.fromstring(report_data)
        suites = (
            [xml] if xml.tag == "testsuite"
            else xml.findall("testsuite")
        )

        if not suites:
            raise ValueError("Missing testsuite")

        counts = {
            key: sum(int(suite.attrib[key]) for suite in suites)
            for key in ("tests", "failures", "errors", "skipped")
        }

        passed = (
            counts["tests"]
            - counts["failures"]
            - counts["errors"]
            - counts["skipped"]
        )

        if passed < 0 or any(n < 0 for n in counts.values()):
            raise ValueError("Invalid test statistics")

        diagnostics = []

        for suite in suites:
            for case in suite.findall(".//testcase"):
                name = case.get("name", "").split("[", 1)[0]
                classname = case.get("classname", "")
                test_id = classname + "." + name

                if (
                    len(test_id) > 240
                    or not re.fullmatch(
                        r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*",
                        test_id,
                    )
                ):
                    test_id = None

                for kind in ("failure", "error"):
                    if case.find(kind) is None:
                        continue

                    item = {
                        "kind": kind,
                        "test_id": test_id,
                    }

                    if item not in diagnostics:
                        diagnostics.append(item)

                    if len(diagnostics) >= 32:
                        break

                if len(diagnostics) >= 32:
                    break

            if len(diagnostics) >= 32:
                break

        print(json.dumps({
            **({"diagnostics": diagnostics} if diagnostics else {}),
            "status": "tested",
            "exit_code": result.returncode,
            "passed": passed,
            "failed": counts["failures"],
            "errors": counts["errors"],
            "skipped": counts["skipped"],
        }))
'''


if SANDBOX_PREPARE_PROGRAM.count(_MARKER) != 1:
    raise RuntimeError("Sandbox prepare integration mismatch")

SANDBOX_PYTEST_PROGRAM = SANDBOX_PREPARE_PROGRAM.replace(
    _MARKER, _TEST_BODY
)

_BASELINE_OLD = """        launcher = (
            "import pytest, sys; "
            "sys.path.insert(0, sys.argv[1]); "
            "raise SystemExit(pytest.main(sys.argv[2:]))"
        )"""

_BASELINE_NEW = r"""        nodes = payload["node_ids"]

        if (
            len(test_paths) != 1
            or type(nodes) is not list
            or not nodes
            or len(nodes) > 20000
            or any(
                type(node) is not str
                or not node.startswith(test_paths[0] + "::")
                or len(node) > 4096
                for node in nodes
            )
            or len(set(nodes)) != len(nodes)
        ):
            raise ValueError("Invalid baseline selection")

        selection = root / ".jarvis-selection.json"
        selection.write_text(json.dumps(nodes), encoding="utf-8")

        launcher = (
            "import json, pytest, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "with open(sys.argv[2], encoding='utf-8') as file:\n"
            "    expected = sorted(json.load(file))\n"
            "class Guard:\n"
            "    def pytest_collection_finish(self, session):\n"
            "        actual = sorted(i.nodeid for i in session.items)\n"
            "        if actual != expected:\n"
            "            raise pytest.UsageError('Collection mismatch')\n"
            "raise SystemExit(pytest.main(sys.argv[3:], plugins=[Guard()]))"
        )"""

if SANDBOX_PYTEST_PROGRAM.count(_BASELINE_OLD) != 1:
    raise RuntimeError("Baseline launcher mismatch")

SANDBOX_BASELINE_PYTEST_PROGRAM = SANDBOX_PYTEST_PROGRAM.replace(
    _BASELINE_OLD, _BASELINE_NEW, 1
)

if SANDBOX_BASELINE_PYTEST_PROGRAM.count("launcher, str(root),") != 1:
    raise RuntimeError("Baseline argument mismatch")

SANDBOX_BASELINE_PYTEST_PROGRAM = (
    SANDBOX_BASELINE_PYTEST_PROGRAM.replace(
        "launcher, str(root),",
        "launcher, str(root), str(selection),",
        1,
    )
)
