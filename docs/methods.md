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

## Which settings matter

[Changing one setting at a time](benchmark.md#one-setting-at-a-time) shows how sensitive the results are to each.
Every run is compared with the usual settings on the same reads.

- **Try values that somebody might choose.** After tiny changes everything looks stable, and after absurd ones nothing does.
- **Include difficult samples,** and fewer reads: with easy ones, few settings matter.
- **Settings that only matter together don't show.** One that seems harmless can matter once another has changed. For those there is [a screening design](#which-settings-matter-together).
- **It doesn't tell which value is best.** That takes more samples, and held-out ones to check it.
- **Some pipelines don't give the same results each time.** For those, part of the difference is chance.

## Which settings matter together

[A screening design](benchmark.md#settings-that-matter-together) changes all settings at once, by a plan: a two-level fractional factorial
design, as in Box, Hunter and Hunter's *Statistics for Experimenters*. Each setting is high in half of the runs, and the others are
high as often with it as without it. So every run says something about every setting.

- **What a setting does by itself** is the difference between the runs with it high and those with it low, on average over the values of the others.
- **What two do together** is half of how much more the first does when the second is high than when it is low. If an answer is only
  wrong with both high, each of them by itself and the two together all show the same effect: half an answer. The report has the numbers for both
  low, one high, and both high.
- **With 6 to 8 settings, some pairs can't be told apart.** The report lists them. It puts first the pair whose settings also matter by themselves for the
  same answers, but that is a guess. To find out, run a `sweep` of the settings of that pair.
- **Three settings together can mislead.** With 5 settings, what three do together looks like an effect of the other two. With 6 to 8, it can look like
  an effect of another setting by itself.
- **It only sees two values.** It doesn't show what is between them, nor which value is best.
- **Samples only count once all of their runs are done,** and those that failed or weren't assessed count as nothing found.

## Settings and held-out samples

The more settings you try, the more likely it is that one looks best by chance. That
is what held-out samples are for. Run them once,
when the pipeline is finished, with `harness run --held-out` and `harness report --held-out`.
