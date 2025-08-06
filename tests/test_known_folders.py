import os
import pytest
from uuid import UUID
from robosync.known_folders import get_known_folder_path, FOLDERID


@pytest.mark.parametrize(
    "folder_id",
    [
        FOLDERID.Desktop,
        FOLDERID.Documents,
        FOLDERID.Downloads,
        FOLDERID.Music,
        FOLDERID.Pictures,
        FOLDERID.Videos,
    ],
)
def test_get_known_folder_path_valid(folder_id: UUID):
    path = get_known_folder_path(folder_id)
    assert isinstance(path, str), f"Path for {folder_id} is not a string: {path}"
    assert os.path.exists(path), f"Path for {folder_id} does not exist: {path}"
    assert os.path.isabs(path), f"Path for {folder_id} is not absolute: {path}"
    assert os.path.isdir(path), f"Path for {folder_id} is not a directory: {path}"


def test_get_known_folder_path_invalid():
    folder_id = UUID("{00000000-0000-0000-0000-000000000000}")  # Invalid UUID
    with pytest.raises(OSError):  # ctypes.WinError raises OSError
        get_known_folder_path(folder_id)
