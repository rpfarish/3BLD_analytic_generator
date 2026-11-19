"""Main function entry point starts and ends here."""

import functools
import json
import logging
import sys
import time
from contextlib import suppress
from pathlib import Path

from Commands import Commands
from comms.comms import COMMS
from Commutator.convert_list_to_comms import update_comm_list
from Commutator.validate_comms import validate_comms
from interface import CLIInterface, OutputMode
from Letterscheme.letterscheme import LetterScheme
from Settings.settings import Settings
from Spreadsheets import ingest_spreadsheet

readline = None


with suppress(ImportError):
    import readline

if readline is not None:
    # Put history file next to main.py
    project_root = Path(__file__).resolve().parent
    hist_file = project_root / ".cache" / "bld_generator_history"
    # Ensure cache directory exists
    hist_file.parent.mkdir(parents=True, exist_ok=True)

    with suppress(FileNotFoundError):
        readline.read_history_file(hist_file)
        readline.set_history_length(1000)

    import atexit

    atexit.register(functools.partial(readline.write_history_file, hist_file))

# TODO: reevaluate needing valid buffers or expand to include FU and stuff

# TODO: what is the difference between user folder and module/program source folder

# TODO: what are the files and folders that the user should be able to add and
# remove files from:

# TODO: input : Spreadsheets, drill_lists
# TODO: output: scrams
# TODO: what about settings? should it be editable from the terminal?


# TODO: should commands be a class? I feel like that might improve things as right now it feels quite functional


type Comms = dict[str, dict[str, dict[str, str]]]


def get_query() -> tuple[str, list[str]]:
    response = ""
    while not response:
        try:
            response = input("(3bld) ").split()
        except KeyboardInterrupt:
            sys.exit()

    mode, *args = response
    return mode, args


