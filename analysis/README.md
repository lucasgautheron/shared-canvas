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
pose messages, autonomous cars use recorder samples and checkpoint snapshots,
and counts come from the server's airdrop ledger. Timing starts at Go.
Incomplete rounds end at the last recorded time; tutorial and solo practice
are not scored rounds.
Atmospheric layers are regenerated from the matching local weather archive.
Thin lines show the full GPS routes in that archive for drivers who started
at an unambiguous recorded chaser spawn. The full route is visible throughout
the GIF, and its color matches the line under the driver's score. No route is
drawn for a random spawn or for an ambiguous match.
The GIFs do not recreate private advice or browser-only replay drivers.

## Optional autonomous car recorder

Start the updated experiment so PsyNet creates its `bot_position` table.
Then run the recorder in a separate process before collecting data, with
`REDIS_URL` and `DATABASE_URL` set to the same Redis and PostgreSQL instances
the experiment is using:

```sh
python -m analysis.bot_telemetry
```

Use one recorder per deployment. It samples existing Dallinger views at up
to 5 Hz per round, discards duplicate participant views, and stores only
autonomous car positions and their timestamps. It batches inserts on a
separate PostgreSQL connection. A full queue or a database timeout drops
samples instead of blocking gameplay. Redis disconnects can also leave gaps.
The game loop and checkpoint timing are unchanged.

After the final round, stop the recorder with Ctrl+C or SIGTERM to flush
queued samples before taking the normal PsyNet export. The GIF command reads
`bot_position.csv` from the export's database tables automatically. Older
exports and gaps in recordings still use the positions from checkpoints.
The extra Redis subscriber and PostgreSQL writes use shared resources;
a local smoke test does not establish their cost at production concurrency.
