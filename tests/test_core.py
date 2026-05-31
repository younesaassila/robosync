import os
from pathlib import Path

import pytest
from typer import BadParameter

from robosync.core import (
    DirAccessMode,
    get_source_basename,
    print_error,
    print_warning,
    validate_attributes,
    validate_directory,
)


def test_print_error(capsys: pytest.CaptureFixture[str]):
    message = "This is an error message"
    print_error(message)
    captured = capsys.readouterr()
    assert (
        message in captured.err
    ), f"Expected error message '{message}' not found in stderr"


def test_print_warning(capsys: pytest.CaptureFixture[str]):
    message = "This is a warning message"
    print_warning(message)
    captured = capsys.readouterr()
    assert (
        message in captured.err
    ), f"Expected warning message '{message}' not found in stderr"


@pytest.mark.parametrize(
    "attributes",
    [
        "R",  # Readonly
        "A",  # Archive
        "S",  # System
        "H",  # Hidden
        "C",  # Compressed
        "N",  # Not Content Indexed
        "E",  # Encrypted
        "T",  # Temporary
        "O",  # Offline
        "rA",
        "sHc",
        "NeTo",
        "raCHt",
        "SnE",
        "OcA",
        "RaShCNeTo",
        "aT",
        "reToa",
        "sH",
        "",  # Empty string (valid, no attributes)
    ],
)
def test_validate_attributes_valid(attributes: str):
    assert (
        validate_attributes(attributes) == attributes
    ), f"Attributes '{attributes}' should be valid"


@pytest.mark.parametrize(
    "attributes",
    [
        "X",  # Single invalid attribute
        "RAZ",  # Contains one invalid attribute among valid ones
        "BXM",  # Multiple invalid attributes
        "RASHCNETOX",  # Valid string + one extra invalid character
        "RRA",  # Duplicate valid attribute
        "RASHCNETOA",  # All valid but too long (10 chars, limit is 9)
        "ra sh",  # Contains space (invalid character)
    ],
)
def test_validate_attributes_invalid(attributes: str):
    with pytest.raises(BadParameter):
        validate_attributes(attributes)


@pytest.mark.parametrize(
    "subdir, mode, mkdir, make_dir, mock_access_return, expected_result, should_exist",
    [
        ("test_dir", DirAccessMode.WRITE, False, True, None, True, False),
        ("new_dir", DirAccessMode.WRITE, True, False, None, True, True),
        ("readable_dir", DirAccessMode.READ, False, True, None, True, False),
        ("writable_dir", DirAccessMode.WRITE, False, True, None, True, False),
        ("non_existent_dir", DirAccessMode.WRITE, False, False, None, False, False),
        ("no_read_access", DirAccessMode.READ, False, True, False, False, False),
        ("no_write_access", DirAccessMode.WRITE, False, True, False, False, False),
    ],
)
def test_validate_directory_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    subdir: str,
    mode: DirAccessMode,
    mkdir: bool,
    make_dir: bool,
    mock_access_return: bool | None,
    expected_result: bool,
    should_exist: bool,
):
    dir_path = tmp_path / subdir
    if make_dir:
        dir_path.mkdir()
    if mock_access_return is not None:
        monkeypatch.setattr(os, "access", lambda *a, **kw: mock_access_return)

    result = validate_directory(str(dir_path), mode, mkdir=mkdir)
    assert result == expected_result, f"Expected {expected_result} for path {dir_path}"
    if should_exist:
        assert dir_path.exists(), f"Expected {dir_path} to exist"


@pytest.mark.parametrize(
    "source,sources,expected",
    [
        # No conflict (same source)
        (Path("C:\\projects\\app"), [Path("C:\\projects\\app")], "app"),
        # Conflict with minimal disambiguation
        (Path("C:\\a\\b\\app"), [Path("C:\\x\\y\\app")], "b_app"),
        (Path("C:\\x\\y\\app"), [Path("C:\\a\\b\\app")], "y_app"),
        # Conflict with deeper common structure
        (Path("C:\\a\\b\\c\\d"), [Path("C:\\x\\b\\c\\d")], "a_b_c_d"),
        (Path("C:\\x\\b\\c\\d"), [Path("C:\\a\\b\\c\\d")], "x_b_c_d"),
        # Conflict with drive letters
        (Path("C:\\C\\app"), [Path("C:\\app")], "C_C_app"),
        (Path("C:\\app"), [Path("C:\\C\\app")], "C_app"),
        (Path("C:\\code\\project"), [Path("D:\\code\\project")], "C_code_project"),
        (Path("D:\\code\\project"), [Path("C:\\code\\project")], "D_code_project"),
        # Conflict with common subpath
        (
            Path("C:\\users\\alice\\code\\app"),
            [Path("C:\\users\\bob\\code\\app")],
            "alice_code_app",
        ),
        (
            Path("C:\\users\\bob\\code\\app"),
            [Path("C:\\users\\alice\\code\\app")],
            "bob_code_app",
        ),
        # Multiple conflicts with common subpath
        (
            Path("C:\\x\\y\\a\\b\\app"),
            [Path("C:\\z\\y\\a\\b\\app"), Path("C:\\m\\n\\a\\b\\app")],
            "x_y_a_b_app",
        ),
        (
            Path("C:\\z\\y\\a\\b\\app"),
            [Path("C:\\x\\y\\a\\b\\app"), Path("C:\\m\\n\\a\\b\\app")],
            "z_y_a_b_app",
        ),
        (
            Path("C:\\m\\n\\a\\b\\app"),
            [Path("C:\\x\\y\\a\\b\\app"), Path("C:\\z\\y\\a\\b\\app")],
            "n_a_b_app",
        ),
    ],
)
def test_get_source_basename(source: Path, sources: list[Path], expected: str):
    actual = get_source_basename(source, sources)
    assert (
        actual == expected
    ), f"Expected '{expected}' but got '{actual}' for source '{source}' with sources {sources}"
