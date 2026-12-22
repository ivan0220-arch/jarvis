import pytest


def make_policy(root):
    from development_manager.security.path_policy import FileAccessPolicy

    return FileAccessPolicy(root)


def test_policy_allows_workspace_file(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    file = root / "example.py"
    file.write_text("pass", encoding="utf-8")

    policy = make_policy(root)

    assert policy.resolve_read_path("example.py") == file.resolve()
    assert policy.resolve_read_path(file) == file.resolve()


@pytest.mark.parametrize("absolute", [True, False])
def test_policy_rejects_outside_workspace(tmp_path, absolute):
    root = tmp_path / "workspace"
    root.mkdir()

    outside = tmp_path / "outside.py"
    outside.write_text("pass", encoding="utf-8")

    policy = make_policy(root)

    path = outside if absolute else "../outside.py"

    with pytest.raises(PermissionError):
        policy.resolve_read_path(path)


@pytest.mark.parametrize(
    "relative",
    [
        ".env",
        ".env.production",
        "storage/api_keys.sqlite3",
        ".git/config",
        "private.key",
    ],
)
def test_policy_rejects_sensitive_files(tmp_path, relative):
    file = tmp_path / relative
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("synthetic-secret", encoding="utf-8")

    policy = make_policy(tmp_path)

    with pytest.raises(PermissionError):
        policy.resolve_read_path(relative)


@pytest.mark.parametrize("path", ["", None])
def test_policy_rejects_invalid_paths(tmp_path, path):
    policy = make_policy(tmp_path)

    with pytest.raises(ValueError):
        policy.resolve_read_path(path)


def test_policy_rejects_external_symlink(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    outside = tmp_path / "outside.py"
    outside.write_text("pass", encoding="utf-8")

    link = root / "linked.py"

    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Symlink creation unavailable")

    policy = make_policy(root)

    with pytest.raises(PermissionError):
        policy.resolve_read_path("linked.py")
