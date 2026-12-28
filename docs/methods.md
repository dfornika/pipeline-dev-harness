# How it compares

What the harness does to make its numbers mean something, and what they can't tell.

## Runs and reads

- **One run per sample.** A sample that makes a pipeline fail doesn't take others with it.
- **Dilutions are serial:** the reads of a lower level are all in the higher ones, and always
  the same. All pipelines get the same reads.

## Samples and intervals

- **Samples that a pipeline fails on or won't assess count as nothing found.** Otherwise a pipeline would
  look better, the more difficult samples it gives up on. Whether what it does say is right is shown apart.
- **Intervals are over samples, not over answers,** as the answers of one sample stand or fall
  together. For the share of samples without errors, they are Clopper-Pearson intervals; for the average share
  of answers found, bootstrap intervals, from 5 samples up.

## Comparing versions

**Reports compare** pipelines on the same reads, and the latest version of a pipeline with the one before.

**Versions and pipelines are compared within samples.** They run on the same reads, so each sample is a block, as in
Fisher's *The Design of Experiments*: that some samples are harder than others drops out. This tells
two versions apart with far fewer samples than their separate intervals suggest.

## How many samples

**Intervals get narrower with more samples,** but slowly: half the width takes four times the
samples. The report shows how they moved as samples were added. Decide how many to run, or on a `margin`,
beforehand: stopping when the numbers look good makes them look better than they are.

## Settings and held-out samples

The more settings you try, the more likely it is that one looks best by chance. That
is what held-out samples are for. Run them once,
when the pipeline is finished, with `harness run --held-out` and `harness report --held-out`.
