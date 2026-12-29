# pipeline-dev-harness

Find out how well a bioinformatics pipeline does while you develop it, and whether a
change makes it better.

You bring samples with known answers, and one or more pipelines: CWL, Nextflow, or
anything else that runs from a command line. The harness:

- downloads the samples, and cuts them down to fewer reads
- runs each version of the pipelines, with the settings you want to try
- compares what comes out with the known answers, using a script of yours
- writes a report, with how sure its numbers are
- helps to clean up afterwards

!!! note "An early version, for development only"
    Its results say how a pipeline did on some samples. They aren't a validation.

[Get started](getting-started.md){ .md-button .md-button--primary }
[See a report](assets/example-report.html){ .md-button }

## What it answers

| Question | |
|---|---|
| Is the new version better than the last one? | It compares versions [on the same samples and reads](methods.md#comparing-versions) |
| How few reads are enough? | It runs [dilution series](benchmark.md#benchmarktoml) |
| Which settings matter at all? | It [changes one at a time](benchmark.md#one-setting-at-a-time), and lists them by how much they changed |
| Which settings matter together? | It [screens](benchmark.md#settings-that-matter-together) up to 8 of them in 16 runs per sample |
| Which setting works best? | It [sweeps](benchmark.md#benchmarktoml) over the values you list |
| Which of these pipelines does better? | They are all run and judged the same way |
| Have I run enough samples? | [`harness next`](commands.md#next) says how sure the results are, and what to run to be surer |

## Words

| Word | |
|---|---|
| **Benchmark** | Samples, their known answers, and a way to judge results: a folder |
| **Pipeline** | A command to run on one sample |
| **Version** | A state of the pipeline's code. A change makes a new one, committed or not |
| **Judge** | Your script that compares the results of one sample with its known answers |
| **Held-out samples** | Samples kept apart until the pipeline is finished |
