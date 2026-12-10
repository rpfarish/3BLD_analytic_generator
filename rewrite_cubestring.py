import kociemba

FACE_BASE = {"U": 0, "R": 9, "F": 18, "D": 27, "L": 36, "B": 45}
CORNER_SLOTS = ["UBL", "UBR", "UFR", "UFL", "DFL", "DFR", "DBR", "DBL"]
CORNER_FACELETS = {
    "UBL": (0, 47, 36),
    "UBR": (2, 45, 11),
    "UFR": (8, 20, 9),
    "UFL": (6, 18, 38),
    "DFL": (27, 24, 44),
    "DFR": (29, 26, 15),
    "DBL": (33, 53, 42),
    "DBR": (35, 51, 17),
}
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
CORNER_COLORS = {name: tuple(name) for name in CORNER_SLOTS}

CORNER_INDICES = {i: corner for i, corner in enumerate(CORNER_SLOTS)}

EDGE_SLOTS = ["UB", "UR", "UF", "UL", "DF", "DR", "DB", "DL", "FR", "FL", "BL", "BR"]
EDGE_INDICES = {i: edge for i, edge in enumerate(EDGE_SLOTS)}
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


def solve_state(edge_ori, edge_perm) -> str:
    state = list(SOLVED_FACELETS)

    for i, target in enumerate(EDGE_SLOTS):
        c1, c2 = EDGE_COLORS[EDGE_INDICES[edge_perm[i]]]
        a, b = EDGE_FACELETS[target]

        state[a], state[b] = (c2, c1) if edge_ori[i] else (c1, c2)

    return kociemba.solve(SOLVED_FACELETS, "".join(state), max_depth=24)


def solve_state_corners(corner_ori, corner_perm) -> str:
    state = list(SOLVED_FACELETS)

    for i, target in enumerate(CORNER_SLOTS):
        source = CORNER_INDICES[corner_perm[i]]
        c1, c2, c3 = CORNER_COLORS[source]
        a, b, c = CORNER_FACELETS[target]

        if CORNER_FACELET_ORDER[source] != CORNER_FACELET_ORDER[target]:
            c2, c3 = c3, c2

        cs = (c1, c2, c3)
        k = (corner_ori[i] * CORNER_FACELET_ORDER[target]) % 3
        state[a], state[b], state[c] = cs[k:] + cs[:k]

    print("".join(state))

    return kociemba.solve(SOLVED_FACELETS, "".join(state), max_depth=24)
