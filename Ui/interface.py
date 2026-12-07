"""CLI Interface System - Clean abstraction for user-facing messages."""

import logging
import os
import shutil
import subprocess
import sys
import textwrap
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import ClassVar


class MessageType(Enum):
    """Types of user-facing messages."""

    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"
    PROMPT = "prompt"
    RESULT = "result"
    HEADER = "header"
    SEPARATOR = "separator"


class OutputMode(Enum):
    """Output rendering modes."""

    PLAIN = "plain"
    COLORED = "colored"
    MINIMAL = "minimal"


class CLIInterface:
    CUBE_BG: ClassVar = {
        "U": "\033[30;48;5;231m",
        "R": "\033[97;48;5;196m",
        "F": "\033[30;48;5;40m",
        "D": "\033[30;48;5;226m",
        "L": "\033[30;48;5;214m",
        "B": "\033[97;48;5;21m",
    }
    CUBE_BLACK: ClassVar = "\033[48;5;16m"
    CUBE_W: ClassVar = 2
    CUBE_H: ClassVar = 1
    CUBE_GAP_X: ClassVar = 0
    CUBE_GAP_Y: ClassVar = 0
    CUBE_SEP: ClassVar = 1

    CUBE_EDGE_COLORS: ClassVar = {
        0: ("U", "F"),
        1: ("U", "B"),
        2: ("U", "R"),
        3: ("U", "L"),
        4: ("D", "F"),
        5: ("D", "R"),
        6: ("D", "B"),
        7: ("D", "L"),
        8: ("F", "R"),
        9: ("F", "L"),
        10: ("B", "L"),
        11: ("B", "R"),
    }

    CUBE_EDGE_FACELETS: ClassVar = {
        0: ("U8", "F2"),
        1: ("U2", "B2"),
        2: ("U6", "R2"),
        3: ("U4", "L2"),
        4: ("D2", "F8"),
        5: ("D6", "R8"),
        6: ("D8", "B8"),
        7: ("D4", "L8"),
        8: ("F6", "R4"),
        9: ("F4", "L6"),
        10: ("B6", "L4"),
        11: ("B4", "R6"),
    }
    """Centralized interface for all CLI user interactions.

    Handles formatting, logging, and output consistently.
    """

    # ANSI color codes
    COLORS: ClassVar = {
        MessageType.INFO: "\033[94m",  # Blue
        MessageType.SUCCESS: "\033[92m",  # Green
        MessageType.WARNING: "\033[93m",  # Yellow
        MessageType.ERROR: "\033[91m",  # Red
        MessageType.PROMPT: "\033[96m",  # Cyan
        MessageType.RESULT: "\033[95m",  # Magenta
        MessageType.HEADER: "\033[1m",  # Bold
    }
    RESET: ClassVar = "\033[0m"

    def __init__(
        self,
        output_mode: OutputMode = OutputMode.COLORED,
        log_to_file: bool = True,
        log_level: int = logging.INFO,
    ) -> None:
        """Initialize the CLI interface.

        Args:
            output_mode: How to render output (colored, plain, minimal)
            log_to_file: Whether to log messages to file
            log_level: Logging level for file logs
        """
        self.output_mode = output_mode
        self.logger = self._setup_logging(log_to_file, log_level)

    def _setup_logging(self, log_to_file: bool, log_level: int) -> logging.Logger:
        """Set up logging configuration."""
        logger = logging.getLogger("bld_generator")
        logger.setLevel(logging.DEBUG)

        if log_to_file:
            log_dir = Path(".logs")
            log_dir.mkdir(exist_ok=True)

            file_handler = logging.FileHandler(
                log_dir / f"bld_{datetime.now(tz=timezone.utc):%Y%m%d}.log",
            )
            file_handler.setLevel(log_level)
            file_formatter = logging.Formatter(
                "%(asctime)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s",
            )
            file_handler.setFormatter(file_formatter)
            logger.addHandler(file_handler)

        return logger

    def _format_message(self, msg: str, msg_type: MessageType) -> str:
        """Format a message based on output mode."""
        if self.output_mode == OutputMode.MINIMAL:
            return msg

        if self.output_mode == OutputMode.COLORED and sys.stdout.isatty():
            color = self.COLORS.get(msg_type, "")
            return f"{color}{msg}{self.RESET}"

        # Plain mode - add prefixes
        prefixes = {
            MessageType.SUCCESS: "[✓] ",
            MessageType.ERROR: "[✗] ",
            MessageType.WARNING: "[!] ",
            MessageType.INFO: "[i] ",
        }
        prefix = prefixes.get(msg_type, "")
        return f"{prefix}{msg}"

    def message(self, msg: str, msg_type: MessageType = MessageType.INFO) -> None:
        """Display a general message to the user."""
        formatted = self._format_message(msg, msg_type)
        print(formatted)  # noqa: T201

        log_methods = {
            MessageType.ERROR: self.logger.error,
            MessageType.WARNING: self.logger.warning,
            MessageType.SUCCESS: self.logger.info,
            MessageType.INFO: self.logger.info,
        }
        log_method = log_methods.get(msg_type, self.logger.debug)
        log_method(msg)

    def success(self, msg: str) -> None:
        """Display a success message."""
        self.message(msg, MessageType.SUCCESS)

    def error(self, msg: str, exception: Exception | None = None) -> None:
        """Display an error message."""
        self.message(msg, MessageType.ERROR)
        if exception:
            self.logger.exception("Exception details:", exc_info=exception)

    def warning(self, msg: str) -> None:
        """Display a warning message."""
        self.message(msg, MessageType.WARNING)

    def info(self, msg: str | None) -> None:
        """Display an info message."""
        if msg is None:
            return
        self.message(msg, MessageType.INFO)

    def header(self, msg: str, width: int = 60) -> None:
        """Display a header message."""
        if self.output_mode == OutputMode.MINIMAL:
            print(msg)  # noqa: T201
        else:
            separator = "=" * width
            centered = msg.center(width)
            formatted_sep = self._format_message(separator, MessageType.HEADER)
            formatted_msg = self._format_message(centered, MessageType.HEADER)
            print(f"\n{formatted_sep}\n{formatted_msg}\n{formatted_sep}")  # noqa: T201
        self.logger.debug("Header: %s", msg)

    def separator(self, char: str = "-", width: int = 60) -> None:
        """Display a separator line."""
        if self.output_mode != OutputMode.MINIMAL:
            print(char * width)  # noqa: T201

    def result(
        self,
        label: str,
        value: object,
        indent: int = 0,
        wrap: bool = False,
        wrap_indent: int = 0,
    ) -> None:
        """Display a labeled result."""
        indent_str = " " * indent
        formatted_label = self._format_message(f"{label}:", MessageType.RESULT)
        text = str(value)

        if wrap:
            prefix_len = indent + len(label) + 2
            text = textwrap.fill(
                text,
                width=shutil.get_terminal_size().columns - 1,
                initial_indent=" " * prefix_len,
                subsequent_indent=" " * (prefix_len + wrap_indent),
                break_long_words=False,
                break_on_hyphens=False,
            )[prefix_len:]

        print(f"{indent_str}{formatted_label} {text}")  # noqa: T201
        self.logger.debug("%s: %s", label, value)

    def list_items(
        self,
        items: list[str],
        numbered: bool = False,
        indent: int = 2,
    ) -> None:
        """Display a list of items."""
        indent_str = " " * indent
        for i, item in enumerate(items, 1):
            if numbered:
                print(f"{indent_str}{i}. {item}")  # noqa: T201
            else:
                print(f"{indent_str}• {item}")  # noqa: T201
        self.logger.debug("listed %d items", len(items))

    def table(
        self,
        headers: list[str],
        rows: list[list[str]],
        col_widths: list[int] | None = None,
    ) -> None:
        """Display a simple table."""
        if not col_widths:
            col_widths = [
                max(len(str(row[i])) for row in [headers, *rows])
                for i in range(len(headers))
            ]

        header_row = " | ".join(
            str(h).ljust(w) for h, w in zip(headers, col_widths, strict=True)
        )
        sep = "-+-".join("-" * w for w in col_widths)

        print(self._format_message(header_row, MessageType.HEADER))  # noqa: T201
        print(sep)  # noqa: T201

        for row in rows:
            row_str = " | ".join(
                str(cell).ljust(w) for cell, w in zip(row, col_widths, strict=True)
            )
            print(row_str)  # noqa: T201

        self.logger.debug("Displayed table with %d rows", len(rows))

    def prompt(self, question: str, default: str | None = None) -> str:
        """Prompt user for input."""
        prompt_text = f"{question} [{default}]: " if default else f"{question}: "
        formatted_prompt = self._format_message(prompt_text, MessageType.PROMPT)
        response = input(formatted_prompt).strip()

        if not response and default:
            response = default

        self.logger.debug("Prompt '%s' -> '%s'", question, response)
        return response

    def confirm(self, question: str, default: bool = False) -> bool:
        """Ask for yes/no confirmation."""
        default_str = "Y/n" if default else "y/N"
        response = self.prompt(f"{question} ({default_str})", "").lower()

        if not response:
            return default
        return response.startswith("y")

    def choice(
        self,
        question: str,
        options: list[str],
        default: int | None = None,
    ) -> int:
        """Present multiple choice options."""
        self.info(question)
        self.list_items(options, numbered=True)

        while True:
            default_str = str(default) if default is not None else None
            response = self.prompt("Enter choice number", default_str)

            try:
                chosen = int(response)
                if 1 <= chosen <= len(options):
                    return chosen - 1  # Return 0-indexed
                self.error(f"Please enter a number between 1 and {len(options)}")
            except ValueError:
                self.error("Please enter a valid number")

    def progress(self, current: int, total: int, label: str = "Progress") -> None:
        """Display a simple progress indicator."""
        percentage = (current / total) * 100 if total > 0 else 0
        bar_length = 40
        filled = int(bar_length * current / total) if total > 0 else 0
        bar = "█" * filled + "░" * (bar_length - filled)

        print(  # noqa: T201
            f"\r{label}: [{bar}] {percentage:.1f}% ({current}/{total})",
            end="",
            flush=True,
        )

        if current >= total:
            print()  # noqa: T201

    def clear_screen(self) -> None:
        """Clear the console screen."""
        cmd = ["cls"] if os.name == "nt" else ["clear"]
        subprocess.run(cmd, check=False)
        self.logger.debug("Screen cleared")

    def debug(self, msg: str) -> None:
        """Log debug message (not shown to user unless verbose mode)."""
        self.logger.debug(msg)

    def blank_line(self, count: int = 1) -> None:
        """Print blank lines."""
        print("\n" * (count - 1))  # noqa: T201

    @classmethod
    def edges_to_facelet_string(cls, perm: list[int], ori: list[int]) -> str:
        """Build a 54-char URFDLB facelet string from edge permutation and orientation.

        perm[pos] = edge cubie at position pos
        ori[pos] = 0 (oriented) or 1 (flipped)

        Edge numbering:
            0 UF, 1 UB, 2 UR, 3 UL, 4 DF, 5 DR,
            6 DB, 7 DL, 8 FR, 9 FL, 10 BL, 11 BR
        """
        faces = "URFDLB"
        facelets = {f"{f}{i}": f for f in faces for i in range(1, 10)}

        for pos in range(12):
            colors = list(cls.CUBE_EDGE_COLORS[perm[pos]])
            if ori[pos]:
                colors.reverse()
            f1, f2 = cls.CUBE_EDGE_FACELETS[pos]
            facelets[f1] = colors[0]
            facelets[f2] = colors[1]

        return "".join(facelets[f"{f}{i}"] for f in faces for i in range(1, 10))

    @classmethod
    def _cube_gap(cls, n: int) -> str:
        return f"{cls.CUBE_BLACK}{' ' * n}{cls.RESET}"

    @classmethod
    def _cube_sticker_line(cls, c: str) -> str:
        return f"{cls.CUBE_BG[c]}{' ' * cls.CUBE_W}{cls.RESET}"

    @classmethod
    def _cube_face_lines(cls, stickers: str, plain: bool = False) -> list[str]:
        if plain:
            return [" ".join(stickers[3 * r : 3 * r + 3]) for r in range(3)]

        lines = []
        for r in range(3):
            for _ in range(cls.CUBE_H):
                lines.append(
                    cls._cube_gap(cls.CUBE_GAP_X).join(
                        cls._cube_sticker_line(stickers[3 * r + c]) for c in range(3)
                    ),
                )
            if r < 2:
                lines.extend(
                    cls._cube_gap(3 * cls.CUBE_W + 2 * cls.CUBE_GAP_X)
                    for _ in range(cls.CUBE_GAP_Y)
                )
        return lines

    def cube_from_cube_string(self, cube: str) -> None:
        """Display a 54-character Kociemba facelet string (URFDLB order)."""
        if len(cube) != 54:
            msg = "Cube string must have length 54."
            raise ValueError(msg)

        plain = not (self.output_mode == OutputMode.COLORED and sys.stdout.isatty())

        faces = {
            "U": cube[0:9],
            "R": cube[9:18],
            "F": cube[18:27],
            "D": cube[27:36],
            "L": cube[36:45],
            "B": cube[45:54],
        }

        fw = 5 if plain else 3 * self.CUBE_W + 2 * self.CUBE_GAP_X
        pad = " " * (fw + self.CUBE_SEP)
        sep = " " * self.CUBE_SEP

        def label(name: str) -> str:
            return name.center(fw)

        print()  # noqa: T201
        print(pad + label("Up"))  # noqa: T201
        for line in self._cube_face_lines(faces["U"], plain):
            print(pad + line)  # noqa: T201

        print()  # noqa: T201
        print(sep.join(label(n) for n in ("Left", "Front", "Right", "Back")))  # noqa: T201
        rows = [self._cube_face_lines(faces[f], plain) for f in "LFRB"]
        for parts in zip(*rows, strict=True):
            print(sep.join(parts))  # noqa: T201

        print()  # noqa: T201
        print(pad + label("Down"))  # noqa: T201
        for line in self._cube_face_lines(faces["D"], plain):
            print(pad + line)  # noqa: T201

        self.logger.debug("Displayed cube: %s", cube)

    def cube_from_edges(self, perm: list[int], ori: list[int]) -> None:
        """Display a cube with only edges tracked (centers/corners solved)."""
        self.cube_from_cube_string(self.edges_to_facelet_string(perm, ori))


