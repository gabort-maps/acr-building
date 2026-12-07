# Design rules for tenant layouts

These rules come from mistakes made while drafting the ACR A 1st floor west wing (Dec 2026). Check every draft against all of them before showing it.

**First principle: ergonomics over mathematics.** Never create a useless space to meet an area target, a count or a wall rule. A number that is a little off is fine; a space nobody can use is not.

1. **A room is for people and furniture, not a number.** Every part of a room must be usable. Nothing narrower than about 2.4 m: no slivers, arms or niches added to make an area or a wall rule work.
2. **Never bend a shape to hit a target area.** If a room comes out too big or too small, show the real figure and say why.
3. **If a rule forces a bad shape, stop and say so.** An example is the rule that walls meet the façade only at pillars. Offer the real choices (bigger room, a wall on a window joint after a site check, a different use) instead of hiding the conflict in the drawing.
4. **Every room needs a door onto circulation.** Check this for every room before drawing, and draw the doors.
5. **Draw the walking route from the entrance and give the net areas.** The open office area is what is left after the route (1.2 m wide), not the gross floor.
6. **Visitors' rooms go near the entrance.** Visitors should not walk through the open office.
7. **Start from the real existing layout:** existing walls, doors, the entrance and the shared core. Use measured sources only (DWG, the owner's plan, photos). Never use estimates or memory, and say which source each number comes from.
8. **Change one thing at a time,** and say what changed and why.
9. **Keep answers short:** the answer first, then the open questions.
10. **A walking route never passes through a room, a wall or a column.** Check it by geometry before drawing: the route minus every room and column must stay whole, and every door must touch it.

## Walls and doors

11. **A door is hinged at the end next to a wall, so the open leaf lies flat against that wall.** It opens into the room. Put the door about 10 cm from the corner.
12. **New walls follow lines that already exist:** a pillar, a column face, or the line of an existing wall. An example is moving the meeting room wall down to the kitchen wall line, column to column.
13. **The owner's plan is the record of what stands today.** Where the DWG disagrees (the thick kitchen wall, a door the DWG shows in it), draw what the owner's plan shows and name the conflict for a site check. Never remove an existing wall in one version without saying so, and put it back everywhere else.

## Furniture

14. **Design furniture; don't drop it.** For each room, decide who sits where and why, then check the geometry.
    - **Desks:** 1.6 x 0.8 m, executive 1.8 x 0.8 m, with a 1.0 m chair zone.
    - **Meeting tables:** 0.8 m per seat, and at least 1.2 m behind seated rows where people pass.
    - **Kitchens:** 1.2 m clear in front of the counter.
    - **Storage:** aisles of 1.0 m or more between shelves.
    - **Clashes:** nothing in a door swing, on a column or on a wall, and no two pieces overlapping.
15. **Desks stand at right angles to the window,** so light comes from the side. The person at the desk faces the door, with the window on the left where the room allows it.
16. **A social point beside desks must not compete with them.** Keep it small and turn its seats away from the desks: a thin bar with high stools facing the counter, not a dining table.
17. **When asked for efficiency, make things smaller.** Never answer a space problem by enlarging the piece that caused it. Use leftover strips: chairs against a window need only about 0.45 m behind them, because nobody walks there.

## Drawings and versions

18. **Working drafts and final sheets are drawn differently.**
    - **Drafts:** room numbers, side signs A–E, colours and the dashed walking route.
    - **Final sheets:** the agreed A3 sheet at 1:150 (`planner/sheet.py`). Existing walls are black, new walls red, removed walls dashed grey, and there is no colour or route. They show furniture, room numbers with net areas, and the lengths of new and removed wall.
19. **Labels never sit on a wall, a piece of furniture or another label.** In a narrow room, run the label along the room.
20. **Keep every agreed version, numbered, in a note** (`briefs/<tenant>_VERSIONS.md`). A new concept is a new version, never an overwrite.
21. **Check the whole programme against every room before calling something missing.** A room that meets a need under another name (office 09 at 24.9 m² is the 25 m² office) counts.
22. **Compare versions from both sides.**
    - **Landlord:** metres of new wall, metres of demolition, how easy the space is to let again, and reuse of existing rooms.
    - **Tenant:** daylight where people work, visitors kept away from the desks, the programme met. Name cost risks such as a windowless meeting room that needs ventilation.

24. **A 3D view models every room the plan labels, read from the plan's own data, not from memory.** The script stops if a labelled room (such as the server room 04 in the core) falls outside the model.

## Communication

23. **Say only what the drawing does not show:** no counts the reader can see, no selling, no offering more work. When a correction exposes a contradiction in my own design, say so plainly and fix it. Don't narrate my own reading of a source ("what I see", "what holds"); report only new facts or a decision, or say nothing.
