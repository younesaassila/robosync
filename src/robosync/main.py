import ctypes
import os
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer
from rich import print
from wakepy import keep

from robosync.core import (
    DirAccessMode,
    ExcludeJunctionPoints,
    RobocopyOptions,
    get_source_basename,
    print_error,
    print_warning,
    robocopy_mirror_directory,
    validate_attributes,
    validate_directory,
    validate_robocopy_mirror,
)

app = typer.Typer()


def get_default_sources() -> list[Path]:
    from robosync.known_folders import FOLDERID, get_known_folder_path

    folder_ids = [
        FOLDERID.Desktop,
        FOLDERID.Documents,
        FOLDERID.Downloads,
        FOLDERID.Music,
        FOLDERID.Pictures,
        FOLDERID.Videos,
    ]
    return [Path(get_known_folder_path(folder_id)) for folder_id in folder_ids]


def get_default_namespace() -> str:
    import socket

    return socket.gethostname()  # Computer name


@app.command()
def main(
    destination: Annotated[
        Path,
        typer.Argument(
            help="Destination directory path",
            exists=True,
            file_okay=False,
            dir_okay=True,
            writable=True,
            resolve_path=True,
        ),
    ],
    sources: Annotated[
        list[Path],
        typer.Option(
            "--source",
            "-s",
            help="Source directory paths (can be specified multiple times) [default: Desktop, Documents, Downloads, Music, Pictures, Videos]",
            default_factory=get_default_sources,
            exists=True,
            file_okay=False,
            dir_okay=True,
            readable=True,
            resolve_path=True,
        ),
    ],
    namespace: Annotated[
        str,
        typer.Option(
            "--namespace",
            "-n",
            help="Namespace for the copied directories (empty string for no namespace) [default: computer name]",
            default_factory=get_default_namespace,
        ),
    ],
    exclude_attributes: Annotated[
        str,
        typer.Option(
            "--exclude-attributes",
            "-xa",
            help="File attributes to exclude from copying",
            callback=validate_attributes,
        ),
    ] = "S",
    exclude_files: Annotated[
        list[str],
        typer.Option(
            "--exclude-file",
            "-xf",
            help="File patterns to exclude from copying (can be specified multiple times)",
        ),
    ] = ["desktop.ini", "Thumbs.db"],
    exclude_dirs: Annotated[
        list[str],
        typer.Option(
            "--exclude-dir",
            "-xd",
            help="Directory patterns to exclude from copying (can be specified multiple times)",
        ),
    ] = [],
    exclude_junction_points: Annotated[
        ExcludeJunctionPoints,
        typer.Option(
            "--exclude-junction-points",
            "-xj",
            help="Exclude junction points from copying",
            case_sensitive=False,
        ),
    ] = ExcludeJunctionPoints.DIRS,
    log_file: Annotated[
        str,
        typer.Option(
            "--log-file",
            "-l",
            help="Robocopy log file path (empty string for no log file)",
        ),
    ] = "Robocopy.log",
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Enable Robocopy verbose output")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", "-d", help="Perform a dry run without copying files"),
    ] = False,
) -> None:
    print(f"[bold default]Robosync v{version('robosync')}[/bold default]")

    # Validate the environment
    if os.name != "nt":
        print_error("Robosync is only supported on Windows.")
        raise typer.Exit(code=1)
    if not ctypes.windll.shell32.IsUserAnAdmin():
        print_warning(
            "You are not running this program as an administrator. "
            "Robocopy may not work correctly without admin privileges."
        )

    # Check for duplicate source directories
    if len(sources) != len(set(sources)):
        print("[cyan]Skipping duplicate source directories.[/cyan]")
        sources = list(dict.fromkeys(sources))
    # Validate the namespace
    namespaced_destination = os.path.realpath(os.path.join(destination, namespace))
    if not validate_directory(namespaced_destination, DirAccessMode.WRITE, mkdir=True):
        raise typer.Exit(code=1)
    # Prevent directory traversal attacks (e.g. ".." in namespace)
    if not Path(namespaced_destination).is_relative_to(destination):
        print_error(
            f"Namespace '{namespace}' leads to a path outside the destination directory '{destination}'."
        )
        raise typer.Exit(code=1)

    # Delete existing log file if it exists
    if log_file and os.path.exists(log_file):
        try:
            # Delete the log file in dry run mode too because Robocopy will append to it regardless
            os.remove(log_file)
            print(f"[cyan]Deleted existing log file '{log_file}'.[/cyan]")
        except OSError as e:
            print_warning(f"Failed to delete existing log file '{log_file}': {e}")

    # Keep track of copied directories to check for additional ones in the destination
    copied_dirs: list[str] = []
    # Start the copying process
    options = RobocopyOptions(
        exclude_attributes=exclude_attributes,
        exclude_files=exclude_files,
        exclude_dirs=exclude_dirs,
        exclude_junction_points=exclude_junction_points,
        log_file=log_file,
        verbose=verbose,
        dry_run=dry_run,
    )
    with keep.running():
        for source in sources:
            source_basename = get_source_basename(source, sources)
            copied_dirs.append(source_basename)
            destination_path = os.path.join(namespaced_destination, source_basename)
            if not validate_directory(
                destination_path, DirAccessMode.WRITE, mkdir=True
            ):
                raise typer.Exit(code=1)
            if not robocopy_mirror_directory(str(source), destination_path, options):
                raise typer.Exit(code=1)
            if validate_robocopy_mirror(str(source), destination_path, options):
                print(f"Validation successful for '{destination_path}'.")

    # Check for additional directories in the destination
    additional_dirs = [
        dir
        for dir in os.listdir(namespaced_destination)
        if os.path.isdir(os.path.join(namespaced_destination, dir))
        and dir not in copied_dirs
    ]
    if additional_dirs:
        print(
            f"[cyan]Additional directories found in '{namespaced_destination}': {', '.join(additional_dirs)}[/cyan]"
        )

    print("[green]All directories were copied successfully![/green]")


if __name__ == "__main__":
    app()
