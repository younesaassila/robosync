import filecmp
import os
import stat
import subprocess
import time
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Callable

from rich import print
from rich.console import Console
from rich.panel import Panel
from typer import BadParameter


class DirAccessMode(str, Enum):
    READ = "read"
    WRITE = "write"


class ExcludeJunctionPoints(str, Enum):
    NONE = "none"
    FILES = "files"
    DIRS = "dirs"
    ALL = "all"


@dataclass(eq=False, frozen=True)  # ID-based hashing for lru_cache
class RobocopyOptions:
    exclude_attributes: str
    exclude_files: list[str]
    exclude_dirs: list[str]
    exclude_junction_points: ExcludeJunctionPoints
    log_file: str
    verbose: bool
    dry_run: bool


_FILE_ATTRIBUTE_TABLE = (
    ("R", stat.FILE_ATTRIBUTE_READONLY),
    ("A", stat.FILE_ATTRIBUTE_ARCHIVE),
    ("S", stat.FILE_ATTRIBUTE_SYSTEM),
    ("H", stat.FILE_ATTRIBUTE_HIDDEN),
    ("C", stat.FILE_ATTRIBUTE_COMPRESSED),
    ("N", stat.FILE_ATTRIBUTE_NOT_CONTENT_INDEXED),
    ("E", stat.FILE_ATTRIBUTE_ENCRYPTED),
    ("T", stat.FILE_ATTRIBUTE_TEMPORARY),
    ("O", stat.FILE_ATTRIBUTE_OFFLINE),
)

_err_console = Console(stderr=True)


def print_error(message: str) -> None:
    """Print an error message to stderr."""
    _err_console.print(
        Panel(
            message,
            title="Error",
            title_align="left",
            border_style="red",
        )
    )


def print_warning(message: str) -> None:
    """Print a warning message to stderr."""
    _err_console.print(message, style="yellow")


def validate_attributes(attributes: str) -> str:
    """Validate the attributes string."""
    valid_attributes = {attr.upper() for attr, _ in _FILE_ATTRIBUTE_TABLE}
    if len(attributes) > len(valid_attributes):
        raise BadParameter(
            f"Too many attributes specified. Maximum allowed is {len(valid_attributes)}."
        )
    for attr in attributes:
        if attr.upper() not in valid_attributes:
            raise BadParameter(
                f"Invalid attribute '{attr}'. Valid attributes are: {', '.join(valid_attributes)}."
            )
    if len(attributes) != len(set(attributes)):
        raise BadParameter("Duplicate attributes are not allowed.")
    return attributes


def validate_directory(path: str, access: DirAccessMode, mkdir: bool) -> bool:
    """Validate a directory path for existence, type, and access permissions."""
    # Check if the path exists
    if not os.path.exists(path):
        if mkdir:
            try:
                # Create the directory in dry run mode too because Robocopy would fail if the directory does not exist
                os.makedirs(path)
                print(f"Created '{path}'.")
            except OSError as e:
                print_error(f"Failed to create '{path}': {e}")
                return False
        else:
            print_error(f"'{path}' does not exist.")
            return False
    # Check if the path is a directory
    if not os.path.isdir(path):
        print_error(f"'{path}' is not a directory.")
        return False
    # Check access permissions
    if access == DirAccessMode.READ and not os.access(path, os.R_OK):
        print_error(f"'{path}' is not readable.")
        return False
    elif access == DirAccessMode.WRITE and not os.access(path, os.W_OK):
        print_error(f"'{path}' is not writable.")
        return False

    return True


def get_source_basename(source: Path, sources: list[Path]) -> str:
    """Get a safe basename for the source directory, ensuring no conflicts with other sources."""
    source_basename = os.path.basename(source)
    conflicting_sources = [
        s for s in sources if os.path.basename(s) == source_basename and s != source
    ]
    if not conflicting_sources:
        return source_basename

    # Replace the drive letter with a root subdirectory for Windows paths
    # to avoid returning a name with invalid character ":"
    safe_drive: Callable[[Path], Path] = lambda s: Path(
        f"/{''.join(x for x in s.drive if x.isalnum())}", *s.parts[1:]
    )
    source = safe_drive(source)
    conflicting_sources = [safe_drive(s) for s in conflicting_sources]
    if source.parent == Path(source.anchor):  # Check if parent is the root
        return source_basename  # Any remaining conflict's path is necessarily longer than the current source path

    merge_parent: Callable[[Path], Path] = lambda s: Path(
        *s.parts[:-2] + (f"{s.parent.name}_{os.path.basename(s)}",)
    )
    return get_source_basename(
        merge_parent(source),
        [merge_parent(s) for s in conflicting_sources],
    )


def _get_robocopy_returncode_message(robocopy_returncode: int) -> str:
    """Get a message based on the Robocopy return code."""
    # Reference: https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/robocopy#exit-return-codes
    messages = {
        0: "No files were copied. No failure was encountered. No files were mismatched. The files already exist in the destination directory; therefore, the copy operation was skipped.",
        1: "All files were copied successfully.",
        2: "There are some additional files in the destination directory that aren't present in the source directory. No files were copied.",
        3: "Some files were copied. Additional files were present. No failure was encountered.",
        5: "Some files were copied. Some files were mismatched. No failure was encountered.",
        6: "Additional files and mismatched files exist. No files were copied and no failures were encountered meaning that the files already exist in the destination directory.",
        7: "Files were copied, a file mismatch was present, and additional files were present.",
        8: "Several files didn't copy.",
    }
    return messages.get(
        robocopy_returncode, f"Robocopy failed with error code {robocopy_returncode}."
    )


