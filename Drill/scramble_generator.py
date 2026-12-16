import json
import random
from collections import defaultdict
from enum import IntEnum
from math import exp
from pathlib import Path
from typing import Literal, NamedTuple

import kociemba
from dlin.tracer import rotate_to_buffer
from Letterscheme.letterscheme import (
    LetterScheme,
    sort_face_precedence,
)
from Settings.settings import Settings
from Ui.interface import CLIInterface

from .cube_string import solve_state

ui = CLIInterface()
settings = Settings(ui)


# what other thing would be good to use like Pair or the Enum
# like for cycles or for corner ori perhaps


type PieceType = Literal["edge", "corner"]


class Pair(NamedTuple):
    first: str
    second: str


class CubeEdges(IntEnum):
    UB = BU = 0
    UR = RU = 1
    UF = FU = 2
    UL = LU = 3
    DF = FD = 4
    DR = RD = 5
    DB = BD = 6
    DL = LD = 7
    FR = RF = 8
    FL = LF = 9
    BL = LB = 10
    BR = RB = 11


class CubeCorners(IntEnum):
    UBL = BUL = LUB = 0
    UBR = RUB = BUR = 1
    UFR = FUR = RUF = 2
    UFL = LUF = FUL = 3
    DFL = FDL = LDF = 4
    DFR = RDF = FDR = 5
    DBR = BDR = RDB = 6
    DBL = LDB = BDL = 7


CORNER_FACELET_ORDER = {
    "UBL": -1,
    "UBR": 1,
    "UFR": -1,
    "UFL": 1,
    "DFL": -1,
    "DFR": 1,
    "DBR": -1,
    "DBL": 1,
}


CORNER_ORI = {
    "UBL": 0,
    "UBR": 0,
    "UFR": 0,
    "UFL": 0,
    "LUB": 1,
    "LUF": 2,
    "LDF": 1,
    "LDB": 2,
    "FUL": 1,
    "FUR": 2,
    "FDR": 1,
    "FDL": 2,
    "RUF": 1,
    "RUB": 2,
    "RDB": 1,
    "RDF": 2,
    "BUR": 1,
    "BUL": 2,
    "BDL": 1,
    "BDR": 2,
    "DFL": 0,
    "DFR": 0,
    "DBR": 0,
    "DBL": 0,
}


def select_cycles(
    categorize_cycles: dict[Pair, list[Pair]],
    max_cycle_len: int = 3,
) -> list[Pair]:
    keys = list(categorize_cycles.keys())
    random.shuffle(keys)

    used = set()
    cycles = []
    for a, b in keys:
        if len(cycles) >= max_cycle_len:
            break
        if a not in used and b not in used:
            cycles.append(random.choice(categorize_cycles[Pair(a, b)]))
            used.add(a)
            used.add(b)

    return cycles


def is_edge_ori(pair: str) -> bool:
    return pair[0] in "UD" or pair[0] in "FB" and pair[1] not in "UD"


def is_corner_ori(pair: str) -> bool:
    return pair[0] in "UD"


def sample_first_cycle_length(
    num_cubies: int,
    required_pair_count: int,
    rng=random,
) -> int:
    """
    Sample a cycle length (excluding the buffer) from a bell curve over
    [0, num_cubies - 1], truncated to lengths >= 2 * required_pair_count.
    """
    low = 2 * required_pair_count
    high = num_cubies - 1

    if num_cubies < 2 or required_pair_count < 0 or low > high:
        raise ValueError("Invalid num_cubies / required_pair_count")

    mean = high / 2
    std_dev = high / 4

    lengths = range(low, high + 1)
    weights = [exp(-0.5 * ((n - mean) / std_dev) ** 2) for n in lengths]
    return rng.choices(lengths, weights)[0]


def get_random_layout(pieces, cur_ori_parity, cur_perm_parity, sides):
    pieces = list(pieces)
    n = len(pieces)

    cubies = pieces[:]
    parity = 0
    for i in range(n - 1, 0, -1):
        j = random.randint(0, i)
        if i != j:
            cubies[i], cubies[j] = cubies[j], cubies[i]
            parity ^= 1

    if (cur_perm_parity + parity) % 2:
        cubies[0], cubies[1] = cubies[1], cubies[0]

    orientations = [random.randrange(sides) for _ in range(n - 1)]
    orientations.append((-cur_ori_parity - sum(orientations)) % sides)

    return dict(zip(pieces, zip(cubies, orientations)))


def maybe_reverse(p):
    return p[::-1] if random.random() < 0.5 else p


def gen_rand_pairs(avail_pieces):
    algs = set()

    for _ in range(1000):
        a, b = random.choice(avail_pieces), random.choice(avail_pieces)
        if a != b:
            algs.add((maybe_reverse(a), maybe_reverse(b)))

    return list(algs)


def maybe_rotate_corner(p: str) -> str:
    a = list(p)
    random.shuffle(a)
    return sort_face_precedence("".join(a))


def gen_rand_pairs_corners(avail_pieces):
    algs = set()

    for _ in range(1000):
        a, b = random.choice(avail_pieces), random.choice(avail_pieces)
        if a != b:
            algs.add((maybe_rotate_corner(a), maybe_rotate_corner(b)))

    return list(algs)


