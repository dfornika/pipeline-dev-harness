# Commands

Run them in the benchmark's folder, or name it: `harness -C path/to/benchmark plan`.
`harness COMMAND --help` lists a command's options.

## Choosing what to run

`plan`, `fetch`, `run` and `judge` take everything in the benchmark that isn't held out, or
less with these options. Each but the last can be repeated.

| Option | |
|---|---|
| `-s`, `--sample ID` | Only this sample |
| `-b`, `--batch NAME` | Only the samples of this batch |
| `-p`, `--pipeline NAME` | Only this pipeline |
| `-n`, `--pairs N` | This number of read pairs, or `all`, instead of those in `benchmark.toml` |
| `--held-out` | The [held-out samples](methods.md#settings-and-held-out-samples), instead of those for development |

## plan

What there is to run, how much of it is done, and about how long the rest takes. For a [screening design](benchmark.md#settings-that-matter-together),
also which pairs of settings it can't tell apart.

## fetch

Downloads samples. `run` does this as needed, so it is only for downloading ahead.

## run

Runs what hasn't been run yet, two at a time, or as many as you say with `-j`:

```bash
harness run --batch 1 -j 3
```

It can be stopped and started again: it goes on with the rest. Runs that failed are tried again.

## change

Notes in `changes.tsv` what is new in a pipeline, and what you expect of it:

```bash
harness change mine "What is new" --expect "What it should do"
```

Do this before running the new version. The report shows it beside what came out, and
how many runs there were already when you wrote it.

## next

How sure the results are, how many samples it takes to be within the `margin` of
`benchmark.toml`, and which samples to run for that.

## judge

Judges the results again, after a change to the judge. It runs no pipelines, and uses the
files that `keep` kept.

## report

Writes `report.html`, or the file given with `-o`. It is a single file that you can send
to someone. See [an example](assets/example-report.html).

## clean

Shows what can be deleted and why, and asks before deleting it.

| Group | | |
|---|---|---|
| `runs` | Files of finished runs. Their results are kept elsewhere | Asks |
| `data` | Samples that can be downloaded again and have no runs left to do | Asks |
| `look` | Runs that failed or differ from the known answers, without a note on the sample in [`notes.tsv`](benchmark.md#notestsv) | Only lists them |
| `needed` | Samples that still have runs to do | Only lists them |
| `unknown` | Runs without a result: stopped halfway, or still running | Only lists them |

`--delete GROUP` deletes a group without asking, also one of the last three. Samples that
can't be downloaded again, or have no checksum, are listed too but never deleted.
