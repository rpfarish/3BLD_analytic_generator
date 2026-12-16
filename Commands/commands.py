import json
from collections import defaultdict
from pathlib import Path
from random import choice, shuffle

from comms.comms import Comms
from Commutator.comm_shift import _get_comm, comm_shift
from Commutator.invert_solution import invert_solution
from Cube import Memo
from Cube.solution import Solution
from dlin.tracer import rotate_face_precedence, rotate_to_buffer
from Drill.drill import Drill, DrillConfig
from Drill.scramble_generator import Pair, letter_scheme_from_settings
from Letterscheme.letterscheme import (
    LetterScheme,
    convert_letterpairs,
    sort_face_precedence,
)
from Settings.settings import Settings
from Ui.interface import CLIInterface

DEFAULT_DRILL_SAVE = Path("cache/drill_save.json")


def remove_corner_piece(target_list, piece, letter_scheme):
    """Remove a corner piece and its two adjacent stickers from the target list."""
    piece_adj1, piece_adj2 = Memo(ls=letter_scheme).adj_corners[piece]
    target_list.remove(piece)
    target_list.remove(piece_adj1)
    target_list.remove(piece_adj2)
    return target_list


def remove_edge_piece(target_list, piece, letter_scheme):
    """Remove an edge piece and its adjacent sticker from the target list."""
    piece_adj1 = Memo(ls=letter_scheme).adj_edges[piece]
    target_list.remove(piece)
    target_list.remove(piece_adj1)
    return target_list


def generate_corner_drill_list(ltr_scheme: LetterScheme, buffer, target, invert=False):
    """Generate drill list for corner pieces."""
    all_targets = ltr_scheme.get_corners()
    remove_corner_piece(all_targets, buffer, ltr_scheme)

    target_list = all_targets[:]
    remove_corner_piece(target_list, target, ltr_scheme)

    if invert:
        return {i + target for i in target_list}

    return {target + i for i in target_list}


def generate_edge_drill_list(
    ltr_scheme: LetterScheme, buffer: str, target: str, invert: bool
) -> set[str]:
    """Generate drill list for edge pieces."""
    all_targets = ltr_scheme.get_edges()
    remove_edge_piece(all_targets, buffer, ltr_scheme)

    target_list = all_targets[:]
    remove_edge_piece(target_list, target, ltr_scheme)

    if not invert:
        return {target + i for i in target_list}

    return {i + target for i in target_list}


def select_cycles(
    categorize_cycles: dict[tuple[str, str], list[tuple[str, str]]],
    max_cycle_len: int = 3,
) -> list[tuple[str, str]]:
    keys = list(categorize_cycles.keys())
    shuffle(keys)  # randomness lives here

    used = set()
    cycles = []
    for a, b in keys:
        if len(cycles) >= max_cycle_len:
            break
        if a not in used and b not in used:
            cycles.append(choice(categorize_cycles[(a, b)]))
            used.add(a)
            used.add(b)

    return cycles


