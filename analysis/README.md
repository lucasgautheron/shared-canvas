# Scored-round GIFs

Extract the PsyNet database export into `data/<export-name>/`. From the
repository root, with the experiment's `.venv` active, run:

```sh
python -m analysis.session_gifs <export-name>
```

The script writes one `round-<realtime-session-id>.gif` per scored game to
`analysis/gifs/<export-name>/`. The default playback is 10× real round time;
pass `--speed 5`, `--fps 12`, or `--output <directory>` to override it.

The export must contain `realtime_session.csv`, `realtime_event.csv`,
`sync_group_round.csv`, and `trial.csv`, either directly or in the export's
`database/` (or legacy `data/`) subfolder. You can also pass a path to the
extracted export. The renderer does not connect to a server or modify the
export. Database exports and generated GIFs are Git-ignored.

Each GIF shows the recorded drivers on the actual US state and coastline
outlines from `tornado/simulations/policy/conus_boundaries.json` (US Atlas
10m), projected into the round's map coordinates. Live drivers use accepted
pose messages, autonomous cars use checkpoint snapshots, and counts come
from the server's airdrop ledger. Timing starts at Go. Incomplete rounds end
at the last recorded time; tutorial and solo practice are not scored rounds.
Atmospheric layers are regenerated from the matching local weather archive.
The GIFs do not recreate private advice or browser-only replay drivers.
