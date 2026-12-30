# Tiling amplicons: a CWL and a Nextflow pipeline

Two pipelines that make consensus genomes of viruses from Illumina reads, on the same
reads, from 300,000 pairs per sample down to 3,000:

- `tiling-amplicons` of [fleur-cwl/workflows](https://github.com/fleur-cwl/workflows), in CWL
- [artic-network/amplicon-nf](https://github.com/artic-network/amplicon-nf), in Nextflow, which
  the first is a simplified version of

**Samples:** the 30 Illumina samples of amplicon-nf's own full test: SARS-CoV-2 that COG-UK sequenced
in November 2021. 20 are for development, in batches of 5, and 10 are held out. A hash of the accession
decides which, but for three that had been used before. `choose-samples.py` makes the list.

**Known answers:** where the genome that COG-UK published of each sample differs from the
reference. `judge.py` aligns the published genome and the pipeline's to the reference, and compares
them. Positions where the published genome is N or mixed aren't counted.

COG-UK's genomes come from a similar pipeline and the same reads, so errors that all of these have in common don't show.

## Run it

Clone both pipelines, and set where they are, and how to run containers, in `local.toml`:

```toml
[vars]
workflows = "~/code/fleur-workflows"
amplicon_nf = "~/code/amplicon-nf"
fleur_options = "--container-engine apptainer"
nextflow_profile = "apptainer"

[env]
NXF_APPTAINER_CACHEDIR = "$HOME/.cache/nextflow-apptainer"
```

```bash
harness run --batch 1 -j 3
```

```bash
harness report
```

A batch is 230 MB of reads. A run takes 20 to 60 seconds with the first pipeline and 1 to 2 minutes with
the second, and leaves 20 to 150 MB of files until `harness clean`.

## So far

20 samples (batches 1 to 4) with the CWL workflow and 10 with amplicon-nf, on 2026-12-27 and 28. The 10 held-out samples haven't been run.

**The two pipelines** gave the same answers in 46 of 50 runs. Both found 98% of the variants on average with 300,000 read pairs, 92% with 30,000,
57% with 10,000, and with 3,000 neither assessed any sample. The four runs that differ do so in a mixed position, 25324 or 25336.

**An artefact:** the second base at those positions is on reverse reads only. With a limit of 10% of the reads
instead of 20%, 25336 is mixed in 15 of 20 samples.

**A check for both strands** in the CWL workflow, in two steps (`changes.tsv`):

1. A mixed position needs both bases on both strands. With a limit of 10% this left 15 of 20 samples without errors,
   instead of 1, and lost no known variant. With the usual 20% it only matters in 2 of 100 runs. But it also took away three
   positions that may be real, where two amplicons overlap.
2. It is only applied between the primers of a single amplicon. Those three are back, and the artefact is still gone,
   but where a strand has fewer than 20 reads.

The rule was made by looking at these samples, so they can't show how well it does on others.

**Which settings matter?** Seven settings of the CWL workflow, each changed one at a time to a lower and a higher value,
on 5 samples with 30,000 and 100,000 read pairs (`fleur-settings` in `benchmark.toml`, 2026-12-29). These samples have 244 known answers. How many answers changed is for the value and number of reads where it was the most:

| Setting | Usual | Tried | Answers changed | |
|---|---|---|---|---|
| `min_depth` | 20 | 10, 40 | 25 | With 40, 25 known variants can't be told any more at 30,000 pairs. With 10, 5 more are found, and no errors came with them here |
| `primer_distance` | 35 | 15, 70 | 7 | 70 loses reads, and the artefact at 25336 is back in 4 of 5 samples |
| `fixed_frequency` | 0.8 | 0.7, 0.9 | 1 | One variant each way, both in ERR7382633 |
| `min_frequency` | 0.2 | 0.1, 0.3 | 1 | Mixed positions of ERR7372622 |
| `min_strand_frequency` | 0.05 | 0, 0.1 | 1 | Without the check, the artefact is back in ERR7377422 |
| `depth` | 200 | 100, 400 | 0 | |
| `min_mapping_quality` | 20 | 10, 30 | 0 | |

`primer_distance` was expected to do next to nothing. It matters through the check for both strands, which needs at least `min_depth`
reads on each strand: with 70, the forward strand has too few at 25336, so nothing is checked there. A `min_depth` of 40 does the same in ERR7377422.
Five samples show which settings matter, not which values are best.

**Which settings matter together?** The same seven settings, each at the lower and the higher of those values, in a
[screening design](https://dfornika.github.io/pipeline-dev-harness/benchmark/#settings-that-matter-together) of 16 runs, on the same 5 samples and numbers of reads
(`fleur-screen` in `benchmark.toml`, 160 runs, 2026-12-29):

```bash
harness run -p fleur-screen -s ERR7366704 -s ERR7369973 -s ERR7372622 -s ERR7377422 -s ERR7382633 -j 3
```

- **`min_depth` and `primer_distance`** make each other worse at 30,000 pairs. Of the 244 known answers, this many are right, on average:

    | | `primer_distance` 15 | `primer_distance` 70 |
    |---|---|---|
    | `min_depth` 10 | 234 | 232 |
    | `min_depth` 40 | 208 | 190 |

    With a `min_depth` of 10 a distance of 70 costs 2 answers, and with 40 it costs 18: it loses reads, which only matters where few are left over.
- **`depth` and `min_frequency`** probably matter together at 100,000 pairs, though `depth` did nothing by itself. With a `min_frequency` of 0.1 there are 4 errors
    on average with a `depth` of 100, and 7.75 with 400. With 0.3 there are 1.5 and 1.25.
- **The check for both strands** hardly works with a `primer_distance` of 70, as before. With a `min_frequency` of 0.1 and 100,000 pairs there are 7.5 errors on average
    without the check, 6 with it and a distance of 70, and 2.5 with it and a distance of 15.

The first two pairs can't be told apart in this design, so which one is at work is a conclusion from what the settings do. At 30,000 pairs it is the share of the genome with enough reads that
goes down, which `min_frequency` has no part in. At 100,000 it is the number of mixed positions. `min_mapping_quality` seems to
matter too (1.25 fewer errors with 30), but that is what the third finding would look like in this design, and by itself it changed nothing.

Two sweeps can settle the pairs, in 40 runs. They haven't been run:

```bash
harness run -p fleur-depth-distance -p fleur-depth-frequency -s ERR7366704 -s ERR7369973 -s ERR7372622 -s ERR7377422 -s ERR7382633 -j 3
```

The usual values (`min_depth` 20, `primer_distance` 35, `min_frequency` 0.2) are away from the corners where these matter.

**What is left** are mixed positions on both strands. ERR7384309 has them across the genome, so it is probably a real mixture. The published
genomes don't show those, so they count as extra here though they may be right. And one variant (G25273T) that 76% of the reads have is
mixed for us, below our limit of 80%, but was called by COG-UK.

`notes.tsv` has the details per sample.