def robocopy_mirror_directory(
    source: str, destination: str, options: RobocopyOptions
) -> bool:
    """Mirror a directory using Robocopy."""
    command = [
        "Robocopy.exe",
        source,
        destination,
        "/copyall",
        "/dcopy:T",
        "/mir",
        "/mt",
        "/secfix",
        "/timfix",
        "/zb",
        "/compress",
        "/fft",
        "/dst",
        "/r:3",
        "/w:1",
    ]
    if options.exclude_attributes:
        command.append(f"/xa:{options.exclude_attributes}")
    if options.exclude_files:
        command.extend(["/xf", *options.exclude_files])
    if options.exclude_dirs:
        command.extend(["/xd", *options.exclude_dirs])
    match options.exclude_junction_points:
        case ExcludeJunctionPoints.ALL:
            command.append("/xj")
        case ExcludeJunctionPoints.DIRS:
            command.append("/xjd")
        case ExcludeJunctionPoints.FILES:
            command.append("/xjf")
    if options.log_file:
        command.append(f"/unilog+:{options.log_file}")
    if options.verbose:
        command.append("/v")
    if options.dry_run:
        command.append("/l")

    print(f"Copying '{source}' to '{destination}'...")
    start_time = time.perf_counter()
    process = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    elapsed_time = time.perf_counter() - start_time
    elapsed_time_str = (
        f"[not bold bright_black]({elapsed_time:.2f}s)[/not bold bright_black]"
    )
    if process.returncode >= 8:
        print_error(
            f"Robocopy failed with error code {process.returncode}. {elapsed_time_str}"
        )
        return False
    returncode_message = _get_robocopy_returncode_message(process.returncode)
    print(f"Copied '{source}': {returncode_message} {elapsed_time_str}")

    return True


@lru_cache(maxsize=None)
def _is_ignored_file_or_subdir(path: str, options: RobocopyOptions) -> bool:
    """Check if a file or directory should be ignored based on the options."""
    basename = os.path.basename(path).lower()

    if os.path.isfile(path):
        # Check if the file is in the exclude list
        if any(basename == exclude.lower() for exclude in options.exclude_files):
            return True
        # Check if the file has any excluded attributes
        file_attributes = os.stat(path).st_file_attributes
        for attr, value in _FILE_ATTRIBUTE_TABLE:
            if attr in options.exclude_attributes.upper() and (file_attributes & value):
                return True
        # Check if the file is an excluded junction point
        if options.exclude_junction_points in [
            ExcludeJunctionPoints.FILES,
            ExcludeJunctionPoints.ALL,
        ] and os.path.isjunction(path):
            return True

    if os.path.isdir(path):
        # Check if the directory is in the exclude list
        if any(basename == exclude.lower() for exclude in options.exclude_dirs):
            return True
        # Check if the directory is an excluded junction point
        if options.exclude_junction_points in [
            ExcludeJunctionPoints.DIRS,
            ExcludeJunctionPoints.ALL,
        ] and os.path.isjunction(path):
            return True

    return False


def validate_robocopy_mirror(
    source: str, destination: str, options: RobocopyOptions
) -> bool:
    """Validate that the source and destination directories are the same after mirroring."""

    def compare_directories(comparison: filecmp.dircmp[str]) -> bool:
        result = True

        if not options.dry_run:
            # Remove ignored files and directories from the source list
            left_only = [
                f
                for f in comparison.left_only
                if not _is_ignored_file_or_subdir(
                    os.path.join(comparison.left, f), options
                )
            ]
            if comparison.diff_files or left_only or comparison.right_only:
                print_warning(
                    f"Directories '{comparison.left}' and '{comparison.right}' are not the same. Differences found:\n"
                    f"- Different files: {', '.join(comparison.diff_files) if comparison.diff_files else 'None'}\n"
                    f"- Left only: {', '.join(left_only) if left_only else 'None'}\n"
                    f"- Right only: {', '.join(comparison.right_only) if comparison.right_only else 'None'}"
                )
                result = False

        # Check for ignored files and directories in the destination
        ignored_files_and_dirs = [
            f
            for f in comparison.right_list
            if _is_ignored_file_or_subdir(os.path.join(comparison.right, f), options)
            and f not in ["desktop.ini", "Thumbs.db"]
        ]
        if ignored_files_and_dirs:
            print_warning(
                f"Found ignored files/directories in '{comparison.right}': {', '.join(ignored_files_and_dirs)}"
            )
            result = False

        # Recursively compare subdirectories
        subdirs_comparison = [
            subdir
            for subdir in comparison.subdirs.values()
            if not _is_ignored_file_or_subdir(
                os.path.join(comparison.left, subdir.left), options
            )
        ]
        for subdir_comparison in subdirs_comparison:
            if not compare_directories(subdir_comparison):
                result = False

        return result

    return compare_directories(filecmp.dircmp(source, destination))