def get_edge_placeholder(remaining_edge_slots: set[str]) -> str:
    sticker = random.choice(tuple(remaining_edge_slots))
    remaining_edge_slots.discard(sticker)
    return sticker[:: random.choice((-1, 1))]


def get_corner_placeholder(remaining_corner_slots: set[str]) -> str:
    sticker = random.choice(tuple(remaining_corner_slots))
    remaining_corner_slots.discard(sticker)
    return maybe_rotate_corner(sticker)


def get_categorized_cycles(
    algs: list[Pair], piece_type: PieceType = "edge"
) -> defaultdict[Pair, list[Pair]]:
    categorized_cycles: defaultdict[Pair, list[Pair]] = defaultdict(list)
    buff = settings.dlin_buffers[piece_type]
    buffer_weight = {buf: i for i, buf in enumerate(buff)}

    for a, b in algs:
        ra, rb = rotate_to_buffer(a, buff), rotate_to_buffer(b, buff)
        x, y = sorted([ra, rb], key=lambda k: buffer_weight[k])
        categorized_cycles[Pair(x, y)].append(Pair(a, b))

    return categorized_cycles


def get_target_edge_state(
    target_edge_buffer, edge_cycles, parity, weakswap=False
) -> tuple[list[int], list[int]]:
    edge_ori = [0] * 12
    edge_perm = list(range(12))

    buffer_order = settings.dlin_buffers["edge"]  # don't want UF cycles from UL
    # all buffers after cur buffer without used targets

    remaining_slots = set(
        buffer_order[buffer_order.index(target_edge_buffer) + 1 :]
    ) - {rotate_to_buffer(p, buffer_order) for p in [*pair for pair in edge_cycles]}

    first_cycle_len = sample_first_cycle_length(12, len(edge_cycles))

    if weakswap:
        # only cap by how many pieces exist, the swap below absorbs the parity
        first_cycle_len = min(
            first_cycle_len, len(remaining_slots) + 2 * len(edge_cycles)
        )
    elif not parity:
        first_cycle_len = min(10, first_cycle_len)
    elif first_cycle_len == 11:
        first_cycle_len = 10

    placeholder_count = first_cycle_len // 2 - len(edge_cycles)
    combined_cycles = edge_cycles + [(None, None)] * placeholder_count
    random.shuffle(combined_cycles)

    parity_target = [None] * (first_cycle_len % 2)
    combined_cycles_flat = [
        *[*pair for pair in combined_cycles],
        *parity_target,
        target_edge_buffer,
    ]

    # NOTE: -------------------- PHASE 1 -----------------------
    last_loc = cur_loc = target_edge_buffer
    for sticker in combined_cycles_flat:
        if sticker is None:
            sticker: str = get_edge_placeholder(remaining_slots)

        edge_perm[i := CubeEdges[cur_loc].value] = CubeEdges[sticker].value
        # Get ori for edge after it gets placed (0 is oriented)
        edge_ori[i] = is_edge_ori(cur_loc) != is_edge_ori(sticker)

        last_loc = cur_loc
        cur_loc = sticker

    # Misorient buffer at the end of first the cycle?
    if remaining_slots:  # nothing to absorb the flip otherwise
        edge_ori[CubeEdges[last_loc].value] ^= random.getrandbits(1)

    # NOTE: -------------------- PHASE 2 -----------------------
    if not weakswap:
        swap = parity  # pseudoswap only when there's parity
    elif len(remaining_slots) >= 2:
        swap = random.getrandbits(1)  # weakswap: 50/50
    else:
        swap = (parity - first_cycle_len) % 2  # layout can't fix parity, so force it

    # layout parity is whatever makes the total edge parity equal `parity`
    layout_parity = (parity - first_cycle_len - swap) % 2

    UR = rotate_to_buffer("UR", buffer_order)
    edge_layout = get_random_layout(
        sorted(
            remaining_slots, key=lambda s: s == UR
        ),  # UR last, so the parity fix-up skips it
        sum(edge_ori) % 2,
        layout_parity,
        2,
    )

    for loc, (sticker, ori) in edge_layout.items():
        edge_perm[i := CubeEdges[loc].value] = CubeEdges[sticker].value
        edge_ori[i] = ori

    if swap:
        UF_val = CubeEdges["UF"].value
        UR_val = CubeEdges["UR"].value

        i, j = edge_perm.index(UF_val), edge_perm.index(UR_val)
        edge_perm[i] = UR_val
        edge_perm[j] = UF_val

    return edge_ori, edge_perm


