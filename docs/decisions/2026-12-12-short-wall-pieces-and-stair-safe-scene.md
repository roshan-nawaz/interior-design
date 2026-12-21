# Short wall pieces, flush-face openings, and stair-safe walls in the scene

Date: 2026-12-12

## Decision

1. **Short wall pieces are recovered from the drawing** (`recognition/walls.py`,
   `drawn_pieces`). Piers between doors, jamb returns and the squares where
   walls meet are drawn on the wall layer but are too short for face pairing.
   After pairing (and after columns are found), the wall-layer lines are
   closed together with the outlines of the walls and columns found; every
   small area that no wall covers, at most a wall thick, and whose open
   sides are at least 80% drawn on the wall layer becomes one or more walls
   (cut at the faces of what it touches, split into rectangles). Line ends
   within 2 mm are snapped first. Each piece runs along a wall line it
   continues (a wall 0.5 m or longer), else the way of what it touches
   end-on, else along the longest wall it touches (squares), else along its
   longer side. These walls get confidence 0.7 and a provenance note.
2. **Openings between pieces flush on one face** (`recognition/openings.py`,
   `_gaps`). Two pieces in one direction bound a gap when their thickness
   bands share at least half of the thinner one, not only when they share a
   centre line. Such a gap (different centre lines) counts only if a door or
   window is drawn in it; it is never reported as a plain opening. A piece
   reaching into a gap, on or against its band, closes it.
3. **A door is not hosted on a wall that would put it inside another wall.**
4. **Scene: walls under a stair stop 20 mm under the tread or landing**
   where the stair passes over them (`scene/walls.py`, `wall_tops`). Length
   and thickness stay as drawn; the dimension check uses the cut height for
   a wall that is wholly under the stair, and every cut wall is listed in the
   scene warnings.
5. **Scene: door and window detail from fixed rules** (`scene/openings.py`):
   architraves on both wall faces (they sit on the wall and lintel, so the
   opening keeps its drawn width), lever handles on both faces of each leaf,
   window frames with mullions (no pane over 1 m) and a window board.
   **Stair railings** (`scene/stairs.py`): glass with a handrail, 0.9 m high,
   on flight and landing sides with no wall beside them and round the floor
   opening above, except where the stair arrives and over the next flight up.
6. **A stair rising from the lowest floor is solid down to it,** both
   flights and the landing (before: only the first flight). The ground-floor
   plan draws no wall under the landing and second flight, so they hung over
   the room beside the stair; the user asked (2026-12-12) for the stair side
   to be closed like a wall.
7. **Two new material slots:** `house:frame` (`draft_frame`) and
   `house:metal` (`draft_metal`), in `DRAFT_MATERIALS` and in Unity's
   `ProjectSetup.DraftMaterials` (created on the next build).

## Reason

The architect approves the shell. With piers and jambs missing it had slits
between walls, doors and windows found too wide or not at all (the floor-2
front windows), and a ground-floor wall standing through the stair landing,
so the walkthrough could not climb the stair. All of this was first patched
in the demo project (`E:\interior_design_unity`); the user asked on
2026-12-12 for the fix to live in the converter so every drawing gets it.
Nothing is invented: every recovered wall is drawn on the wall layer, and a
flush-face gap needs a drawn door or window.

## Result on samples/aauto_cad_test_file.dxf

- Walls 155 -> 244 (89 recovered). The dimension check passes (largest
  difference 0.09 mm).
- Openings, doors / windows / plain:
  - R1: 12/12/5, the same counts as before.
  - R4: 11/12/2 -> 10/12/4. The door that crossed a pier at the front is now
    two plain openings, which should be checked.
  - R7: 6/7/1 -> 6/11/1. The two front windows and two stairwell windows are new.
- Windows now take their true width between the jambs (for example 0.95 -> 0.65 m).
- Walls cut under the stair: R1.W4, W19, W32 and W33.
- A walk check (0.2 m radius, 0.3 m step) reaches all three floors from the spawn.