class Commands:
    def __init__(self, ui: CLIInterface, settings: Settings) -> None:
        self.ui = ui
        self.settings = settings

    def memo(self, args) -> None:
        """Memo: memo [scramble] [-l filename] [-s filename]
        Description:
            Describes memorization for a scramble in the given
            letter scheme and provides analysis like approximate
            alg count, dlin trace, or dlin optimal combination
            (Currently only available for edges).
            For scrambles with parity, UF-UR swap is done
            (or whatever swap is specified in settings).
            Swap must preserve F/B edge orientation.
        Options:
            -l filename loads scrambles from FILENAME text file
            -s filename saves SCRAMBLE to FILENAME text file
        Aliases:
            m
        """

        if not args:
            self.ui.info(self.memo.__doc__)
            return

        scramble = " ".join(args).replace("3'", "")

        if scramble.startswith("-l"):
            _, file_name = scramble.split()
            file_name = f"{file_name}.txt" if ".txt" not in file_name else file_name
            with open(file_name) as f:
                for num, scram in enumerate(f.readlines(), 1):
                    # print("Scramble number:", num)

                    if not scram:
                        continue
                    # TODO:: cleanup memo output
                    s = Solution(scram.strip().strip('"'), self.ui, self.settings)
                    s.display()
            return

        elif "-s" in scramble:
            scramble = scramble.strip('"').split()
            f_index = scramble.index("-s")
            file_name = scramble[f_index + 1]
            scramble = scramble[:f_index]
            file_name = f"{file_name}.txt" if ".txt" not in file_name else file_name
            scramble = " ".join(scramble)

            with open(file_name, "a+") as f:
                f.write(scramble.strip('"'))
                f.write("\n")
                f.close()

        if not scramble:
            self.ui.warning("No input scramble provided")
            return

        # TODO:: cleanup memo output
        s = Solution(scramble.strip().strip('"'), self.ui, self.settings)
        s.display()

    def comm(
        self,
        args,
        file_comms: list[tuple[str, Comms]],
    ) -> None:
        """Comm: comm [buffer] [target pair] [-r]
        Description: Displays the commutator given from the imported comm sheets.
        Options:
            -r Enters rapid mode to quickly enter many comms from the same buffer.
               Enter q to exit. To change buffer, enter -b [buffer].
        Aliases:
            c
        Usage:
            comm UF AB
            (rapid) -b UFR
        """
        args = list(args)
        rapid = "-r" in args
        if rapid:
            args.remove("-r")

        if not args:
            self.ui.info(self.comm.__doc__)
            return

        max_len = max((len(name) for name, _ in file_comms), default=0)
        lookup = args

        while True:
            buffer, *cycles = lookup
            buffer = sort_face_precedence(buffer.upper())

            for cycle in map(str.upper, cycles):
                a, b = LetterScheme().convert_pair_to_pos(buffer, cycle)
                let1, let2 = (a, b) if self.settings.letter_scheme.is_default else cycle

                for list_name, comms in file_comms:
                    cur_comm = (
                        _get_comm(comms, buffer, a, b)
                        or comm_shift(comms, buffer, a, b)
                        or invert_solution(_get_comm(comms, buffer, b, a))
                        or invert_solution(comm_shift(comms, buffer, b, a))
                    )
                    result = cur_comm or "Not listed!"
                    print(f"{list_name.title():<{max_len}} {let1 + let2}: {result}")
                print()

            if not rapid:
                return

            while True:
                entry = input("(rapid) ").split()
                if not entry:
                    continue
                if entry[0].lower() in {"q", "quit", "exit"}:
                    return
                if "-b" in entry:
                    i = entry.index("-b")
                    if i + 1 >= len(entry):
                        self.ui.warning("-b needs a buffer, e.g. -b UFR")
                        continue
                    buffer = sort_face_precedence(entry[i + 1].upper())
                    del entry[i : i + 2]
                if entry:
                    break

            lookup = [buffer, *entry]

    def drill(self, args):
        """Drill: drill [-c | -e] [-r] [-f]

        Description:
            Drills a list of letterpairs from the text file until all
            pairs are drilled.

            In the text file, enter a pair as AB for just that pair
            or A* to drill all pairs that start with A (or *A for inverses).
            Letterpairs in quotes signify that a pair that was already
            drilled has occurred again.
            If frequency is not specified, it defaults to 3 and
            will reduce as cases decrease.
            Press r to repeat all of the pairs not in quotes.
            Enter q to exit anytime.
        Options:
            -c  Loads corner comms to drill from drill_lists/drill_list_corners.txt
            -e  Loads edge comms to drill from drill_lists/drill_list_edges.txt
            -b  Drills both corner and edge comms together like -c and -e
            -ps Use Pseudoswap to memo edges (defaults to weakswap)
        Not Implemented:
            -r Randomly generates scrambles indefinitely and does not remove drilled letterpairs
            -f Specifies the number of cycles to be included in a scramble (Recommended 2).
        Aliases:
            d
        Usage:
            drill -c
            drill -e -r -f 2
        """
        if not args:
            self.ui.info(self.drill.__doc__)
            return

        args = [arg.lower() for arg in args]
        buffers = self.settings.buffers

        freq = -1
        if "-f" in args:
            index = args.index("-f")
            freq = args[index + 1]

        use_pseudoswap = "-ps" in args

        if "-b" in args:
            self.drill_both(args, buffers, freq, use_pseudoswap=use_pseudoswap)
            print("drilling both")

        elif "-c" in args or "-corner" in args:
            self.drill_corners(args, buffers, freq)
        elif "-e" in args or "-edge" in args:
            self.drill_edges(args, buffers, freq)

    def pair_drill(self, args: list[str]) -> None:
        """Pair: pg [-c | -e]
        Description:
            Drills every valid letter pair of the current letter scheme once
            per shuffled cycle (no doubles, no two letters on the same piece,
            nothing on the buffer piece). Progress is saved per piece type
            and buffer, and a finished cycle reshuffles automatically.
            Enter marks a pair done, s shows stats, q quits.
        Options:
            -c  Corner pairs (uses the corner buffer from settings)
            -e  Edge pairs (uses the edge buffer from settings)
        Aliases:
            pg
        Usage:
            pg -c
            pg -e
        """
        flags = {arg.lower() for arg in args}
        corners = bool(flags & {"-c", "-corner"})
        edges = bool(flags & {"-e", "-edge"})

        if corners == edges:
            self.ui.info(self.pair_drill.__doc__)
            return

        piece_type = "corners" if corners else "edges"
        buffer = self.settings.buffers["corner_buffer" if corners else "edge_buffer"]

        Drill(
            self.ui,
            letter_scheme=self.settings.letter_scheme,
            cur_settings=self.settings,
        ).drill_letter_pairs(piece_type, buffer)

    def get_corner_algs(self, buffers, convert_to_pair=True):

        letter_scheme = LetterScheme()

        all_corner_letters = {
            i.name for i in letter_scheme.scheme.values() if i.type == "c"
        }
        all_corner_letters.add("*")

        with open("drill_lists/drill_list_corners.txt") as f:
            algs = f.read().splitlines()

        buffer = buffers["corner_buffer"]
        converted_buffer = letter_scheme[buffer]
        piece_adj1, piece_adj2 = Memo(ls=letter_scheme).adj_corners[converted_buffer]

        # calculate the freq of each alg involving a certain piece
        new_algs = set()
        pos_algs = set()
        for alg_line in algs:
            alg = alg_line.strip().upper()

            if not alg or alg.startswith("//"):
                continue

            # buffer in list
            if converted_buffer in alg or piece_adj1 in alg or piece_adj2 in alg:
                print(
                    f"Please remove the buffer's letters {converted_buffer}, {piece_adj1} or {piece_adj2} from {alg}"
                )
                print(f"Skipping {alg}")
                continue

            mid = len(alg) // 2
            a, b = alg[:mid], alg[mid:]
            if invalid := [x for x in (a, b) if x not in all_corner_letters]:
                self.ui.warning(f"{alg} has letters {invalid} not in the letterscheme")
                self.ui.info("Skipping...")
                continue

            if "*" in alg:
                starts_with_star = alg.startswith("*")
                sticker_to_drill = alg[starts_with_star]

                algs_to_drill = generate_corner_drill_list(
                    letter_scheme,
                    converted_buffer,
                    sticker_to_drill,
                    invert=starts_with_star,
                )

                sticker_algs = convert_letterpairs(
                    algs_to_drill,
                    "letter_to_loc",
                    letter_scheme,
                    piece_type="corners",
                )

                new_algs.update(sticker_algs)

                pos_algs.update(
                    Pair(pair[: len(pair) // 2], pair[len(pair) // 2 :])
                    for pair in sticker_algs
                )
                continue

            converted = letter_scheme.convert_pair_to_pos_type(alg, "corner")
            alg = "".join(converted)
            new_algs.add(alg)

            pos_algs.add(Pair(alg[: len(alg) // 2], alg[len(alg) // 2 :]))

        if not convert_to_pair:
            return new_algs
        else:
            return list(pos_algs)

    def drill_corners(self, args, buffers, freq):
        algs = self.get_corner_algs(buffers)

        if not algs:
            print("Algs to drill is empty")
            return

        categorize_cycles: dict[tuple[str, str], list[str]] = defaultdict(list)
        # get split pair
        # rotate name to buffer name
        # sort pair to buffer order
        buffer_weight = {
            buf: i for i, buf in enumerate(self.settings.dlin_buffers["corner"])
        }

        buff = self.settings.dlin_buffers["corner"]

        m = len(algs[-1])
        first = slice(m // 2)
        second = slice(m // 2, None)
        for pair in algs:
            a, b = pair[first], pair[second]
            ra, rb = rotate_to_buffer(a, buff), rotate_to_buffer(b, buff)
            x, y = sorted([ra, rb], key=lambda x: buffer_weight[x])
            categorize_cycles[(x, y)].append(a + b)

        # pprint(categorize_cycles)

        # how to choose non overlap pairs?

        cycles = select_cycles(categorize_cycles, 3)
        print("cycles", cycles)

        Drill(self.ui).drill_corner_sticker(
            algs_to_drill=algs,
            letter_scheme=LetterScheme(),
            buffer=buffers["corner_buffer"],
            _random_pairs="-r" in args,
            _freq=freq,
        )

    def get_edge_algs(self, buffers, convert_to_pair=False):
        letter_scheme = LetterScheme()

        all_edge_letters = {
            i.name for i in letter_scheme.scheme.values() if i.type == "e"
        }
        all_edge_letters.add("*")

        with Path("drill_lists/drill_list_edges.txt").open() as f:
            algs = f.read().splitlines()

        buffer = buffers["edge_buffer"]
        converted_buffer = letter_scheme[buffer]
        piece_adj1 = Memo(ls=letter_scheme).adj_edges[converted_buffer]

        # calculate the freq of each alg involving a certain piece
        new_algs = set()
        pos_algs = set()
        for alg_line in algs:
            alg = alg_line.strip().upper()

            if not alg or alg.startswith("//"):
                continue

            if converted_buffer in alg or piece_adj1 in alg:
                print(
                    f"Please remove the buffer's letters {converted_buffer}, {piece_adj1} "
                )

                self.ui.info(f"Skipping {alg}")
                continue

            mid = len(alg) // 2
            a, b = alg[:mid], alg[mid:]
            if invalid := [x for x in (a, b) if x not in all_edge_letters]:
                self.ui.warning(f"{alg} has letters {invalid} not in the letterscheme")
                self.ui.info("Skipping...")
                continue

            if "*" in alg:
                starts_with_star = alg.startswith("*")
                sticker_to_drill = alg[starts_with_star]

                algs_to_drill = generate_edge_drill_list(
                    letter_scheme,
                    converted_buffer,
                    sticker_to_drill,
                    invert=starts_with_star,
                )

                sticker_algs = convert_letterpairs(
                    algs_to_drill,
                    "letter_to_loc",
                    letter_scheme,
                    piece_type="edges",
                )
                new_algs.update(sticker_algs)

                pos_algs.update(
                    Pair(pair[: len(pair) // 2], pair[len(pair) // 2 :])
                    for pair in sticker_algs
                )
                continue

            converted = letter_scheme.convert_pair_to_pos_type(alg, "edge")
            alg = "".join(converted)
            new_algs.add(alg)
            pos_algs.add(Pair(alg[: len(alg) // 2], alg[len(alg) // 2 :]))

        if not convert_to_pair:
            return new_algs
        else:
            return list(pos_algs)

    def drill_edges(self, args, buffers, freq):
        algs = self.get_edge_algs(buffers)
        if not algs:
            print("Algs to drill is empty")
            return

        categorize_cycles: dict[tuple[str, str], list[str]] = defaultdict(list)
        # get split pair
        # rotate name to buffer name
        # sort pair to buffer order
        buffer_weight = {
            buf: i for i, buf in enumerate(self.settings._dlin_buffers["edge"])
        }

        m = len(algs[-1])
        first = slice(m // 2)
        second = slice(m // 2, None)
        for pair in algs:
            a, b = pair[first], pair[second]
            ra, rb = rotate_face_precedence(a), rotate_face_precedence(b)
            x, y = sorted([ra, rb], key=lambda x: buffer_weight[x])
            categorize_cycles[(x, y)].append(a + b)

        # pprint(categorize_cycles)

        # how to choose non overlap pairs?

        cycles = select_cycles(categorize_cycles, 3)
        print("cycles", cycles)

        print(algs)

        Drill(self.ui).drill_edge_sticker(
            algs_to_drill=algs,
            letter_scheme=LetterScheme(),
            buffer=buffers["edge_buffer"],
            _random_pairs="-r" in args,
            _freq=freq,
        )

    def drill_both(self, args, buffers, freq, use_pseudoswap):
        corner_algs = self.get_corner_algs(buffers)
        edge_algs = self.get_edge_algs(buffers)
        scheme = letter_scheme_from_settings("settings.json")
        print("command drill both")

        Drill(self.ui)._run_sticker_drill_loop_both(
            corner_algs_to_drill=corner_algs,
            edge_algs_to_drill=edge_algs,
            letter_scheme=LetterScheme(),
            corner_buffer=buffers["corner_buffer"],
            edge_buffer=buffers["edge_buffer"],
            scheme=scheme,
            use_pseudoswap=use_pseudoswap,
        )

    def display_help(self) -> None:
        self.ui.header("3BLD Analytic Generator - Command Reference")

        commands = [
            ["memo, m", "Memorize a cube scramble"],
            ["drill, d", "Practice specific stickers"],
            ["pg", "Drill letter pairs (-c corners, -e edges)"],
            ["cbuff, cb", "Drill floating buffers with cycle breaks"],
            # ["buffer, b, buff", "Drill buffer cases"],
            # ["comm, c", "Look up a commutator"],
            # ["algs, a", "Drill custom algorithms (comma-separated)"],
            # ["cyclebreak, cb", "Practice cycle breaks"],
            # ["twist, t", "Drill corner twists"],
            # ["flip", "Drill edge flips"],
            # ["ltct", "Last Two Corner Twist drill"],
            # ["tc", "Two-color memo drill"],
            # ["ltrscm, ls", "Change letter scheme"],
            # ["alger", "Generate random algorithms"],
            # ["arb", "Get random buffer"],
            # ["time, timeup", "Show session duration"],
            # ["reload", "Reload settings from file"],
            # ["clear", "Clear the screen"],
            # ["qself.uit, q, exit", "Exit the application"],
            ["help, h, ?", "Display this help message"],
        ]

        self.ui.table(
            headers=["Command", "Description"], rows=commands, col_widths=[20, 50]
        )

        self.ui.blank_line()
        # self.ui.info("Tip: Use '!' or '!r' to repeat the last command")

    def drill_cycle_breaks(self, args):
        # TODO: Make work with both edge and corner buffers
        """Syntax: cbuff <buffer>
        Desc: scrambles with flips/twists and cycle breaks for all buffers
        EG: cb UF
        """

        if not args:
            self.ui.info(self.drill_cycle_breaks.__doc__)
            return

        buffer = args[0].upper()

        if len(buffer) == 2:
            buffer_order = self.settings.buffer_order["edges"]
            Drill(self.ui).cycle_break_floats_edges(buffer, buffer_order=buffer_order)
        else:
            buffer_order = self.settings.buffer_order["corners"]
            Drill(self.ui).cycle_break_floats_corners(buffer, buffer_order=buffer_order)

    def drill_buffer(
        self,
        args: list[str],
        file_comms,
        filename: str | Path | None = None,
        buffer_order=None,
        letter_scheme=None,
    ) -> None:
        """Buffer: buffer [buffer] [-l] [-r] [--export] [-n]
        Description: Drill all floating cycles for the input buffer
            with edge or corner only scrambles. Progress is saved to
            a file, and can be loaded using -l. Usually drills a pair
            only once, but with -r you can drill random pairs indefinitely.
            When using --export and -r, -n (number of scrambles)
            must also be specified to avoid running forever.
        Options:
            -l [file] Loads the comm progress from a .json file
            -r        Enables random pairs
            --export  Generates a text file of all scrambles to drill
                      all pairs of the given buffer.
            -n        When using --export and -r, -n specifies the number scrambles

        Aliases:
            b
            buff
            buffer
        Usage:
            buff UFR
            b UL -l
        """
        if not args:
            self.ui.warning("No buffer specified")
            self.ui.info(self.drill_buffer.__doc__ or "Usage: buffer <buffer_name>")
            return

        save_path = Path(filename) if filename is not None else DEFAULT_DRILL_SAVE
        order = self.settings.buffer_order if buffer_order is None else buffer_order
        scheme = self.settings.letter_scheme if letter_scheme is None else letter_scheme

        try:
            self.ui.info(f"Starting buffer drill: {args[0].upper()}")
            self._run_buffer_drill(args, file_comms, save_path, order, scheme)
        except Exception as e:  # noqa: BLE001
            self.ui.error("Failed to run buffer drill", e)

    def _run_buffer_drill(
        self,
        args: list[str],
        file_comms,
        cache: Path,
        buffer_order,
        letter_scheme,
    ) -> None:
        buffer, *flags = args
        buffer = sort_face_precedence(buffer.upper())

        return_list = "--export" in flags
        random_pairs = "-r" in flags
        load = "-l" in flags
        number_of_scrambles = 0

        if "-n" in flags:
            n_index = flags.index("-n") + 1
            if n_index >= len(flags) or not flags[n_index].isdigit():
                self.ui.warning("-n needs a number, e.g. -n 10")
                return
            number_of_scrambles = int(flags[n_index])

        if return_list and random_pairs and not number_of_scrambles:
            self.ui.warning("--export with -r runs forever; add -n [number]")
            return

        if load:
            i = flags.index("-l")
            if i + 1 < len(flags) and not flags[i + 1].startswith("-"):
                cache = Path(flags[i + 1])

        cache.parent.mkdir(parents=True, exist_ok=True)
        if not cache.exists():
            cache.write_text('{"description": "Saves states of drilling buffers"}')

        data = json.loads(cache.read_text())
        saved = data.get(buffer, [])

        drill_set: set[str] | None = None
        if random_pairs:
            pass
        elif load:
            if saved:
                drill_set = set(saved)
            else:
                self.ui.info(f"No saved progress for {buffer}, starting fresh")
        elif saved:
            self.ui.warning("Buffer drill file is not empty for that buffer")
            self.ui.info(f"{len(saved)} comms remaining")
            self.ui.info("Continuing will rewrite the buffer drill file")
            self.ui.info("To load the drill file add '-l' to the command")
            answer = input("Are you sure you want to continue y/n?: ").lower()
            if answer not in {"y", "yes"}:
                self.ui.info("Aborting...")
                return
            data[buffer] = []
            cache.write_text(json.dumps(data, indent=2))

        cfg = DrillConfig(
            return_list=return_list,
            translate_memo=True,
            drill_set=drill_set,
            random_pairs=random_pairs,
            number_of_scrambles=number_of_scrambles,
        )
        drill = Drill(
            self.ui,
            buffer_order=buffer_order,
            letter_scheme=letter_scheme,
            cur_settings=self.settings,
            cache_path=cache,
        )

        if len(buffer) == 3:
            drill.drill_corner_buffer(buffer, config=cfg, file_comms=file_comms)
        else:
            drill.drill_edge_buffer(buffer, config=cfg, file_comms=file_comms)

    def drill_both_generated(
        self,
        args,
    ):
        buffers = self.settings.buffers
        corner_algs = self.get_corner_algs(buffers, convert_to_pair=True)
        edge_algs = self.get_edge_algs(buffers, convert_to_pair=True)

        # this doesn't matter as long as we're not floating
        # should be imported from settings tho
        target_corner_buffer = self.settings.buffers["corner_buffer"]
        target_edge_buffer = self.settings.buffers["edge_buffer"]

        if "-ec" in args:
            i = args.index("-ec")
            required_edge_pair_count = int(args[i + 1])
        else:
            required_edge_pair_count = 3

        if "-cc" in args:
            i = args.index("-cc")
            required_corner_pair_count = int(args[i + 1])
        else:
            required_corner_pair_count = 3

        use_weakswap = False

        if "-ps" in args:
            use_weakswap = False

        if "-ws" in args:
            use_weakswap = True

        Drill(self.ui).drill_combined_states(
            edge_algs=edge_algs,
            target_edge_buffer=target_edge_buffer,
            required_edge_pair_count=required_edge_pair_count,
            corner_algs=corner_algs,
            target_corner_buffer=target_corner_buffer,
            required_corner_pair_count=required_corner_pair_count,
            use_weakswap=use_weakswap,
        )