def get_target_corner_state(
    target_corner_buffer, corner_cycles, parity
) -> tuple[list[int], list[int]]:
    corner_ori = [0] * 8
    corner_perm = list(range(8))

    first_cycle_len = sample_first_cycle_length(8, len(corner_cycles))

    if not parity:
        first_cycle_len = min(6, first_cycle_len)
    elif parity and first_cycle_len == 6:
        first_cycle_len = 7

    placeholder_count = first_cycle_len // 2 - len(corner_cycles)
    combined_cycles = corner_cycles + [(None, None)] * placeholder_count
    random.shuffle(combined_cycles)

    parity_target = [None] * (first_cycle_len % 2)
    combined_cycles_flat = [
        *[*pair for pair in combined_cycles],
        *parity_target,
        target_corner_buffer,
    ]

    buffer_order = settings.dlin_buffers["corner"]  # don't want UFR cycles from UFL
    # all buffers after cur buffer without used targets
    remaining_slots = set(
        buffer_order[buffer_order.index(target_corner_buffer) + 1 :]
    ) - {rotate_to_buffer(p, buffer_order) for p in [*pair for pair in corner_cycles]}

    # NOTE: -------------------- PHASE 1 -----------------------
    last_loc = cur_loc = target_corner_buffer
    for sticker in combined_cycles_flat:
        if sticker is None:
            sticker: str = get_corner_placeholder(remaining_slots)

        corner_perm[i := CubeCorners[cur_loc].value] = CubeCorners[sticker].value
        # Get ori for corner after it gets placed (0 is oriented)
        corner_ori[i] = (CORNER_ORI[sticker] - CORNER_ORI[cur_loc]) % 3

        last_loc = cur_loc
        cur_loc = sticker

    # Misorient buffer at the end of first the cycle?
    if remaining_slots:
        corner_ori[CubeCorners[last_loc].value] = random.randrange(3)

    # NOTE: -------------------- PHASE 2 -----------------------
    corner_layout = get_random_layout(
        remaining_slots, sum(corner_ori) % 3, (first_cycle_len + parity) % 2, 3
    )

    for loc, (sticker, ori) in corner_layout.items():
        corner_perm[i := CubeCorners[loc].value] = CubeCorners[sticker].value
        corner_ori[i] = ori

    return corner_ori, corner_perm


def get_scramble_with_target_states(
    *,
    edge_cycles=None,
    target_edge_buffer="UF",
    corner_cycles=None,
    target_corner_buffer="UFR",
    weakswap=False,
):

    if edge_cycles is None:
        print("EDGE cycles is NONE")
        edge_cycles = []

    if corner_cycles is None:
        print("CORNER cycles is NONE")
        corner_cycles = []

    # -------------------------------------- SOLVE CUBE --------------------------------------
    has_parity = random.getrandbits(1)

    # corner_cycles = [Pair("DBR", "UBL"), Pair("UBR", "DFR")]
    corner_ori, corner_perm = get_target_corner_state(
        target_corner_buffer, corner_cycles, parity=has_parity
    )

    edge_ori, edge_perm = get_target_edge_state(
        target_edge_buffer, edge_cycles, parity=has_parity, weakswap=weakswap
    )

    return solve_state(edge_ori, edge_perm, corner_ori, corner_perm)


"""
BLD memo scramble generator
===========================
Given BLD memo "target pairs" (one pair = one commutator, e.g. edges `AH`),
build a cube state whose memo contains those pairs, make the rest of the
scramble look random, and turn the state into a real WCA scramble with
`kociemba.solve`.

Pipeline
--------
    pairs -> cycle layout -> occupant/orientation arrays -> facelet string
          -> kociemba.solve(SOLVED, facelets) -> scramble moves

How a memo is read (this is what the generator has to reproduce)
-----------------------------------------------------------------
A letter names a *sticker location* `(slot, side)`. Memoing starts at the
buffer's sticker 0. Look at the sticker sitting there: it belongs on some
other location, and that location's letter is the first letter spoken. Then
look at the sticker sitting on *that* location, speak where it belongs, and
so on until the buffer's own piece comes back around.

    f(slot, side) = (occupant[slot], (side - orient[slot]) % n)

The letters of the buffer cycle are the orbit of f starting at (buffer, 0).
Letters are then grouped two at a time, and each group is one commutator.

Rules that fall out of this
---------------------------
1. A target pair (X, Y) is ONE commutator. Both letters must sit on different
   pieces, and no piece may appear in two pairs (a piece can only be solved
   once). So `AH` and `HN` can never both be drilled: that memo reads `AH N`.
2. The pair must start at an EVEN letter index in the buffer cycle, otherwise
   the grouping into commutators shifts and the pair is split across two
   commutators.
3. Free (non-buffer) cycles are read from a break piece the memo tool picks
   itself, at sticker 0, so which sticker of each piece gets read depends on
   the other pieces' orientations. Pairs are therefore always placed in the
   buffer cycle, where the read order is fully determined.
4. PARITY. A legal cube has equal edge and corner permutation parity. When
   that parity is odd, the memo tool memos the EDGES as if the pieces
   `parity_swap_edges` (UF-UR) had their labels exchanged: every sticker that
   belongs on UF is read as belonging on UR and vice versa (same sticker
   index). This was confirmed against real memo-tool output: odd-parity
   scrambles only match after this relabel, even-parity ones only match
   without it. The relabel merges/splits cycles, so building the raw cube
   and hoping pairs survive is wrong about half the time.

   The generator therefore builds the TOOL'S VIEW of the edges directly
   (always an even permutation, because the relabel flips parity), puts the
   pairs in that view's buffer cycle, and only then derives the real cube:
   if the corners are odd, the real edges are the tool's view with the
   relabel applied; if the corners are even, they are the same thing.
   Permutation parity of a layout is (n_slots - n_cycles) % 2, so an even
   edge view just means an even number of edge cycles.

`settings.json` is only read for `letter_scheme`, `buffers` and
`parity_swap_edges` (default UF-UR). Everything about commutator lookup
(`comm_files`, ...) belongs to the `Settings` class and is unused here.
"""


