# Bacterial typing: sequence types and resistance genes

One pipeline, on isolates of three species: `bacterial-typing` of
[fleur-cwl/workflows](https://github.com/fleur-cwl/workflows), in CWL. It assembles short reads, checks
the assembly, and finds the sequence type and the resistance genes.

**Samples:** 48 isolates of [FDA-ARGOS](https://www.ncbi.nlm.nih.gov/bioproject/231221), which has both Illumina reads and
finished genomes: 16 each of *E. coli*, *Klebsiella pneumoniae* and *Staphylococcus aureus*. 24 are for development, in batches
of 6, and 24 are held out. A hash of the accession decides which. The first reads of each are used, for 30x of its genome.

**Known answers:** the sequence type and resistance genes of the finished genomes, found by other means than the
workflow's: exact matches with the alleles of PubMLST and Institut Pasteur, and [AMRFinderPlus](https://github.com/ncbi/amr).
`judge.py` compares them, and says at the top which names of genes count as the same.

They aren't perfect, or fully independent:

- Both sides use NCBI's resistance genes and the same typing schemes, so what those lack is missed by both.
- Some finished genomes seem to lack plasmids that the reads do show.
- They are what is in the genome, not what the isolate resists in the laboratory.

The list of isolates and the known answers were made in the workflow's own
[development folder](https://github.com/fleur-cwl/workflows/tree/main/bacterial-typing/development), which has the scripts, and
the rounds before this. The held-out isolates have no known answers yet: they are to be made when the workflow is finished.

## Run it

Clone the workflows, and set where they are, and how to run containers, in `local.toml`:

```toml
[vars]
workflows = "~/code/fleur-workflows"
fleur_options = "--container-engine apptainer"
```

```bash
harness run --batch 1
```

```bash
harness report
```

A batch is about 550 MB of reads. A run takes 2 to 5 minutes with 5 CPUs, and leaves about 250 MB of files until
`harness clean`.

## So far

The 24 isolates for development, once each, on 2026-12-28. The 24 held-out isolates haven't been run.

**The harness gives the same answers** as the workflow's own development folder did with the same version, for every isolate, as
expected (`changes.tsv`): 15 right, 8 with differences, and 1 not assessed, as only 7x is left of its reads after trimming.

All 23 sequence types are right. The differences are in the resistance genes:

| Why | Isolates |
|---|---|
| The gene is found, but under another name: `aac(6')-Ib-cr5` as `aac(6')-Ib-D181Y` in three, and `aac(6')-Ie::aph(2'')-Ia` as `aph(2'')-Ii` in one | 1309, 1281, 444, 6 |
| Two genes, `blaCTX-M` and `sul1`, are in the assembly in pieces, too short to be reported. Each has two copies in the genome, and the contigs break where those differ | 444 |
| Unexpected genes that the reads support, but the finished genome lacks: probably plasmids missing from it | 2, 24, 47, 629 |

The first matters: `aac(6')-Ib-cr` also acts on quinolones, and its relatives don't.

The workflow's quality checks and use of a genome size came from looking at these isolates, so they can't show how well it does on others.

`notes.tsv` has the details per isolate.
