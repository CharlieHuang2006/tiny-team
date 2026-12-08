# The runner component moved into the firmware repository

S2-10 (Gary's S2-09 finding 2): the C runner used to live here as
`embed/component/`, outside any git repository, so the firmware commit that
used it (`5d5eb7e`) could not be reproduced from the tree it named.

The component now lives at

    ~/esp/mini-team/edge/bench/s2_mpy_embed/

and is committed there (`3a6a3f6`, author atlas).  `build_mpy_app.sh` passes it
with `-DEXTRA_COMPONENT_DIRS=$HOME/esp/mini-team/edge/bench/s2_mpy_embed`.

What stays in this directory: the Mac side (`build_unix_model.sh`,
`sandbox_config.h`, `runner.py`, the partition CSVs, the build driver).  There
is deliberately no second copy of `s2_task.c` -- two copies drift.