# ----------------------------------------------------------------------
# 1. Facelet index tables (standard Kociemba cubie <-> facelet mapping)
#    Fixed by the Kociemba convention, independent of any letter scheme.
#    Within a slot name the face order (e.g. "URF") matches the order of
#    the facelet indices, so `slot.index(face)` is the facelet side.
# ----------------------------------------------------------------------

FACE_BASE = {"U": 0, "R": 9, "F": 18, "D": 27, "L": 36, "B": 45}

CORNER_SLOTS = ["URF", "UFL", "ULB", "UBR", "DFR", "DLF", "DBL", "DRB"]
CORNER_FACELETS = {
    "URF": (8, 9, 20),
    "UFL": (6, 18, 38),
    "ULB": (0, 36, 47),
    "UBR": (2, 45, 11),
    "DFR": (29, 26, 15),
    "DLF": (27, 44, 24),
    "DBL": (33, 53, 42),
    "DRB": (35, 17, 51),
}
CORNER_COLORS = {name: tuple(name) for name in CORNER_SLOTS}

EDGE_SLOTS = ["UR", "UF", "UL", "UB", "DR", "DF", "DL", "DB", "FR", "FL", "BL", "BR"]
EDGE_FACELETS = {
    "UR": (5, 10),
    "UF": (7, 19),
    "UL": (3, 37),
    "UB": (1, 46),
    "DR": (32, 16),
    "DF": (28, 25),
    "DL": (30, 43),
    "DB": (34, 52),
    "FR": (23, 12),
    "FL": (21, 41),
    "BL": (50, 39),
    "BR": (48, 14),
}
EDGE_COLORS = {name: tuple(name) for name in EDGE_SLOTS}

SOLVED_FACELETS = "UUUUUUUUURRRRRRRRRFFFFFFFFFDDDDDDDDDLLLLLLLLLBBBBBBBBB"

# ----------------------------------------------------------------------
# 2. Letter scheme loaded from settings.json
# ----------------------------------------------------------------------


def _face_set_maps():
    """Map each piece's set of faces to its canonical slot name."""
    edge_map = {frozenset(slot): slot for slot in EDGE_SLOTS}
    corner_map = {frozenset(slot): slot for slot in CORNER_SLOTS}
    return edge_map, corner_map


def letter_scheme_from_settings(settings_path="settings.json"):
    """Turn settings.json's letter_scheme/buffers into lookup tables.

    A raw position such as "FU" or "RUF" names a sticker by the face it sits
    on, using whatever face order the sheet happens to use. The facelet
    tables use one canonical name per slot (always "UF", never "FU"). A
    sticker is fully identified by (set of faces, first face), so:

        slot = canonical slot with the same face set
        side = slot.index(position[0])

    Returns a dict with {letter: (slot, side)} and {(slot, side): letter}
    tables for edges and corners, plus the buffer slots.
    """
    with Path(settings_path).open(encoding="utf-8") as f:
        settings = json.load(f)

    raw_scheme = {
        pos.upper(): name.upper() for pos, name in settings["letter_scheme"].items()
    }
    # Validates there are exactly 48 entries; kept only as a validator.
    letter_scheme_obj = LetterScheme(ltr_scheme=raw_scheme)

    edge_faces, corner_faces = _face_set_maps()
    edge_letter_to_loc, edge_loc_to_letter = {}, {}
    corner_letter_to_loc, corner_loc_to_letter = {}, {}

    for pos, letter in raw_scheme.items():
        if len(pos) == 2:
            slot = edge_faces[frozenset(pos)]
            side = slot.index(pos[0])
            edge_letter_to_loc[letter] = (slot, side)
            edge_loc_to_letter[(slot, side)] = letter
        elif len(pos) == 3:
            slot = corner_faces[frozenset(pos)]
            side = slot.index(pos[0])
            corner_letter_to_loc[letter] = (slot, side)
            corner_loc_to_letter[(slot, side)] = letter
        else:
            raise ValueError(f"Unexpected position '{pos}' in letter_scheme")

    edge_buffer = edge_faces[frozenset(settings["buffers"]["edge_buffer"].upper())]
    corner_buffer = corner_faces[
        frozenset(settings["buffers"]["corner_buffer"].upper())
    ]

    # The two edges the memo tool relabels when the cube has odd parity.
    parity_raw = settings.get("parity_swap_edges") or "UF-UR"
    pa, pb = (p.upper() for p in parity_raw.split("-"))
    parity_swap_slots = (edge_faces[frozenset(pa)], edge_faces[frozenset(pb)])

    return {
        "letter_scheme_obj": letter_scheme_obj,
        "edge_letter_to_loc": edge_letter_to_loc,
        "edge_loc_to_letter": edge_loc_to_letter,
        "corner_letter_to_loc": corner_letter_to_loc,
        "corner_loc_to_letter": corner_loc_to_letter,
        "edge_buffer": edge_buffer,
        "corner_buffer": corner_buffer,
        "parity_swap_slots": parity_swap_slots,
    }


