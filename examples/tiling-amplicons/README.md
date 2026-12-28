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

**What is left** are mixed positions on both strands. ERR7384309 has them across the genome, so it is probably a real mixture. The published
genomes don't show those, so they count as extra here though they may be right. And one variant (G25273T) that 76% of the reads have is
mixed for us, below our limit of 80%, but was called by COG-UK.

`notes.tsv` has the details per sample.