def format_duration(seconds: float) -> str:
    """Format duration in seconds to a readable string.

    Displays only non-zero time units.
    """
    seconds = round(seconds, 2)

    SECONDS_IN_MINUTE = 60
    if seconds < SECONDS_IN_MINUTE:
        return f"{seconds}s"

    days = int(seconds // 86400)
    hours = int((seconds % 86400) // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = round(seconds % 60, 2)

    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs:
        parts.append(f"{secs}s")

    return " ".join(parts)


from collections.abc import Mapping

type ReadOnlyComms = Mapping[str, str | ReadOnlyComms]


def count_non_empty_leaves(d: ReadOnlyComms | str) -> int:
    """Recursively count the non-empty string leaves in a nested dict."""
    if isinstance(d, str):
        return int(d != "")
    return sum(count_non_empty_leaves(v) for v in d.values())


def load_settings(ui: CLIInterface) -> Settings:
    """Load and validate settings with proper error handling."""
    try:
        settings = Settings(ui)
        _ = settings.letter_scheme  # Validate settings are accessible
        ui.debug("Settings loaded successfully")
    except json.decoder.JSONDecodeError as e:
        ui.error("Could not decode settings.json", e)
        ui.info(
            "Please ensure settings.json has commas"
            " at the end of lines where appropriate"
        )
        ui.blank_line()
        sys.exit(1)
    else:
        return settings


#
def import_spreadsheets(ui: CLIInterface, settings: Settings) -> None:
    """Convert and import spreadsheets to JSON format."""
    ui.debug("Starting spreadsheet import process")

    for i, (name, data) in enumerate(settings.comm_files.items(), 1):
        if not data["enabled"]:
            ui.debug(f"Skipping disabled comm file: {name}")
            continue

        comm_file_name = data["spreadsheet"]
        check_path = Path("comms") / comm_file_name / f"{comm_file_name}.json"

        if check_path.exists():
            ui.debug(f"Using existing comm file: {check_path}")
            continue

        ui.blank_line()
        ui.info(f"Found new spreadsheet: {comm_file_name}")

        if ui.confirm(f"Do you want to import {comm_file_name}?"):
            ui.info(f"Importing {comm_file_name}...")

            ingest_spreadsheet(comm_file_name, data["cols_first"])
            ui.success(f"Successfully imported {comm_file_name}")

            # Validate the imported comms
            comm_file = data["spreadsheet"]
            cur_comms: Comms = load_comms(file_name=comm_file)

            # Get and sort buffer order
            edge_buffer_counts = {}
            corner_buffer_counts = {}
            for buffer, comm in cur_comms.items():
                count = count_non_empty_leaves(comm)
                EDGE_BUFFER_SIZE = 2
                if len(buffer) == EDGE_BUFFER_SIZE:
                    edge_buffer_counts[buffer] = count
                else:
                    corner_buffer_counts[buffer] = count

            corner_buffers = sorted(
                corner_buffer_counts.keys(),
                key=lambda x: corner_buffer_counts[x],
                reverse=True,
            )
            edge_buffers = sorted(
                edge_buffer_counts.keys(),
                key=lambda x: edge_buffer_counts[x],
                reverse=True,
            )

            ui.info("Validating commutators...")
            for buffer in cur_comms:
                validate_comms(cur_comms, buffer, i, name, corner_buffers, edge_buffers)

            ui.success("Validation complete")

        else:
            ui.warning(f"Skipped import of {comm_file_name}")


def load_comms(file_name: Path) -> Comms:
    """Load comms from json file or csv on error."""
    json_path = Path(f"comms/{file_name}/{file_name}.json")
    try:
        with json_path.open() as f:
            file_comms = json.load(f)
    except FileNotFoundError:
        # Get all buffers from CSV files in the directory
        directory = Path(f"comms/{file_name}")
        buffers = [csv_file.stem for csv_file in directory.glob("*.csv")]
        print(f"Found {len(buffers)} buffers: {buffers}")

        update_comm_list(buffers=buffers, file=file_name)
        return load_comms(file_name)
    return file_comms


def load_comm_files(
    ui: CLIInterface, settings: Settings
) -> tuple[Comms, list[tuple[str, Comms]]]:
    """Load all enabled comm files."""
    ui.debug("Loading comm files")

    file_comms = {}
    file_comms_list = []

    for i, (name, data) in enumerate(settings.comm_files.items(), 1):
        if not data["enabled"]:
            ui.debug(f"Skipping disabled comm file: {name}")
            continue

        comm_file = data["spreadsheet"]

        cur_comms = load_comms(file_name=comm_file)
        file_comms_list.append((name, cur_comms))

        if (
            name == settings.floating_comms_sheet_name
            or data["name"] == settings.floating_comms_sheet_name
        ):
            file_comms = cur_comms

        ui.debug(f"Loaded comm file {i}: {name} ({len(cur_comms)} buffers)")

    if not file_comms_list:
        ui.warning("No comm files loaded, using default comms")
        file_comms = COMMS
        file_comms_list.append(("Comm", file_comms))
    else:
        ui.success(f"Loaded {len(file_comms_list)} comm file(s)")

    return file_comms, file_comms_list


def display_letter_scheme(letter_scheme: LetterScheme):
    cur_ls = letter_scheme.get_all_dict()
    t = tuple(cur_ls.items())
    print("Edges:\tCorners:")
    for i in range(24):
        a, b = t[i]
        c, d = t[i + 24]
        print(f"{a}: {b}\t{c}: {d}")

    print()


def main():
    ui = CLIInterface(
        output_mode=OutputMode.COLORED, log_to_file=True, log_level=logging.DEBUG
    )

    # Load settings
    settings = load_settings(ui)

    # TODO: Make sure settings is easily globally accessible

    # Import and load spreadsheets
    import_spreadsheets(ui, settings)
    file_comms, file_comms_list = load_comm_files(ui, settings)

    # Track session state
    last_args = ""
    last_mode = ""
    start_time = time.time()

    ui.header("3BLD Analytic Generator")
    ui.info("Welcome! Type 'help' or '?' to list available commands.")
    ui.separator()
    ui.blank_line()

    commands = Commands(ui, settings)

    while True:
        try:
            mode, args = get_query()

            # Handle repeat command
            if mode in ("!r", "!"):
                if not last_mode:
                    ui.warning("No previous command to repeat")
                    continue
                mode = last_mode
                args = last_args
                ui.info(f"Repeating: {mode} {' '.join(args)}")

            ui.debug(f"Running command: {mode}, with args {args}")

            match mode:
                case "m" | "memo":
                    commands.memo(args)

                case "d" | "drill":
                    commands.drill(args)

                case "cb" | "cbuff":
                    commands.drill_cycle_breaks(args)

                case "h" | "help" | "?":
                    commands.display_help()

                case "reload":
                    ui.info("reloading settings...")
                    settings.reload()
                    ui.success("settings reloaded successfully")

                case "b" | "buff" | "buffer":
                    commands.drill_buffer(args, file_comms)
                    last_mode = mode
                    last_args = args

                case "c" | "comm":
                    commands.comm(args, file_comms_list)
                    last_mode = mode
                    last_args = args

                case "ls" | "letterscheme":
                    display_letter_scheme(settings.letter_scheme)

                case "timeup" | "time":
                    secs = time.time() - start_time
                    ui.result("session duration", format_duration(secs))

                case "clear":
                    ui.clear_screen()

                case "q" | "quit" | "exit":
                    ui.blank_line()
                    ui.info("thanks for using 3bld analytic generator!")
                    ui.result(
                        "total session time", format_duration(time.time() - start_time)
                    )
                    ui.blank_line()
                    sys.exit(0)

                case _:
                    ui.error(f"unrecognized command: '{mode}'")
                    ui.info("type 'help' for a list of available commands")
                    continue

        except KeyboardInterrupt:
            ui.blank_line()
            sys.exit(0)


if __name__ == "__main__":
    main()
    # todo: enable memo
    # todo: enable drill
    # todo: enable settings
    # todo: getting comms from a sheet