def print_letter_scheme(scheme):
    edge_buffer = scheme["edge_buffer"]
    corner_buffer = scheme["corner_buffer"]

    print(f"=== EDGE letters (buffer = {edge_buffer}) ===")
    for slot in EDGE_SLOTS:
        colors = EDGE_COLORS[slot]
        letters = [scheme["edge_loc_to_letter"][(slot, s)] for s in range(2)]
        tag = "  <- BUFFER" if slot == edge_buffer else ""
        print(
            f"  {slot}: side0(on {colors[0]})={letters[0]}  "
            f"side1(on {colors[1]})={letters[1]}{tag}"
        )

    print(f"\n=== CORNER letters (buffer = {corner_buffer}) ===")
    for slot in CORNER_SLOTS:
        colors = CORNER_COLORS[slot]
        letters = [scheme["corner_loc_to_letter"][(slot, s)] for s in range(3)]
        tag = "  <- BUFFER" if slot == corner_buffer else ""
        print(
            f"  {slot}: side0(on {colors[0]})={letters[0]}  "
            f"side1(on {colors[1]})={letters[1]}  "
            f"side2(on {colors[2]})={letters[2]}{tag}"
        )


# ----------------------------------------------------------------------
# 3. Choosing which pairs to drill
# ----------------------------------------------------------------------

# How many pairs to drill per scramble. Measured on random states: with 2
# edge pairs and 1 corner pair roughly 40% of the buffer-cycle letters are
# forced and the rest of the memo still looks random. 3 edge / 2 corner is a
# practical ceiling (~60% forced). Corners have only 7 targets, so 3 corner
# pairs leaves a single free piece and ~90% of the memo is forced.
DEFAULT_EDGE_PAIRS = 2
DEFAULT_CORNER_PAIRS = 1


def rotate_face_precedence(cell):
    """Normalise a position to a piece name: U/D first, then F/B, then R/L.

    "FU" -> "UF", "RUF" -> "URF". Used to compare positions by piece.
    """
    face_precedence = {"U": 0, "D": 0, "F": 1, "B": 1, "R": 2, "L": 2, "": 3}
    return "".join(sorted(cell, key=lambda x: face_precedence[x]))


