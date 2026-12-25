# Media source filters

Select a video/image source in the scene editor, then expand **اصلاح رنگ و جهت تصویر**. Brightness, contrast, and saturation are percentages from 0 to 200 (100 = unchanged). Horizontal and vertical flip apply to the source inside its existing box, not the selection handles. Reset returns all five controls to neutral. Changes are undoable, saved in the draft and named scene library, and applied by the existing explicit program action; applying may restart the encoder.

The editor's CSS preview is approximate (including color-space and clipping differences). Render output for an actual FFmpeg frame. Color correction runs after fit/scale, before opacity and timed effects. RGB correction preserves alpha, including transparent padding. Neutral layers skip all extra filters. Existing image/video/geometry budgets remain in force; no new encoder or daemon.

This is not a full OBS desktop filter/plugin implementation. Production performance depends on resolution and active media layers; no production VPS CPU or GPU measurement is claimed.