# Example usage
if __name__ == "__main__":
    import time

    # Initialize interface
    ui = CLIInterface(output_mode=OutputMode.COLORED)

    # Different message types
    ui.header("3BLD Analytic Generator")
    ui.info("Application started successfully")
    ui.success("Settings loaded")
    ui.warning("Some comm files are disabled")
    ui.error("Failed to load spreadsheet", Exception("File not found"))

    ui.blank_line()
    ui.separator()

    # Results
    ui.result("Buffer", "UF")
    ui.result("Letter Scheme", "Speffz")

    ui.blank_line()

    # lists
    ui.info("Available buffers:")
    ui.list_items(["UF", "UB", "DF", "DB"], numbered=True)

    ui.blank_line()

    # Table
    ui.info("Comm Statistics:")
    ui.table(
        headers=["Buffer", "Count", "Learned"],
        rows=[
            ["UF", "384", "280"],
            ["UB", "384", "150"],
        ],
    )

    ui.blank_line()

    # Prompts
    name = ui.prompt("Enter your name", default="User")
    ui.info(f"Hello, {name}!")

    if ui.confirm("Do you want to continue?", default=True):
        ui.success("Continuing...")
    else:
        ui.warning("Operation cancelled")

    ui.blank_line()

    # Multiple choice
    options = ["Drill stickers", "Practice algs", "Generate scramble"]
    chosen_idx = ui.choice("What would you like to do?", options)
    ui.success(f"You selected: {options[chosen_idx]}")

    ui.blank_line()

    # Progress
    for i in range(1, 101):
        ui.progress(i, 100, "Loading")
        time.sleep(0.02)

    ui.success("All operations complete!")
