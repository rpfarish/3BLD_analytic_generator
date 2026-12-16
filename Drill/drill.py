"""Drill session manager for BLD training."""

from Drill.scramble_generator import Pair

import functools
import itertools
import json
import random
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import ClassVar

import dlin
from comms.comms import COMMS
from Commutator.comm_shift import comm_shift
from Cube import Cube
from Cube.memo import Memo
from Letterscheme.letterscheme import LetterScheme, convert_letterpairs
from Scramble import get_scramble
from Settings.settings import Settings
from Ui.interface import CLIInterface

DEBUG = 0

_DRILL_CACHE = Path("cache/drill_save.json")
_SCRAMS_DIR = Path("scrams")
_PAIR_CACHE = Path("cache/pair_drill_save.json")

_RESET = "\033[0m"
_BOLD = "\033[1m"
_WHITE = "\033[97m"


def input_with_quit(message: str = "") -> str:
    try:
        response = input(message)
    except KeyboardInterrupt:
        sys.exit()
    else:
        if response.lower().startswith("q"):
            return "return"
        return response


def generate_combined_scramble(corner_scram, edge_scram):
    corner_cube = Cube(corner_scram)
    edge_cube = Cube(edge_scram)

    if corner_cube.has_parity ^ edge_cube.has_parity:
        edge_cube = Cube(edge_scram, can_parity_swap=False, auto_scramble=False)
        edge_cube.manual_parity_swap()
        edge_cube.scramble_cube()

    edge_cube.set_corner_state(corner_cube)

    return edge_cube.solve(invert=True)


def piece_id(sticker: str) -> str:
    """Canonical piece name: sorted letters, so UF/FU and UFR/FRU/RUF all collapse."""
    return "".join(sorted(sticker))


def _piece_key(letter: str, adj: dict) -> frozenset[str]:
    """All letters on the same physical piece as `letter` (corner: 3, edge: 2)."""
    neighbours = adj[letter]
    if isinstance(neighbours, str):
        neighbours = (neighbours,)
    return frozenset((letter, *neighbours))


def _lowest_bit_index(mask: int) -> int:
    return (mask & -mask).bit_length() - 1


def _exact_matching(adj: dict[str, set[str]]) -> int:
    """Exact maximum matching via bitmask DP, O(2^n * n). Fine for n <= ~16."""
    verts = list(adj)
    idx = {v: i for i, v in enumerate(verts)}
    nbr = [sum(1 << idx[w] for w in adj[v]) for v in verts]

    @functools.cache
    def f(mask: int) -> int:
        if mask == 0:
            return 0
        u = _lowest_bit_index(mask)
        rest = mask & ~(1 << u)
        best = f(rest)  # leave u unmatched
        cand = nbr[u] & rest
        while cand:
            v = _lowest_bit_index(cand)
            best = max(best, 1 + f(rest & ~(1 << v)))
            cand &= cand - 1
        return best

    return f((1 << len(verts)) - 1)


