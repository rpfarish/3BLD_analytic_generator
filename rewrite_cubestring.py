import kociemba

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