def categorize_pairs(algs, buffer_order):
    """Group raw position pairs by the two pieces they touch.

    `algs` holds pair strings like "UBLB" (two equal-length positions glued
    together). `buffer_order` lists piece names in buffer order, e.g.
    ["UF", "UB", ...]. Returns {(piece_x, piece_y): [pair strings]}, where
    the key is sorted by buffer order, so every orientation variant of the
    same two pieces lands under one key.
    """
    buffer_weight = {buf: i for i, buf in enumerate(buffer_order)}
    categorized = defaultdict(list)
    if not algs:
        return categorized

    m = len(algs[-1])
    first = slice(m // 2)
    second = slice(m // 2, None)
    for pair in algs:
        a, b = pair[first], pair[second]
        ra, rb = rotate_face_precedence(a), rotate_face_precedence(b)
        x, y = sorted([ra, rb], key=lambda p: buffer_weight[p])
        categorized[(x, y)].append(a + b)
    return categorized


# def select_cycles(categorized_pairs, max_pairs):
#     """Pick up to `max_pairs` pairs that share no piece.
#
#     Randomness comes from shuffling the piece-pair keys and then picking one
#     orientation variant of each chosen key.
#     """
#     keys = list(categorized_pairs.keys())
#     random.shuffle(keys)
#
#     used = set()
#     picked = []
#     for a, b in keys:
#         if len(picked) >= max_pairs:
#             break
#         if a not in used and b not in used:
#             picked.append(random.choice(categorized_pairs[(a, b)]))
#             used.add(a)
#             used.add(b)
#     return picked


def position_to_letter(pos, kind, scheme):
    """Raw position ("FU", "RUF", ...) -> letter, for kind 'edge'/'corner'."""
    pos = pos.upper()
    edge_faces, corner_faces = _face_set_maps()
    if kind == "edge":
        slot = edge_faces[frozenset(pos)]
        return scheme["edge_loc_to_letter"][(slot, slot.index(pos[0]))]
    slot = corner_faces[frozenset(pos)]
    return scheme["corner_loc_to_letter"][(slot, slot.index(pos[0]))]


def pair_to_letters(pair, kind, scheme):
    """A glued position pair like "UBLB" -> a letter pair like ("A", "H")."""
    half = len(pair) // 2
    return (
        position_to_letter(pair[:half], kind, scheme),
        position_to_letter(pair[half:], kind, scheme),
    )


def select_disjoint_letter_pairs(pairs, letter_to_loc, buffer_slot, max_pairs):
    """Letter-pair version of select_cycles.

    Returns (picked, rest): up to `max_pairs` pairs from `pairs` that share no
    piece (shuffled for randomness), and the pairs left over.
    """
    pool = list(pairs)
    random.shuffle(pool)
    used, picked, rest = set(), [], []
    for a, b in pool:
        sa, sb = letter_to_loc[a][0], letter_to_loc[b][0]
        fits = (
            len(picked) < max_pairs
            and sa not in used
            and sb not in used
            and sa != sb
            and buffer_slot not in (sa, sb)
        )
        if fits:
            picked.append((a, b))
            used |= {sa, sb}
        else:
            rest.append((a, b))
    return picked, rest


# ----------------------------------------------------------------------
# 4. Pairs -> tokens (validated)
# ----------------------------------------------------------------------


def pair_tokens(pairs, letter_to_loc, buffer_slot):
    """Validate pairs and return them as 2-letter tokens.

    Rejects any pair that targets the buffer, puts both letters on one piece,
    or reuses a piece already used by another pair (so ("A","H") and
    ("H","N") raise instead of silently becoming `AH N`).
    """
    seen, tokens = set(), []
    for a, b in pairs:
        if a not in letter_to_loc or b not in letter_to_loc:
            raise ValueError(f"Unknown letter in pair ({a},{b})")
        sa, sb = letter_to_loc[a][0], letter_to_loc[b][0]
        if buffer_slot in (sa, sb):
            raise ValueError(f"Pair ({a},{b}) targets the buffer piece")
        if sa == sb:
            raise ValueError(f"Pair ({a},{b}) has both letters on piece {sa}")
        if sa in seen or sb in seen:
            raise ValueError(
                f"Pair ({a},{b}) reuses a piece already used by another pair; "
                f"a piece can only be solved once"
            )
        seen |= {sa, sb}
        tokens.append([a, b])
    return tokens


# ----------------------------------------------------------------------
# 5. Cycle layout
# ----------------------------------------------------------------------

MAX_LAYOUT_ATTEMPTS = 100_000


def assemble_cycles(pair_toks, all_slots, letter_to_loc, loc_to_letter, buffer_slot):
    """Build a random cycle layout with every pair in the buffer cycle.

    Tokens are the glued pairs plus one single-letter filler per remaining
    piece (at a random sticker, so filler orientation is random). Tokens are
    inserted Chinese-restaurant-process style, which gives a uniform random
    permutation and a realistic number of cycle breaks. The first returned
    cycle is the one through the buffer.

    A layout is accepted only if every pair sits in the buffer cycle at an
    even letter index, so the memo groups it into one commutator.
    """
    sides = 3 if all_slots is CORNER_SLOTS else 2
    used = {letter_to_loc[l][0] for t in pair_toks for l in t}
    free = [s for s in all_slots if s not in used and s != buffer_slot]

    for _ in range(MAX_LAYOUT_ATTEMPTS):
        tokens = [list(t) for t in pair_toks]
        tokens += [[loc_to_letter[(s, random.randrange(sides))]] for s in free]
        random.shuffle(tokens)

        cycles = [[tokens[0]]]
        placed = len(tokens[0])
        for token in tokens[1:]:
            r = random.randrange(placed + 1)
            if r == placed:
                cycles.append([token])  # cycle break
            else:
                flat, inserted = 0, False
                for cyc in cycles:
                    for ti, tk in enumerate(cyc):
                        if flat <= r < flat + len(tk):
                            cyc.insert(ti + 1, token)
                            inserted = True
                            break
                        flat += len(tk)
                    if inserted:
                        break
            placed += len(token)

        cycles = [[l for tk in cyc for l in tk] for cyc in cycles]
        head = cycles[0]
        if all(
            a in head and head.index(a) % 2 == 0 and head[head.index(a) + 1] == b
            for a, b in pair_toks
        ):
            return cycles

    raise RuntimeError("Could not find a valid cycle layout for these pairs")


# ----------------------------------------------------------------------
# 6. Occupant / orientation arrays
# ----------------------------------------------------------------------


def build_state(cycles, letter_to_loc, buffer_slot, mod):
    """Turn cycles into occupant and orientation arrays.

    occupant[slot] = home slot of the piece sitting in `slot`.
    orient[slot]   = twist such that facelet position p of `slot` shows the
                     piece's sticker (p - orient) % mod.

    Buffer cycle: we leave each slot on the sticker we arrived by (`s_in`)
    and read sticker `k` of the next letter, so f(slot, s_in) = (next, k)
    requires orient = (s_in - k) % mod. The first arrival is the buffer's
    sticker 0. The last slot in the cycle closes back on the buffer and its
    orientation is left unset (filled in by `finish_orientation`).

    Free cycles only need their permutation here; their orientations are
    fully random and also filled in by `finish_orientation`.
    """
    occupant, orient = {}, {}

    prev, s_in = buffer_slot, 0
    for letter in cycles[0]:
        slot, k = letter_to_loc[letter]
        occupant[prev] = slot
        orient[prev] = (s_in - k) % mod
        prev, s_in = slot, k
    occupant[prev] = buffer_slot

    for cyc in cycles[1:]:
        slots = [letter_to_loc[l][0] for l in cyc]
        for j, s in enumerate(slots):
            occupant[s] = slots[(j + 1) % len(slots)]

    return occupant, orient


def finish_orientation(orient, all_slots, mod):
    """Randomise every unset orientation and force the total to 0 (mod)."""
    unset = [s for s in all_slots if s not in orient]
    for s in unset[:-1]:
        orient[s] = random.randrange(mod)
    orient[unset[-1]] = (-sum(orient.values())) % mod


def permutation_parity(occupant, slots):
    seen = set()
    swaps = 0
    for s in slots:
        if s in seen:
            continue
        cur, length = s, 0
        while cur not in seen:
            seen.add(cur)
            cur = occupant[cur]
            length += 1
        swaps += length - 1
    return swaps % 2


# ----------------------------------------------------------------------
# 7. Facelet string
# ----------------------------------------------------------------------


def build_facelet_string(edge_occupant, edge_orient, corner_occupant, corner_orient):
    """Facelet position i of a slot shows sticker (i - orient) % n of the
    piece sitting there. Centers are fixed."""
    facelets = ["?"] * 54
    for face, base in FACE_BASE.items():
        facelets[base + 4] = face

    for slot in EDGE_SLOTS:
        natural = EDGE_COLORS[edge_occupant[slot]]
        o = edge_orient[slot]
        for i, idx in enumerate(EDGE_FACELETS[slot]):
            facelets[idx] = natural[(i - o) % 2]

    for slot in CORNER_SLOTS:
        natural = CORNER_COLORS[corner_occupant[slot]]
        t = corner_orient[slot]
        for i, idx in enumerate(CORNER_FACELETS[slot]):
            facelets[idx] = natural[(i - t) % 3]

    return "".join(facelets)


# ----------------------------------------------------------------------
# 8. facelets -> scramble moves, and facelets -> memo (for verification)
# ----------------------------------------------------------------------


def scramble_algorithm_from_facelets(facelets, max_depth=24):
    """Moves that take a solved cube to `facelets`.

    kociemba.solve(start, target) returns moves taking `start` to `target`,
    so starting from the solved state this is exactly a scramble.
    """
    return kociemba.solve(SOLVED_FACELETS, facelets, max_depth=max_depth)


def buffer_cycle_memo(facelets, kind, scheme):
    """Read the buffer-cycle letters straight off a facelet string, the way
    the memo tool does. Independent of `orient`/`occupant`, so it is a real
    check of the state. Returns the letters as a string, e.g. "AHTJCMXFD".

    The closing letter (the buffer's own piece coming back) is not spoken.
    For EDGES on an odd-parity cube the tool first relabels the
    `parity_swap_slots` pieces (see module docstring), so we do too.
    """
    if kind == "edge":
        slots, slot_facelets = EDGE_SLOTS, EDGE_FACELETS
        loc_to_letter, buffer_slot = scheme["edge_loc_to_letter"], scheme["edge_buffer"]
    else:
        slots, slot_facelets = CORNER_SLOTS, CORNER_FACELETS
        loc_to_letter, buffer_slot = (
            scheme["corner_loc_to_letter"],
            scheme["corner_buffer"],
        )
    by_faces = {frozenset(s): s for s in slots}

    def piece_at(slot):
        return by_faces[frozenset(facelets[i] for i in slot_facelets[slot])]

    relabel = {}
    if kind == "edge":
        occupant = {s: piece_at(s) for s in slots}
        if permutation_parity(occupant, slots) == 1:
            a, b = scheme["parity_swap_slots"]
            relabel = {a: b, b: a}

    cur, side, letters = buffer_slot, 0, []
    while True:
        idxs = slot_facelets[cur]
        piece = piece_at(cur)
        k = piece.index(facelets[idxs[side]])
        piece = relabel.get(piece, piece)
        if piece == buffer_slot:
            return "".join(letters)
        letters.append(loc_to_letter[(piece, k)])
        cur, side = piece, k


def _pairs_in_memo(memo, pairs):
    """True if every pair is one commutator (aligned two-letter group)."""
    groups = {memo[i : i + 2] for i in range(0, len(memo) - 1, 2)}
    return all(a + b in groups for a, b in pairs)


# ----------------------------------------------------------------------
# 9. Top-level generation
# ----------------------------------------------------------------------


def generate_scramble(
    edge_target_pairs,
    corner_target_pairs,
    scheme=None,
    settings_path="settings.json",
    verbose=True,
    include_algorithm=True,
):
    """Generate one scramble whose memo contains the given pairs.

    Pairs are letter tuples like ("A", "H"); each is one commutator. They
    must share no piece. The returned edge arrays describe the REAL cube; the
    printed edge cycles are the memo tool's view of them. Returns
    (facelets, edge_occ, edge_orient, corner_occ, corner_orient, algorithm).
    """
    if scheme is None:
        scheme = letter_scheme_from_settings(settings_path)

    edge_l2l = scheme["edge_letter_to_loc"]
    edge_loc2l = scheme["edge_loc_to_letter"]
    corner_l2l = scheme["corner_letter_to_loc"]
    corner_loc2l = scheme["corner_loc_to_letter"]
    edge_buffer = scheme["edge_buffer"]
    corner_buffer = scheme["corner_buffer"]

    edge_toks = pair_tokens(edge_target_pairs, edge_l2l, edge_buffer)
    corner_toks = pair_tokens(corner_target_pairs, corner_l2l, corner_buffer)

    # Corners: any layout. Their permutation parity decides the cube's parity.
    corner_cycles = assemble_cycles(
        corner_toks, CORNER_SLOTS, corner_l2l, corner_loc2l, corner_buffer
    )
    corner_occ, corner_or = build_state(corner_cycles, corner_l2l, corner_buffer, 3)
    corner_parity = permutation_parity(corner_occ, CORNER_SLOTS)

    # Edges: build the memo tool's VIEW of the edges. It is always an even
    # permutation (the tool's parity relabel makes it so), i.e. an even
    # number of edge cycles.
    for _ in range(MAX_LAYOUT_ATTEMPTS):
        edge_cycles = assemble_cycles(
            edge_toks, EDGE_SLOTS, edge_l2l, edge_loc2l, edge_buffer
        )
        if len(edge_cycles) % 2 == 0:
            break
    else:
        raise RuntimeError("Could not build an even edge layout")
    edge_occ, edge_or = build_state(edge_cycles, edge_l2l, edge_buffer, 2)

    # Odd cube parity: the real edges are the tool's view with the parity
    # pieces' labels exchanged (the tool undoes this when it memos).
    if corner_parity == 1:
        a, b = scheme["parity_swap_slots"]
        swap = {a: b, b: a}
        edge_occ = {s: swap.get(piece, piece) for s, piece in edge_occ.items()}

    finish_orientation(edge_or, EDGE_SLOTS, 2)
    finish_orientation(corner_or, CORNER_SLOTS, 3)

    edge_parity = permutation_parity(edge_occ, EDGE_SLOTS)
    assert edge_parity == corner_parity, "parity mismatch (bug)"

    facelets = build_facelet_string(edge_occ, edge_or, corner_occ, corner_or)

    # Safety net: read the memo back off the facelets and confirm the pairs.
    edge_memo = buffer_cycle_memo(facelets, "edge", scheme)
    corner_memo = buffer_cycle_memo(facelets, "corner", scheme)
    if not _pairs_in_memo(edge_memo, edge_target_pairs) or not _pairs_in_memo(
        corner_memo, corner_target_pairs
    ):
        raise RuntimeError(
            f"Pairs missing from memo (edges {edge_memo}, corners {corner_memo})"
        )

    algorithm = (
        scramble_algorithm_from_facelets(facelets) if include_algorithm else None
    )

    if verbose:
        print("Edge cycles (letters spoken, cycle-break = new line):")
        for c in edge_cycles:
            print("   " + " ".join(c))
        print("Corner cycles:")
        for c in corner_cycles:
            print("   " + " ".join(c))
        print(f"cube parity={edge_parity} (odd => memo tool relabels edges)")
        if algorithm is not None:
            print(f"scramble algorithm: {algorithm}")

    return facelets, edge_occ, edge_or, corner_occ, corner_or, algorithm


def generate_until_exhausted(
    master_edge_pairs,
    master_corner_pairs,
    scheme=None,
    settings_path="settings.json",
    edge_batch=DEFAULT_EDGE_PAIRS,
    corner_batch=DEFAULT_CORNER_PAIRS,
    verbose=False,
):
    """Keep generating scrambles until every master pair has been drilled.

    Each scramble takes up to `edge_batch` edge pairs and `corner_batch`
    corner pairs from what is left, choosing ones that share no piece.
    Returns a list of (facelets, algorithm, edge_pairs_used, corner_pairs_used).
    """
    if scheme is None:
        scheme = letter_scheme_from_settings(settings_path)
    if (master_edge_pairs and edge_batch < 1) or (
        master_corner_pairs and corner_batch < 1
    ):
        raise ValueError("batch size must be >= 1 when pairs of that kind exist")

    # Fail early on a pair that can never be drilled (buffer / same piece).
    for p in master_edge_pairs:
        pair_tokens([p], scheme["edge_letter_to_loc"], scheme["edge_buffer"])
    for p in master_corner_pairs:
        pair_tokens([p], scheme["corner_letter_to_loc"], scheme["corner_buffer"])

    remaining_edges = list(master_edge_pairs)
    remaining_corners = list(master_corner_pairs)
    results = []

    while remaining_edges or remaining_corners:
        e_batch, remaining_edges = select_disjoint_letter_pairs(
            remaining_edges,
            scheme["edge_letter_to_loc"],
            scheme["edge_buffer"],
            edge_batch,
        )
        c_batch, remaining_corners = select_disjoint_letter_pairs(
            remaining_corners,
            scheme["corner_letter_to_loc"],
            scheme["corner_buffer"],
            corner_batch,
        )
        facelets, *_, algorithm = generate_scramble(
            e_batch, c_batch, scheme=scheme, verbose=verbose
        )
        results.append((facelets, algorithm, e_batch, c_batch))

    return results


if __name__ == "__main__":
    scheme = letter_scheme_from_settings("settings.json")
    print_letter_scheme(scheme)

    print("\n--- single scramble ---")
    # Each pair is one commutator and pairs share no piece.
    edge_targets = [("A", "H"), ("E", "I")]
    corner_targets = [("D", "H")]
    facelets, *_, algorithm = generate_scramble(
        edge_targets, corner_targets, scheme=scheme
    )
    print("Facelet string:")
    print(facelets)
    assert len(facelets) == 54 and "?" not in facelets

    print("\n--- batch mode over a master pair list ---")
    master_edges = [("A", "H"), ("E", "I"), ("W", "L"), ("T", "D")]
    master_corners = [("D", "H"), ("K", "L")]
    for i, (fl, alg, e_used, c_used) in enumerate(
        generate_until_exhausted(master_edges, master_corners, scheme=scheme)
    ):
        print(f"scramble {i + 1}: edges={e_used} corners={c_used}")
        print(f"  facelets:  {fl}")
        print(f"  algorithm: {alg}")