def max_disjoint_pairs(pairs: Iterable[str], exclude: Collection[str] = ()) -> int:
    """Max number of pairs that can be targeted in one scramble (no shared piece).

    Edge pairs (4 chars) and corner pairs (6 chars) never share pieces,
    so each type is solved as its own graph and the results are summed.
    """
    banned = {piece_id(p) for p in exclude}
    graphs: dict[int, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    for p in pairs:
        h = len(p) // 2
        a, b = piece_id(p[:h]), piece_id(p[h:])
        if a == b or a in banned or b in banned:
            continue
        graphs[len(p)][a].add(b)
        graphs[len(p)][b].add(a)

    return sum(_exact_matching(g) for g in graphs.values())


def min_rounds(pairs: Iterable[str], exclude: Collection[str] = ()) -> int:
    """Lower bound on scrambles needed to drill every pair (one type only).

    Each scramble drills a set of pairs with no shared piece (a matching),
    so rounds >= max(max piece degree, ceil(num_pairs / max_matching)).
    """
    banned = {piece_id(p) for p in exclude}
    adj: dict[str, set[str]] = defaultdict(set)
    degree: dict[str, int] = defaultdict(int)
    total = 0

    for p in pairs:
        h = len(p) // 2
        a, b = piece_id(p[:h]), piece_id(p[h:])
        if a == b or a in banned or b in banned:
            continue
        adj[a].add(b)
        adj[b].add(a)
        degree[a] += 1  # counts every alg, so duplicate piece-pairs add up
        degree[b] += 1
        total += 1

    if total == 0:
        return (
            1 if bool(pairs) else 0
        )  # only buffer-touching pairs: still needs a scramble

    matching = _exact_matching(adj)
    return max(max(degree.values()), -(-total // matching))


@dataclass
class DrillConfig:
    """Configuration for a buffer drill session."""

    return_list: bool = False
    translate_memo: bool = False
    drill_set: set[str] | None = None
    random_pairs: bool = False
    number_of_scrambles: int = 0


from .scramble_generator import (
    buffer_cycle_memo,
    generate_scramble,
    get_categorized_cycles,
    get_scramble_with_target_states,
    select_cycles,
    select_disjoint_letter_pairs,
)


class Drill:
    # TODO: change this
    _MAX_EDGE_PAIRS = 3
    _MAX_CORNER_PAIRS = 2
    _MAX_TRIES: ClassVar[int] = 3000
    _LARGE_SET: ClassVar[int] = 60
    _SMALL_SET: ClassVar[int] = 20
    _CYCLE_COUNT_LARGE: ClassVar[int] = 3
    _CYCLE_COUNT_MEDIUM: ClassVar[int] = 2
    _CYCLE_COUNT_SMALL: ClassVar[int] = 1

    def __init__(
        self,
        ui: CLIInterface,
        memo: Memo | None = None,
        buffer_order: list[str] | None = None,
        letter_scheme: LetterScheme | None = None,
        cur_settings: Settings | None = None,
        cache_path: Path | str = _DRILL_CACHE,
    ) -> None:
        self.ui = ui
        self.cache_path = Path(cache_path)
        self.cube_memo: Memo = (
            memo if memo is not None else Memo(buffer_order=buffer_order)
        )
        self.letter_scheme: LetterScheme = (
            LetterScheme() if letter_scheme is None else letter_scheme
        )
        self.settings: Settings = (
            Settings(ui=ui) if cur_settings is None else cur_settings
        )
        self.max_cycles_per_buffer: dict[str, int] = {
            "".join(sorted(buffer)): (8 - i) // 2
            for i, buffer in enumerate(self.cube_memo.corner_buffer_order, 1)
        }
        self.max_cycles_per_buffer |= {
            "".join(sorted(buffer)): (12 - i) // 2
            for i, buffer in enumerate(self.cube_memo.edge_buffer_order, 1)
        }
        self.total_cases_per_edge_buffer: list[int] = [
            i * (i - 2) for i in range(22, 2, -2)
        ]
        self.total_cases_per_corner_buffer: list[int] = [
            i * (i - 3) for i in range(21, 3, -3)
        ]
        self.total_cases_per_buffer: dict[str, int] = {
            "".join(sorted(buffer)): num
            for buffer, num in zip(
                self.cube_memo.edge_buffer_order + self.cube_memo.corner_buffer_order,
                self.total_cases_per_edge_buffer + self.total_cases_per_corner_buffer,
                strict=True,
            )
        }

    # -------------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------------

    def _compute_cycle_count(self, remaining_count: int) -> int:
        if remaining_count > self._LARGE_SET:
            return self._CYCLE_COUNT_LARGE
        if remaining_count < self._SMALL_SET:
            return self._CYCLE_COUNT_SMALL
        return self._CYCLE_COUNT_MEDIUM

    def _read_drill_cache(self) -> dict:
        if not self.cache_path.exists():
            return {}
        with self.cache_path.open(encoding="utf-8") as f:
            return json.load(f)

    def _dump_drill_cache(self, data: dict) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        with self.cache_path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def _write_drill_cache(self, buffer: str, remaining: set[str]) -> None:
        data = self._read_drill_cache()
        data[buffer] = list(remaining)
        self._dump_drill_cache(data)

    def _clear_drill_cache(self, buffer: str) -> None:
        data = self._read_drill_cache()
        data[buffer] = []
        self._dump_drill_cache(data)

    def _save_scrambles_to_file(self, buffer: str, scrams: dict) -> None:
        timestamp = datetime.now(tz=UTC).strftime("%m-%d-%Y-%H-%M-%S")
        _SCRAMS_DIR.mkdir(parents=True, exist_ok=True)
        file_path = _SCRAMS_DIR / f"buffer-{buffer}-{timestamp}.txt"
        with file_path.open("w", encoding="utf-8") as f:
            for scram, _memo, _comms in scrams.values():
                print(scram, file=f)  # noqa: T201
        self.ui.success(f"Scrambles saved to {file_path}")

    # -------------------------------------------------------------------------
    # Trace
    # -------------------------------------------------------------------------

    def get_dlin_trace(self, scramble: str) -> dict:
        has_parity = (len(scramble.split()) - scramble.count("2")) % 2 == 1
        swap = self.settings.parity_swap_edges.split("-") if has_parity else None

        return dlin.trace(scramble, swap=swap, buffers=self.settings.dlin_buffers)

    # -------------------------------------------------------------------------
    # Memo generation
    # -------------------------------------------------------------------------

    def get_no_cycle_break_memo_corners(
        self,
        scramble: str,
        _letter_scheme: LetterScheme | None,
        buffer: str | None,
        formatted: bool = True,
    ) -> list[str]:
        trace = self.get_dlin_trace(scramble)
        corner_targets: list[str] | None = None
        for cycle in trace["corner"]:
            if cycle["buffer"] == buffer and cycle["targets"]:
                corner_targets = cycle["targets"]
                break

        if not corner_targets:
            return []
        if len(corner_targets) % 2 != 0:
            corner_targets.pop()
        if not corner_targets:
            return []
        if not formatted:
            return corner_targets

        return " ".join(
            f"{corner_targets[i]}{corner_targets[i + 1]}"
            for i in range(0, len(corner_targets) - 1, 2)
        ).split(" ")

    def get_no_cycle_break_memo_edges(
        self,
        scramble: str,
        _letter_scheme: LetterScheme | None,
        buffer: str | None,
        formatted: bool = True,
    ) -> list[str]:
        trace = self.get_dlin_trace(scramble)
        edge_targets: list[str] | None = None
        for cycle in trace["edge"]:
            if cycle["buffer"] == buffer and cycle["targets"]:
                edge_targets = cycle["targets"]
                break

        if not edge_targets:
            return []
        if len(edge_targets) % 2 != 0:
            edge_targets.pop()
        if not edge_targets:
            return []
        if not formatted:
            return edge_targets

        f = " ".join(
            f"{edge_targets[i]}{edge_targets[i + 1]}"
            for i in range(0, len(edge_targets) - 1, 2)
        ).split(" ")
        print("pseudoswap", f)
        return f

    def get_no_cycle_break_memo_edges_weakswap(
        self,
        scramble: str,
        _letter_scheme: LetterScheme | None,
        buffer: str | None,
        formatted: bool = True,
    ) -> list[str]:
        # FIX: only works for UF-UR swap
        edge_targets: list[str] | None = Memo(scramble).memo_edges_weakswap()

        if not edge_targets:
            return []
        if len(edge_targets) % 2 != 0:
            edge_targets.pop()
        if not edge_targets:
            return []
        if not formatted:
            return edge_targets

        f = " ".join(
            f"{edge_targets[i]}{edge_targets[i + 1]}"
            for i in range(0, len(edge_targets) - 1, 2)
        ).split(" ")
        print("weakswap", f)
        return f

    def generate_random_edge_memo(
        self,
        edges: set[str],
        edge_buffer: str | None = None,
        exclude_from_memo: set[str] | None = None,
        random_pairs: bool = False,
    ) -> tuple[str, str]:
        exclude_from_memo = set() if exclude_from_memo is None else exclude_from_memo
        edge_buffer = (
            self.cube_memo.default_edge_buffer if edge_buffer is None else edge_buffer
        )
        memo: list[str] = []

        edge_list = list(edges) if random_pairs else list(edges - exclude_from_memo)
        random.shuffle(edge_list)

        if not edge_list:
            return ("", "")

        m = len(edge_list[-1])
        first = slice(m // 2)
        second = slice(m // 2, None)

        for pair in edge_list:
            edge, edge2 = pair[first], pair[second]
            if edge == self.cube_memo.adj_edges[edge2]:
                continue
            if set(memo).intersection(
                {
                    edge,
                    edge2,
                    self.cube_memo.adj_edges[edge],
                    self.cube_memo.adj_edges[edge2],
                }
            ):
                continue
            memo.extend([edge, edge2])

        if len(memo) % 2 == 1:
            memo.pop()

        scramble = self.cube_memo.scramble_edges_from_memo(memo, str(edge_buffer))
        return scramble, self.cube_memo.format_edge_memo(memo)

    def generate_random_corner_memo(
        self,
        corners: set[str],
        corner_buffer: str | None = None,
        exclude_from_memo: set[str] | None = None,
        random_pairs: bool = False,
    ) -> tuple[str, str]:
        exclude_from_memo = set() if exclude_from_memo is None else exclude_from_memo
        corner_buffer = (
            self.cube_memo.default_corner_buffer
            if corner_buffer is None
            else corner_buffer
        )
        memo: list[str] = []
        memo_set: set[str] = set()

        corners_list = (
            list(corners) if random_pairs else list(corners - exclude_from_memo)
        )
        random.shuffle(corners_list)

        for pair in corners_list:
            corner, corner2 = pair[: len(pair) // 2], pair[len(pair) // 2 :]
            corner_adj1, corner_adj2 = self.cube_memo.adj_corners[corner]
            corner2_adj1, corner2_adj2 = self.cube_memo.adj_corners[corner2]
            if memo_set.intersection(
                {
                    corner,
                    corner_adj1,
                    corner_adj2,
                    corner2,
                    corner2_adj1,
                    corner2_adj2,
                }
            ):
                continue

            memo.extend([corner, corner2])
            memo_set |= {corner, corner2}

            if len(memo) == (
                2 * self.max_cycles_per_buffer["".join(sorted(corner_buffer))]
            ):
                break

        if len(memo) % 2 == 1:
            memo.pop()

        scramble = self.cube_memo.scramble_corners_from_memo(memo, str(corner_buffer))
        return scramble, self.cube_memo.format_corner_memo(memo)

    # -------------------------------------------------------------------------
    # Sticker drills
    # -------------------------------------------------------------------------

    def _run_sticker_drill_loop(
        self,
        algs_to_drill: set[str],
        letter_scheme: LetterScheme | None,
        buffer: str | None,
        get_memo_fn: Callable[[str, LetterScheme | None, str | None], list[str]],
    ) -> None:
        """Shared loop body for corner and edge sticker drills."""
        self.ui.info("Running...")
        number = 0
        tries = 0
        all_algs = algs_to_drill.copy()
        remaining_algs = algs_to_drill.copy()
        len_remaining = len(algs_to_drill)
        cycle_count = self._compute_cycle_count(len(remaining_algs))
        memo_times: list[float] = []
        start = time.perf_counter()

        while remaining_algs:
            scramble = get_scramble.get_scramble_bld()
            memo = get_memo_fn(scramble, letter_scheme, buffer)
            cycles_to_drill = remaining_algs.intersection(set(memo))

            if tries == self._MAX_TRIES or (
                (time.perf_counter() - start) > 2
                and cycle_count > self._CYCLE_COUNT_MEDIUM
            ):
                cycle_count -= 1
                tries = 0

            if len(cycles_to_drill) < cycle_count and tries < self._MAX_TRIES:
                tries += 1
                continue

            if not cycles_to_drill:
                continue

            memo_times.append(time.perf_counter() - start)
            cycle_count = self._compute_cycle_count(len(remaining_algs))
            number += 1
            tries = 0

            self.ui.result("Scramble", f"{number}/{len_remaining}: {scramble}")

            algs_used_ls = list(
                convert_letterpairs(
                    [c for c in memo if c in all_algs],
                    "loc_to_letter",
                    letter_scheme,
                    return_type="list",
                )
            )
            remaining_algs_ls = list(
                convert_letterpairs(
                    remaining_algs,
                    "loc_to_letter",
                    letter_scheme,
                    return_type="list",
                )
            )

            if input_with_quit("Press q to exit:\n") == "return":
                return

            algs_display = ", ".join(
                f"'{a}'" if a not in remaining_algs_ls else a for a in algs_used_ls
            )
            self.ui.result("Algs used", algs_display)

            response = input_with_quit("Enter 'r' to repeat letter pairs: ")
            if response == "return":
                return
            if response == "r":
                len_remaining += len(cycles_to_drill)
                self.ui.blank_line()
                continue

            remaining_algs -= cycles_to_drill
            if len(cycles_to_drill) > 1:
                len_remaining -= len(cycles_to_drill) - 1
            remaining_algs -= remaining_algs.intersection(set(memo))
            self.ui.blank_line()
            start = time.perf_counter()

        if memo_times:
            avg = sum(memo_times) / len(memo_times)
            self.ui.result(
                "Memo",
                f"Avg: {avg:.3f}s, "
                f"Min: {min(memo_times):.3f}s, "
                f"Max: {max(memo_times):.3f}s",
            )

    def drill_corner_sticker(
        self,
        algs_to_drill: set[str],
        letter_scheme: LetterScheme | None = None,
        buffer: str | None = None,
        _random_pairs: bool = False,
        _freq: int = -1,
    ) -> None:
        self._run_sticker_drill_loop(
            algs_to_drill=algs_to_drill,
            letter_scheme=letter_scheme,
            buffer=buffer,
            get_memo_fn=self.get_no_cycle_break_memo_corners,
        )

    def drill_edge_sticker(
        self,
        algs_to_drill: set[str],
        letter_scheme: LetterScheme,
        buffer: str,
        _random_pairs: bool = False,
        _freq: int = -1,
    ) -> None:
        """Brute-force gen-and-check to generate scrambles with a target set of pairs."""
        self._run_sticker_drill_loop(
            algs_to_drill=algs_to_drill,
            letter_scheme=letter_scheme,
            buffer=buffer,
            get_memo_fn=self.get_no_cycle_break_memo_edges,
        )

    def drill_two_color_memo(
        self,
        letter_scheme: LetterScheme | None = None,
        buffer: str | None = None,
    ) -> None:
        self.ui.info("Running...")
        while True:
            scramble = get_scramble.get_scramble()
            no_cb_memo = self.get_no_cycle_break_memo_corners(
                scramble,
                letter_scheme,
                buffer=buffer,
                formatted=False,
            )
            dbr = ("DBR", "BDR", "RDB")
            dfl = ("DFL", "FDL", "LDF")
            dbl = ("DBL", "BDL", "LDB")
            dfr = ("DFR", "FDR", "RDF")

            for i in range(0, len(no_cb_memo) - 1, 2):
                is_dbr_to_dfl = no_cb_memo[i] in dbr and no_cb_memo[i + 1] in dfl
                is_dbl_to_dfr = no_cb_memo[i] in dbl and no_cb_memo[i + 1] in dfr
                if is_dbr_to_dfl or is_dbl_to_dfr:
                    self.ui.info(scramble)
                    if input_with_quit() == "return":
                        return

    # -------------------------------------------------------------------------
    # Cycle-break scramble generation
    # -------------------------------------------------------------------------

    @cache
    def get_edge_pairs(self, edge_buffer: str) -> list[str]:
        edges = self.cube_memo.remove_irrelevant_edge_buffers(
            self.cube_memo.adj_edges.copy(),
            edge_buffer,
        )

        all_edges = [
            i + j
            for i, j in itertools.permutations(edges, 2)
            if i != self.cube_memo.adj_edges[j]
        ]

        return all_edges

    def drill_edge_buffer_cycle_breaks(
        self,
        edge_buffer: str,
        max_depth=19,
    ) -> str:

        all_edges = self.get_edge_pairs(edge_buffer)

        rand_edges = random.sample(
            all_edges,
            k=20,
        )

        cube = Cube()

        for pair in rand_edges:
            a, b = pair[: len(pair) // 2], pair[len(pair) // 2 :]
            cube.scramble_cube(comm_shift(COMMS, edge_buffer, a, b))

        result = cube.solve(max_depth=max_depth)

        return result

    @functools.cache
    def get_corner_pairs(self, corner_buffer: str) -> list[str]:
        corners = self.cube_memo.remove_irrelevant_corner_buffers(
            self.cube_memo.adj_corners.copy(),
            corner_buffer,
        )

        all_corners = [
            i + j
            for i, j in itertools.permutations(corners, 2)
            if i != self.cube_memo.adj_corners[j]
        ]

        return all_corners

    def drill_corner_buffer_cycle_breaks(
        self,
        corner_buffer: str,
        max_depth=19,
    ) -> str:

        all_corners = self.get_corner_pairs(corner_buffer)

        rand_corners = random.sample(
            all_corners,
            k=12,
        )

        cube = Cube()

        for pair in rand_corners:
            a, b = pair[: len(pair) // 2], pair[len(pair) // 2 :]
            cube.scramble_cube(comm_shift(COMMS, corner_buffer, a, b))

        result = cube.solve(max_depth=max_depth)

        return result

    # -------------------------------------------------------------------------
    # Buffer drills
    # -------------------------------------------------------------------------

    def drill_edge_buffer(  # noqa: PLR0912, PLR0915
        self,
        edge_buffer: str,
        exclude_from_memo: set[str] | None = None,
        config: DrillConfig | None = None,
        file_comms: dict | None = None,
    ) -> dict:
        cfg = config or DrillConfig()
        scrams: dict = {}
        total_cases = self.total_cases_per_buffer["".join(sorted(edge_buffer))]
        max_count = (
            total_cases // self.max_cycles_per_buffer["".join(sorted(edge_buffer))]
        )
        exclude_from_memo = set() if exclude_from_memo is None else exclude_from_memo

        edges = self.cube_memo.remove_irrelevant_edge_buffers(
            self.cube_memo.adj_edges.copy(),
            edge_buffer,
        )
        all_edges = {
            i + j
            for i, j in itertools.permutations(edges, 2)
            if i != self.cube_memo.adj_edges[j] and i + j not in exclude_from_memo
        }

        if cfg.drill_set is not None:
            exclude_from_memo = all_edges - cfg.drill_set

        num = (
            1
            if cfg.drill_set is None
            else len(exclude_from_memo)
            // self.max_cycles_per_buffer["".join(sorted(edge_buffer))]
            + 1
        )

        persist = not cfg.random_pairs and not cfg.return_list

        while len(exclude_from_memo) < total_cases or cfg.random_pairs:
            scramble, memo = self.generate_random_edge_memo(
                all_edges,
                edge_buffer,
                exclude_from_memo,
                random_pairs=cfg.random_pairs,
            )

            if not cfg.return_list:
                label = (
                    scramble if cfg.random_pairs else f"{num}/{max_count}: {scramble}"
                )
                self.ui.result("Scramble", label)

                if persist:
                    self._write_drill_cache(edge_buffer, all_edges - exclude_from_memo)

                if input_with_quit() == "return":
                    return scrams

                translated = " ".join(
                    list(
                        convert_letterpairs(
                            memo.split(),
                            direction="loc_to_letter",
                            letter_scheme=self.letter_scheme,
                            piece_type="edges",
                        )
                    )
                )
                self.ui.result("Memo", translated)
                self.ui.blank_line()

            comms: list = []
            for pair, pair_letters in zip(
                memo.split(),
                list(
                    convert_letterpairs(
                        memo.split(),
                        direction="loc_to_letter",
                        letter_scheme=self.letter_scheme,
                        piece_type="edges",
                        return_type="list",
                    )
                ),
                strict=False,
            ):
                exclude_from_memo.add(pair)
                a, b = pair[:2], pair[2:]
                comm = comm_shift(file_comms, edge_buffer, a, b)
                comms.append(comm)
                if not cfg.return_list:
                    self.ui.result(pair_letters, comm if comm else "Not listed")

            scrams[num] = [scramble, memo, comms]
            num += 1

            if (
                cfg.return_list
                and cfg.random_pairs
                and num >= cfg.number_of_scrambles + 1
            ):
                break

            if not cfg.return_list:
                self.ui.separator()
                if input_with_quit() == "return":
                    return scrams

        if cfg.return_list:
            self._save_scrambles_to_file(edge_buffer, scrams)

        self.ui.success("Finished")
        if persist:
            self._clear_drill_cache(edge_buffer)
        return scrams

    def drill_corner_buffer(  # noqa: PLR0912, PLR0915
        self,
        corner_buffer: str,
        exclude_from_memo: set[str] | None = None,
        config: DrillConfig | None = None,
        file_comms: dict | None = None,
    ) -> dict:
        cfg = config or DrillConfig()
        scrams: dict = {}
        total_cases = self.total_cases_per_buffer["".join(sorted(corner_buffer))]
        max_count = (
            total_cases // self.max_cycles_per_buffer["".join(sorted(corner_buffer))]
        )
        exclude_from_memo = set() if exclude_from_memo is None else exclude_from_memo

        corners = self.cube_memo.remove_irrelevant_corner_buffers(
            self.cube_memo.adj_corners.copy(),
            corner_buffer,
        )
        all_corners = {
            i + j
            for i, j in itertools.permutations(corners, 2)
            if i != self.cube_memo.adj_corners[j][0]
            and i != self.cube_memo.adj_corners[j][1]
            and i + j not in exclude_from_memo
        }

        if cfg.drill_set is not None:
            exclude_from_memo = all_corners - cfg.drill_set

        num = (
            1
            if cfg.drill_set is None
            else len(exclude_from_memo)
            // self.max_cycles_per_buffer["".join(sorted(corner_buffer))]
            + 1
        )

        # Only persist progress for a real (non-random, non-export) drill so that
        # saved progress is never clobbered by random or export runs.
        persist = not cfg.random_pairs and not cfg.return_list

        while len(exclude_from_memo) < total_cases or cfg.random_pairs:
            scramble, memo = self.generate_random_corner_memo(
                all_corners,
                corner_buffer,
                exclude_from_memo,
                random_pairs=cfg.random_pairs,
            )

            if not cfg.return_list:
                label = (
                    scramble if cfg.random_pairs else f"{num}/{max_count}: {scramble}"
                )
                self.ui.result("Scramble", label)

                if persist:
                    self._write_drill_cache(
                        corner_buffer, all_corners - exclude_from_memo
                    )

                if input_with_quit() == "return":
                    return scrams

                translated = ", ".join(
                    list(
                        convert_letterpairs(
                            memo.split(),
                            direction="loc_to_letter",
                            letter_scheme=self.letter_scheme,
                            piece_type="corners",
                        )
                    )
                )
                self.ui.result("Memo", translated)
                self.ui.blank_line()

            comms: list = []
            for pair, pair_letters in zip(
                memo.split(),
                list(
                    convert_letterpairs(
                        memo.split(),
                        direction="loc_to_letter",
                        letter_scheme=self.letter_scheme,
                        piece_type="corners",
                        return_type="list",
                    )
                ),
                strict=False,
            ):
                exclude_from_memo.add(pair)
                a, b = pair[:3], pair[3:]
                comm = comm_shift(file_comms, corner_buffer, a, b)
                comms.append(comm)
                if not cfg.return_list:
                    self.ui.result(pair_letters, comm if comm else "Not listed")

            scrams[num] = [scramble, memo, comms]
            num += 1

            if (
                cfg.return_list
                and cfg.random_pairs
                and num >= cfg.number_of_scrambles + 1
            ):
                break

            if not cfg.return_list:
                self.ui.separator()
                if input_with_quit() == "return":
                    return scrams

        if cfg.return_list:
            self._save_scrambles_to_file(corner_buffer, scrams)

        self.ui.success("Finished")
        if persist:
            self._clear_drill_cache(corner_buffer)
        return scrams

    # -------------------------------------------------------------------------
    # Misc drill methods
    # -------------------------------------------------------------------------

    def remove_piece(self, target_list: list[str], piece: str) -> list[str]:
        piece_adj1, piece_adj2 = self.cube_memo.adj_corners[piece]
        target_list.remove(piece)
        target_list.remove(piece_adj1)
        target_list.remove(piece_adj2)
        return target_list

    def get_all_buffer_targets(
        self,
        buffer: str,
        piece_type: str = "corners",
    ) -> set[str]:
        if piece_type == "corners":
            corners = self.cube_memo.remove_irrelevant_corner_buffers(
                self.cube_memo.adj_corners.copy(),
                buffer,
            )
            return {
                i + j
                for i, j in itertools.permutations(corners, 2)
                if i != self.cube_memo.adj_corners[j][0]
                and i != self.cube_memo.adj_corners[j][1]
            }
        if piece_type == "edges":
            edges = self.cube_memo.remove_irrelevant_edge_buffers(
                self.cube_memo.adj_edges,
                buffer,
            )
            return {
                i + j
                for i, j in itertools.permutations(edges, 2)
                if i != self.cube_memo.adj_edges[j]
            }
        msg = 'piece_type must be "corners" or "edges"'
        raise ValueError(msg)

    def drill_ltct(self, args: object) -> None:
        self.ui.warning("Currently not available")

    def drill_ltct_scramble(self) -> None:
        while True:
            while True:
                scramble = get_scramble.get_scramble(requires_parity=True)
                self.cube_memo = Memo(scramble)
                twisted_corners = self.cube_memo.twisted_corners
                twisted_corner_count = self.cube_memo.twisted_corners_count
                corner_memo = self.cube_memo.memo_corners()
                if (
                    twisted_corner_count == 1
                    and "U" in corner_memo.pop()
                    and "U" in next(iter(twisted_corners.values()))
                ):
                    break
            print(scramble, end="")  # noqa: T201 — intentional no-newline for input prompt
            if input_with_quit() == "return":
                return

    # -------------------------------------------------------------------------
    # Comm cancellation
    # -------------------------------------------------------------------------

    def parallel_cancel(
        self,
        pre_move: list[str],
        solution: list[str],
    ) -> tuple[list[str], list]:
        sol = solution.copy()
        pre_move_len = len(pre_move)
        solution = pre_move + solution

        if "" in solution:
            solution.remove("")

        opp = {"U": "D", "D": "U", "F": "B", "B": "F", "L": "R", "R": "L"}

        for i in range(len(solution) - 3):
            if DEBUG:
                self.ui.debug(f"SOLUTION {solution}")

            first_turn = solution[i]
            first_layer = first_turn[0]
            second_layer = solution[i + 1][0]
            third_turn = solution[i + 2]
            third_layer = third_turn[0]

            if first_layer == third_layer and first_layer == opp[second_layer]:
                canceled_cube = Cube(first_turn + " " + third_turn)
                kociemba_solution = canceled_cube.solve(invert=True).split()

                if DEBUG:
                    self.ui.debug(f"k sol {kociemba_solution}")

                if i < pre_move_len:
                    pre_move[i] = " ".join(kociemba_solution)
                if i + 2 < pre_move_len:
                    pre_move[i + 2] = ""
                if i >= pre_move_len:
                    sol[i - pre_move_len] = kociemba_solution
                if i + 2 >= pre_move_len:
                    sol[i + 2 - pre_move_len] = ""

                if DEBUG:
                    self.ui.debug(str(pre_move))
                    self.ui.debug(str(solution))

                if "" in pre_move:
                    pre_move.remove("")
                if "" in sol:
                    sol.remove("")

                return self.parallel_cancel(pre_move, sol)

        return pre_move, sol

    def cancel(self, pre_move: str, solution: str) -> str:
        sol_parts = solution.rstrip("\n").strip().split(" ")[:]
        pre_parts = pre_move.rstrip("\n").strip().split(" ")[:]
        pre_parts, sol_parts = self.parallel_cancel(pre_parts, sol_parts)

        rev_pre = pre_parts[::-1]
        if DEBUG:
            self.ui.debug(f"{sol_parts} || {pre_parts} || {rev_pre}")

        solved = Cube()

        for depth, (pre, s) in enumerate(
            zip(rev_pre.copy(), sol_parts.copy(), strict=False)
        ):
            canceled_cube = Cube(pre + " " + s)

            if DEBUG:
                match = solved == canceled_cube
                self.ui.debug(f"{pre} || {s} Full cancel: {'yep' if match else 'nope'}")

            if not pre or not s:
                break

            if DEBUG:
                self.ui.debug(
                    f"{pre} || {s} Partial cancel: {'yep' if pre[0] == s[0] else 'nope'}"
                )

            if solved == canceled_cube and depth < 1:
                rev_pre.remove(pre)
                sol_parts.remove(s)
                if DEBUG:
                    self.ui.debug(f"{sol_parts} || {rev_pre}")
                return self.cancel(" ".join(rev_pre[::-1]), " ".join(sol_parts))

            if pre[0] == s[0] and depth < 1:
                canceled_cube = Cube(pre + " " + s)
                kociemba_solution = canceled_cube.solve(invert=True).split()
                if DEBUG:
                    self.ui.debug(f"k sol {kociemba_solution}")
                    self.ui.debug(str(rev_pre))
                rev_pre.remove(pre)
                sol_parts.remove(s)
                sol_parts = kociemba_solution + sol_parts
                return self.cancel(" ".join(rev_pre[::-1]), " ".join(sol_parts))
            break

        if DEBUG:
            self.ui.debug(
                f"Returning {' '.join(rev_pre[::-1])} || {' '.join(sol_parts)}"
            )
        return " ".join(rev_pre[::-1]) + " " + " ".join(sol_parts).strip()

    # -------------------------------------------------------------------------
    # Twist drills
    # -------------------------------------------------------------------------

    @staticmethod
    def _get_twists() -> dict[str, dict[str, str]]:
        return {
            "CW": {
                "UBL": "R U R D R' D' R D R' U' R D' R' D R D' R2",
                "UBR": "R D R' D' R D R' U' R D' R' D R D' R' U",
                "UFL": "U' R' D R D' R' D R U R' D' R D R' D' R",
                "DFL": "U R U' R' D R U R' U' R U R' D' R U' R'",
                "DFR": "D' U' R' D R U R' D' R D R' D' R U' R' D R U",
                "DBR": "U R U' R' D' R U R' U' R U R' D R U' R'",
                "DBL": "D' R D R' U' R D' R' D R D' R' U R D R'",
            },
            "CCW": {
                "UBL": "R2 D R' D' R D R' U R D' R' D R D' R' U' R'",
                "UBR": "U' R D R' D' R D R' U R D' R' D R D' R'",
                "UFL": "R' D R D' R' D R U' R' D' R D R' D' R U",
                "DFL": "R U R' D R U' R' U R U' R' D' R U R' U'",
                "DFR": "U' R' D' R U R' D R D' R' D R U' R' D' R U D",
                "DBR": "R U R' D' R U' R' U R U' R' D R U R' U'",
                "DBL": "R D' R' U' R D R' D' R D R' U R D' R' D",
            },
        }

    def drill_twists(self, mode: str) -> None:
        """2f: floating 2-twist, 3: 3-twist, or 3f: floating 3-twist."""
        twists = self._get_twists()
        if mode == "3":
            cw = list(itertools.combinations(twists["CW"].values(), r=2))
            ccw = list(itertools.combinations(twists["CCW"].values(), r=2))
            algs = [a + " " + b for a, b in cw + ccw]
        elif mode == "3f":
            cw = list(itertools.combinations(twists["CW"].values(), r=3))
            ccw = list(itertools.combinations(twists["CCW"].values(), r=3))
            algs = [a + " " + b + " " + c for a, b, c in cw + ccw]
        elif mode in {"2f", "2"}:
            cw_twists = list(twists["CW"].values())
            ccw_twists = list(twists["CCW"].values())
            algs = [
                cw + " " + ccw
                for cw, ccw in itertools.product(cw_twists, ccw_twists)
                if not Cube(cw + " " + ccw).is_solved()
            ]
            algs.extend(itertools.chain(cw_twists, ccw_twists))
        else:
            self.ui.warning("Twist pattern not recognized")
            return

        self.drill_algs(algs)

    def drill_algs(self, algs: list[str]) -> None:
        algs_help_num = 0
        algs_help: list[str] = []
        last_solution: str | None = None
        no_repeat = True
        num = 1
        len_algs = len(algs)

        while algs:
            if DEBUG:
                self.ui.debug("getting random alg...")

            # NOTE: was `random.choice(algs.reverse())` — list.reverse() returns
            # None, which is a bug. Fixed to random.choice(algs).
            alg = a = random.choice(algs)
            post_move = self.gen_premove()

            if DEBUG:
                self.ui.debug(str(post_move))

            alg_with_post_move = alg + " " + post_move
            cube = Cube(alg_with_post_move)

            if DEBUG:
                self.ui.debug("kociemba solving...")

            k_sol = cube.solve(max_depth=16)

            if DEBUG:
                self.ui.debug(f"// {post_move} || {k_sol}")
                self.ui.debug(f"SETUP: {post_move} || {alg_with_post_move}")
                self.ui.debug("canceling")

            solution = self.cancel(post_move, k_sol)

            if len(solution.split()) > 25:
                if DEBUG:
                    self.ui.debug(f"Long solution ({len(solution.split())} moves):")
                continue

            if no_repeat:
                algs.remove(alg)

            if DEBUG:
                self.ui.debug("at input...")

            if last_solution != solution:
                self.ui.result(f"Num {num}/{len_algs}", solution)
                num += 1
                last_solution = solution
                response = input_with_quit()
                if response == "return":
                    return
                if response.startswith("a"):
                    self.ui.result("Alg", a)
                    algs_help_num += 1
                    algs_help.append(a)

        self.ui.result("Help used", f"{algs_help_num} — {algs_help}")

    def gen_premove(
        self,
        min_len: int = 1,
        max_len: int = 3,
        requires_parity: bool = False,
    ) -> str:
        if max_len < 1:
            msg = "max_len must be greater than 0"
            raise ValueError(msg)
        if min_len > max_len:
            msg = "min_len cannot be greater than max_len"
            raise ValueError(msg)

        faces = ["U", "L", "F", "R", "B", "D"]
        directions = ["", "'", "2"]
        opp = {"U": "D", "D": "U", "F": "B", "B": "F", "L": "R", "R": "L"}

        scram_len = random.randint(min_len, max_len)
        turn = random.choice(faces)
        scramble = [turn + random.choice(directions)]
        turns = [turn]

        for turn_num in range(1, scram_len):
            direction = random.choice(directions)
            last_turn = turns[turn_num - 1]
            while turn == last_turn or (
                opp[turn] == last_turn and turns[turn_num - 2] == opp[last_turn]
            ):
                turn = random.choice(faces)
            scramble.append(turn + direction)
            turns.append(turn)

        joined_scramble = " ".join(scramble)
        has_parity = (len(scramble) - joined_scramble.count("2")) % 2 == 1

        if not requires_parity:
            return joined_scramble
        if has_parity:
            return joined_scramble
        return self.gen_premove(
            min_len=min_len,
            max_len=max_len,
            requires_parity=requires_parity,
        )

    # -------------------------------------------------------------------------
    # Float / cycle-break drills
    # -------------------------------------------------------------------------

    def cycle_break_float(
        self,
        buffer: str,
        buffer_order: list[str] | None = None,
    ) -> None:
        """Syntax: cbuff <buffer>
        Desc: scrambles with flips/twists and cycle breaks for all buffers
        Aliases: m
        """
        if len(buffer) == 2:  # noqa: PLR2004
            self.cycle_break_floats_edges(buffer, buffer_order=buffer_order)
        else:
            self.cycle_break_floats_corners(buffer, buffer_order=buffer_order)

    def cycle_break_floats_edges(
        self,
        buffer: str,
        buffer_order: list[str] | None = None,
    ) -> None:
        """Syntax: cbuff <edge buffer>
        Desc: scrambles with flips and cycle breaks for all edge buffers
        """
        allow_other_floats = False

        while True:
            drill = Drill(ui=self.ui, buffer_order=buffer_order)
            scram = drill.drill_edge_buffer_cycle_breaks(buffer)
            cube = Cube(scram, can_parity_swap=False)

            if buffer in cube.solved_edges or len(cube.flipped_edges) >= 4:  # noqa: PLR2004
                continue

            cube_trace = cube.get_dlin_trace()
            flipped_count = 0
            for edge in cube_trace["edge"]:
                flipped_count += edge["orientation"] and edge["type"] == "misoriented"
                if (
                    edge["type"] == "cycle"
                    and edge["orientation"] == 0
                    and edge["parity"] == 0
                    and (edge["buffer"] == buffer or not allow_other_floats)
                ):
                    cycle_breaks = False
                    break
            else:
                cycle_breaks = True

            if flipped_count > 1:
                continue

            if cycle_breaks:
                self.ui.info(scram)
                if input_with_quit() == "return":
                    return

    def cycle_break_floats_corners(
        self,
        buffer: str,
        buffer_order: list[str] | None = None,
    ) -> None:
        allow_other_floats = False

        while True:
            drill = Drill(ui=self.ui, buffer_order=buffer_order)

            scram = drill.drill_corner_buffer_cycle_breaks(buffer, max_depth=24)

            cube = Cube(
                scram,
                can_parity_swap=False,
                parity_swap_edges=self.settings.parity_swap_edges,
            )

            if buffer in cube.solved_corners or len(cube.twisted_corners) > 3:
                continue

            cube_trace = cube.get_dlin_trace()

            for corner in cube_trace["corner"]:
                if (
                    corner["type"] == "cycle"
                    and corner["orientation"] == 0
                    and corner["parity"] == 0
                    and (corner["buffer"] == buffer or not allow_other_floats)
                ):
                    cycle_breaks = False
                    break
            else:
                cycle_breaks = True

            if cycle_breaks:
                self.ui.info(scram)
                if input_with_quit() == "return":
                    return

    def drill_cycle_break_corners(
        self,
        buffer: str,
        sticker_to_drill: str,
    ) -> None:
        while True:
            scramble = get_scramble.get_scramble()
            trace = self.get_dlin_trace(scramble)["corner"]
            buffer_cycle = None
            for corner in trace:
                if corner["buffer"] == buffer:
                    buffer_cycle = corner
                    break

            if buffer_cycle is None:
                continue

            if (
                buffer_cycle["targets"]
                and buffer_cycle["targets"][-1] == sticker_to_drill
                and len(buffer_cycle["targets"]) < 6  # noqa: PLR2004
                and buffer_cycle["parity"] == 1
            ):
                self.ui.info(scramble)
                if input_with_quit("Press q to exit:\n") == "return":
                    return

    def drill_two_flips(self) -> None:
        self.ui.warning("Currently not available")

    MemoFn = Callable[[str, LetterScheme | None, str | None], list[str]]

    @staticmethod
    def _drillable(algs, letter_to_loc, buffer_slot):
        ok = set()
        for alg in algs:
            if len(alg) != 2:
                continue
            a, b = alg
            if a not in letter_to_loc or b not in letter_to_loc:
                continue
            sa, sb = letter_to_loc[a][0], letter_to_loc[b][0]
            if sa != sb and buffer_slot not in (sa, sb):
                ok.add(alg)
        return ok

    @staticmethod
    def _memo_pairs(memo):
        return [memo[i : i + 2] for i in range(0, len(memo) - 1, 2)]

    def _find_drill_scramble_both(self, remaining_corners, remaining_edges, scheme):
        edge_target = (
            min(self._compute_cycle_count(len(remaining_edges)), self._MAX_EDGE_PAIRS)
            if remaining_edges
            else 0
        )
        corner_target = (
            min(
                self._compute_cycle_count(len(remaining_corners)),
                self._MAX_CORNER_PAIRS,
            )
            if remaining_corners
            else 0
        )

        edge_pool = [(a[0], a[1]) for a in remaining_edges]
        corner_pool = [(a[0], a[1]) for a in remaining_corners]

        while True:
            e_pairs, _ = select_disjoint_letter_pairs(
                edge_pool,
                scheme["edge_letter_to_loc"],
                scheme["edge_buffer"],
                edge_target,
            )
            c_pairs, _ = select_disjoint_letter_pairs(
                corner_pool,
                scheme["corner_letter_to_loc"],
                scheme["corner_buffer"],
                corner_target,
            )
            try:
                facelets, *_, algorithm = generate_scramble(
                    e_pairs, c_pairs, scheme=scheme, verbose=False
                )
                break
            except RuntimeError:
                if edge_target > 1:
                    edge_target -= 1
                elif corner_target > 1:
                    corner_target -= 1
                else:
                    raise

        edge_memo = self._memo_pairs(buffer_cycle_memo(facelets, "edge", scheme))
        corner_memo = self._memo_pairs(buffer_cycle_memo(facelets, "corner", scheme))
        edges_to_drill = remaining_edges.intersection(edge_memo)
        corners_to_drill = remaining_corners.intersection(corner_memo)
        return algorithm, corner_memo, edge_memo, corners_to_drill, edges_to_drill

    def _format_algs_used(
        self,
        memo: list[str],
        all_algs: set[str],
        remaining_algs: set[str],
        letter_scheme: LetterScheme | None,
    ) -> str:
        """Quote algs that were already drilled, leave still-remaining ones bare."""
        used = list(
            convert_letterpairs(
                [c for c in memo if c in all_algs],
                "loc_to_letter",
                letter_scheme,
                return_type="list",
            )
        )
        remaining_ls = list(
            convert_letterpairs(
                remaining_algs,
                "loc_to_letter",
                letter_scheme,
                return_type="list",
            )
        )
        return ", ".join(f"'{a}'" if a not in remaining_ls else a for a in used)

    def _run_sticker_drill_loop_both(
        self,
        corner_algs_to_drill: set[str],
        edge_algs_to_drill: set[str],
        letter_scheme: LetterScheme | None,
        corner_buffer: str | None,
        edge_buffer: str | None,
        scheme: dict,
        use_pseudoswap: bool = True,
    ) -> None:
        self.ui.info("Running...")

        all_corner_algs = corner_algs_to_drill.copy()
        all_edge_algs = edge_algs_to_drill.copy()
        corner_starting_count = len(corner_algs_to_drill)
        edge_starting_count = len(edge_algs_to_drill)
        remaining_corners = corner_algs_to_drill.copy()
        remaining_edges = edge_algs_to_drill.copy()

        number = 0
        memo_times: list[float] = []

        while remaining_corners or remaining_edges:
            round_start = time.perf_counter()

            rounds_left = max(
                min_rounds(remaining_corners, [corner_buffer] if corner_buffer else ()),
                min_rounds(remaining_edges, [edge_buffer] if edge_buffer else ()),
            )
            total = number + rounds_left

            scramble, corner_memo, edge_memo, corners_to_drill, edges_to_drill = (
                self._find_drill_scramble_both(
                    remaining_corners, remaining_edges, scheme
                )
            )

            memo_times.append(time.perf_counter() - round_start)
            number += 1

            # ... everything from `head = f"{number}/{total}: "` down is unchanged

            head = f"{number}/{total}: "
            self.ui.result(
                "Scramble",
                f"{head}{scramble}",
                wrap=True,
                wrap_indent=len(head),
            )

            if input_with_quit("Press q to exit:\n") == "return":
                return

            print(
                "MEMO: EDGES",
                edge_memo,
                "CORNERS",
                corner_memo,
            )

            if edges_to_drill:
                self.ui.result(
                    f"Edge algs used ({edge_starting_count - len(remaining_edges) + len(edges_to_drill)}/{edge_starting_count})",
                    self._format_algs_used(
                        edge_memo, all_edge_algs, remaining_edges, letter_scheme
                    ),
                )

            if corners_to_drill:
                self.ui.result(
                    f"Corner algs used ({corner_starting_count - len(remaining_corners) + len(corners_to_drill)}/{corner_starting_count})",
                    self._format_algs_used(
                        corner_memo, all_corner_algs, remaining_corners, letter_scheme
                    ),
                )

            response = input_with_quit("Enter 'r' to repeat letter pairs: ")
            if response == "return":
                return
            if response == "r":
                # len_remaining += len(corners_to_drill) + len(edges_to_drill)
                self.ui.blank_line()
                continue

            remaining_corners -= corners_to_drill
            remaining_edges -= edges_to_drill
            self.ui.blank_line()

        if memo_times:
            avg = sum(memo_times) / len(memo_times)
            self.ui.result(
                "Memo",
                f"Avg: {avg:.3f}s, "
                f"Min: {min(memo_times):.3f}s, "
                f"Max: {max(memo_times):.3f}s",
            )

    # -------------------------------------------------------------------------
    # Letter-pair drills
    # -------------------------------------------------------------------------

    def _pair_pool(self, piece_type: str, buffer: str) -> dict[str, frozenset[str]]:
        """Letters usable in pairs, mapped to the physical piece each sits on.

        Pulled from the active letter scheme, so custom schemes just work.
        Every letter on the buffer piece is excluded entirely.
        """
        ls = self.letter_scheme
        memo = Memo(ls=ls)

        if piece_type == "corners":
            letters, adj = list(ls.get_corners()), memo.adj_corners
        elif piece_type == "edges":
            letters, adj = list(ls.get_edges()), memo.adj_edges
        else:
            msg = 'piece_type must be "corners" or "edges"'
            raise ValueError(msg)

        buffer_piece = _piece_key(ls[buffer], adj)
        piece_of = {ltr: _piece_key(ltr, adj) for ltr in letters}
        return {ltr: piece for ltr, piece in piece_of.items() if piece != buffer_piece}

    @staticmethod
    def _valid_pairs(piece_of: dict[str, frozenset[str]]) -> list[str]:
        """Every ordered pair of letters on two different pieces (no AA, no BN)."""
        return [
            a + b
            for a, piece_a in piece_of.items()
            for b, piece_b in piece_of.items()
            if piece_a != piece_b
        ]

    @staticmethod
    def _new_pair_session(pairs: list[str], total_drilled: int = 0) -> dict:
        """Fresh shuffled deck. `done` resets per cycle, `total_drilled` does not."""
        deck = pairs.copy()
        random.shuffle(deck)
        return {
            "queue": deck[1:],
            "current": deck[0],
            "done": [],
            "total_drilled": total_drilled,
        }

    @staticmethod
    def _pair_state_matches(state: object, valid: set[str]) -> bool:
        """A saved session is only reusable if it covers exactly today's deck."""
        try:
            seen = {*state["queue"], *state["done"], state["current"]}  # type: ignore[index]
            state["total_drilled"]  # type: ignore[index]
        except KeyError, TypeError:
            return False
        return seen == valid

    @staticmethod
    def _read_pair_cache() -> dict:
        try:
            return json.loads(_PAIR_CACHE.read_text(encoding="utf-8"))
        except OSError, json.JSONDecodeError:
            return {}

    def _write_pair_state(self, key: str, state: dict) -> None:
        data = self._read_pair_cache()
        data[key] = state
        _PAIR_CACHE.parent.mkdir(parents=True, exist_ok=True)
        _PAIR_CACHE.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def drill_letter_pairs(  # noqa: PLR0912
        self,
        piece_type: str,
        buffer: str | None = None,
    ) -> None:
        """Drill every valid letter pair exactly once per shuffled cycle.

        Builds the full deck of ordered pairs (no doubles, no two letters on
        the same piece, nothing on the buffer piece), shuffles it, and walks
        through it so pairs never cluster or repeat within a cycle. Progress is
        saved per piece type and buffer, so it survives restarts.

        Controls: Enter = done, s = stats, q = quit (progress saved).
        """
        if buffer is None:
            key_name = "corner_buffer" if piece_type == "corners" else "edge_buffer"
            buffer = self.settings.buffers[key_name]

        try:
            piece_of = self._pair_pool(piece_type, buffer)
        except KeyError:
            self.ui.warning(f"Buffer {buffer} is not in the current letter scheme")
            return

        pairs = self._valid_pairs(piece_of)
        if not pairs:
            self.ui.warning("No valid pairs to drill")
            return

        valid = set(pairs)
        cycle_size = len(pairs)
        cache_key = f"{piece_type}:{buffer}"
        saved = self._read_pair_cache().get(cache_key)

        state: dict | None = None
        if saved is not None and not self._pair_state_matches(saved, valid):
            self.ui.info(
                "Saved session doesn't match this letter scheme, starting fresh"
            )
        elif saved is not None:
            self.ui.info(
                f"Previous session found: {len(saved['done'])} pair(s) done this "
                f"cycle ({saved['total_drilled']} total)."
            )
            if saved["done"]:
                self.ui.info(f"Done so far: {' '.join(saved['done'])}")
            choice = input_with_quit("[R]esume or [N]ew session? [R/n]: ")
            if choice == "return":
                return
            if choice.strip().lower().startswith("n"):
                state = self._new_pair_session(pairs, saved["total_drilled"])
            else:
                state = saved

        if state is None:
            state = self._new_pair_session(pairs)
        self._write_pair_state(cache_key, state)

        self.ui.info(
            f"Drilling {cycle_size} {piece_type} pairs (buffer {buffer}). "
            "Enter: next, s: stats, q: quit"
        )
        current = state["current"]
        print(f"{_BOLD}{_WHITE}{current}{_RESET}")  # noqa: T201

        while True:
            try:
                cmd = input().strip().lower()
            except EOFError, KeyboardInterrupt:
                self._write_pair_state(cache_key, state)
                self.ui.info("\nProgress saved. Bye!")
                return

            if cmd == "q":
                self._write_pair_state(cache_key, state)
                self.ui.info("Progress saved. Bye!")
                return

            if cmd == "s":
                self.ui.info(
                    f"This cycle: {len(state['done'])}/{cycle_size}   "
                    f"Total drilled: {state['total_drilled']}"
                )
                continue

            state["done"].append(current)
            state["total_drilled"] += 1

            if state["queue"]:
                current = state["queue"].pop(0)
            else:
                self.ui.info("Cycle complete! Reshuffling a fresh deck...")
                fresh = self._new_pair_session(pairs, state["total_drilled"])
                state["queue"] = fresh["queue"]
                state["done"] = []
                current = fresh["current"]

            state["current"] = current
            self._write_pair_state(cache_key, state)
            print(f"{_BOLD}{_WHITE}{current}{_RESET}")  # noqa: T201

    def drill_combined_states(
        self,
        edge_algs=None,
        target_edge_buffer="UF",
        required_edge_pair_count=3,
        corner_algs=None,
        target_corner_buffer="UFR",
        required_corner_pair_count=2,
        use_weakswap=False,
    ):

        if edge_algs is None:
            print("EDGE algs is NONE")
            edge_algs = []

        if corner_algs is None:
            print("CORNER algs is NONE")
            corner_algs = []

        # generate random edge pairs
        categorized_edge_cycles = get_categorized_cycles(edge_algs, "edge")
        # -------------

        # NOTE: we first decide "main" cycle then randomly pick the rest
        # This won't work for when we start doing it for floating tho
        # We will need to start using the buffer order to keep prebuffers normalized
        # get cycles

        categorized_corner_cycles = get_categorized_cycles(corner_algs, "corner")

        self.ui.info("Running...")

        all_corner_algs = corner_algs.copy()
        all_edge_algs = edge_algs.copy()
        corner_starting_count = len(corner_algs)
        edge_starting_count = len(edge_algs)
        remaining_corners = corner_algs.copy()
        remaining_edges = edge_algs.copy()

        number = 0
        memo_times: list[float] = []

        while remaining_corners or remaining_edges:
            # ---- THIS IS WHERE WE PUT THE NEW CODE
            # TODO: remove used pairs from categorized_cycles

            edge_cycles = select_cycles(
                categorized_edge_cycles, required_edge_pair_count
            )
            edge_cycle_letters = " ".join(
                convert_letterpairs(
                    [a + b for a, b in edge_cycles],
                    direction="loc_to_letter",
                    letter_scheme=LetterScheme(),
                    return_type="list",
                )
            )
            self.ui.result("Edge cycles names", edge_cycle_letters)

            corner_cycles = select_cycles(
                categorized_corner_cycles, required_corner_pair_count
            )

            corner_cycle_letters = " ".join(
                convert_letterpairs(
                    [a + b for a, b in corner_cycles],
                    direction="loc_to_letter",
                    letter_scheme=LetterScheme(),
                    return_type="list",
                )
            )
            self.ui.result("Corner cycles names", corner_cycle_letters)
            # TODO: removed used pairs from categorized_cycles

            scramble = get_scramble_with_target_states(
                edge_cycles=edge_cycles,
                target_edge_buffer=target_edge_buffer,
                corner_cycles=corner_cycles,
                target_corner_buffer=target_corner_buffer,
                weakswap=use_weakswap,
            )

            number += 1

            head = ""
            self.ui.result(
                "Scramble",
                f"{head}{scramble}",
                wrap=True,
                wrap_indent=len(head),
            )

            if input_with_quit("Press q to exit:\n") == "return":
                return

            # print(
            #     "MEMO: EDGES",
            #     edge_memo,
            #     "CORNERS",
            #     corner_memo,
            # )
            #
            # if edges_to_drill:
            #     self.ui.result(
            #         f"Edge algs used ({edge_starting_count - len(remaining_edges) + len(edges_to_drill)}/{edge_starting_count})",
            #         self._format_algs_used(
            #             edge_memo, all_edge_algs, remaining_edges, letter_scheme
            #         ),
            #     )
            #
            # if corners_to_drill:
            #     self.ui.result(
            #         f"Corner algs used ({corner_starting_count - len(remaining_corners) + len(corners_to_drill)}/{corner_starting_count})",
            #         self._format_algs_used(
            #             corner_memo, all_corner_algs, remaining_corners, letter_scheme
            #         ),
            #     )

            response = input_with_quit("Enter 'r' to repeat letter pairs: ")
            if response == "return":
                return
            if response == "r":
                # len_remaining += len(corners_to_drill) + len(edges_to_drill)
                self.ui.blank_line()
                continue

            # remaining_corners -= corners_to_drill
            # remaining_edges -= edges_to_drill
            self.ui.blank_line()

        if memo_times:
            avg = sum(memo_times) / len(memo_times)
            self.ui.result(
                "Memo",
                f"Avg: {avg:.3f}s, "
                f"Min: {min(memo_times):.3f}s, "
                f"Max: {max(memo_times):.3f}s",
            )


# TODO: put this somewhere better


if __name__ == "__main__":
    """
    ui = CLIInterface()
    drill = Drill(ui=ui)
    ui.info(drill.drill_edge_buffer_cycle_breaks("UB"))


    """

    generate_combined_scramble("R2", "U2")
    generate_combined_scramble("R'", "U2")
    generate_combined_scramble("R2", "U'")
    generate_combined_scramble("R'", "U'")


from contextlib import contextmanager
from time import perf_counter


class Profiler:
    def __init__(self):
        self.times = defaultdict(float)
        self.calls = defaultdict(int)

    @contextmanager
    def measure(self, name):
        start = perf_counter()
        try:
            yield
        finally:
            self.times[name] += perf_counter() - start
            self.calls[name] += 1

    def print(self):
        total = sum(self.times.values())

        print(f"\n{'Operation':<35} {'Calls':>10} {'Total':>12} {'Avg':>12}")
        print("-" * 72)

        for name, elapsed in sorted(
            self.times.items(),
            key=lambda x: x[1],
            reverse=True,
        ):
            calls = self.calls[name]
            print(
                f"{name:<35} "
                f"{calls:>10,} "
                f"{elapsed:>10.4f}s "
                f"{elapsed / calls * 1000:>10.4f}ms"
            )

        print("-" * 72)
        print(f"{'Total measured time':<35} {total:>10.4f}s")
