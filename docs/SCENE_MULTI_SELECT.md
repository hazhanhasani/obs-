# Temporary multi-selection in the scene editor

Use the plus button on two or more visible, unlocked sources. Selected members
get a blue marker; the orange primary source still owns individual properties.
Move the whole selection by dragging one of its members, pressing the direction
buttons (1% of the canvas), or arrow keys while the canvas is focused. The
direction and drag operations share one bounded X/Y delta, keeping each source's
dimensions and relative spacing. Group dragging does not snap to other sources;
individual source snapping and resize handles return when the selection is cleared.
Undo/redo treats each move as one transaction. Escape cancels an active drag.
Selecting an ordinary row clears the selection; locked or hidden sources are
excluded immediately. Loading a channel or named scene clears temporary selection.
No permanent groups, group resizing or changes to the encoder/SQLite are introduced.
The saved geometry uses the existing scene API and limits.
