# Source rotation and crop

In the scene editor select an image/video layer, expand **چرخش و برش منبع تصویر**, and select clockwise 0/90/180/270° rotation and crop percentages for the original left/top/right/bottom edges. Each crop is bounded to 0–45%; at least 10% remains per dimension. Use reset to restore just crop and rotation, or undo to restore the previous draft. Locking a layer disables these controls. The selection box and existing resizing handles remain aligned and do not rotate.

The order is **source crop → clockwise rotation → contain/cover/stretch sizing → horizontal/vertical flip in output axes → color correction → opacity/timed effects**. Fit-to-canvas now respects the cropped and rotated aspect. The browser uses a clipped image inside the rotated inner viewport; its dimensions stay synchronized during resize/zoom using CSS container units. Video poster, integer pixel rounding and color-space differences mean the draft preview is approximate; the actual-render button uses the same FFmpeg graph as publishing. Crop and rotation settings are retained in named drafts, duplicates, history and the saved channel scene. Apply explicitly to change the live program; the existing encoder restart behavior remains.

Neutral geometry preserves the previous graph and editor image markup. No extra encoder, decoder or worker is introduced; non-neutral rotation/crop acts on the source frame before sizing, and therefore may add CPU cost for high-resolution sources. The colors and alpha are preserved by the transform. A full production performance or desktop capture test has not been performed.

## Regression checks

The asymmetric RGBA fixture verifies clockwise rotation, crop, output-axis flip, alpha and the order of transformations with actual FFmpeg. Shared publishing and snapshot graphs are checked for contain, cover and stretch; the browser test verifies that the crop/rotation aspect and selection rectangle agree and that the controls reset/undo and persist.
