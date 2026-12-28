# Get started

## Install

You need Python 3.11 or later, [uv](https://docs.astral.sh/uv/), and whatever your pipelines need.

```bash
git clone https://github.com/dfornika/pipeline-dev-harness.git
```

```bash
uv tool install --editable ./pipeline-dev-harness
```

Without uv, run it from the repository's folder as `python3 -m harness.cli`, and name the
benchmark's folder with `-C`.

## Set up a benchmark

Make a folder with three files. This one is for a script `my-pipeline/run.sh` that
takes two files of reads and a folder for its results. It makes that folder, and writes
`variants.txt` in it.

**`benchmark.toml`** says how to run the pipeline and judge what comes out:

```toml
title = "My pipeline"
read_pairs = [10_000, "all"]

[pipeline.mine]
source = "~/code/my-pipeline"
command = "~/code/my-pipeline/run.sh {r1} {r2} {out}"
keep = ["variants.txt"]
judge = "python3 judge.py {kept}/variants.txt answers/{id}.txt {judged}"
```

`source` is a folder in a git repository. That is how the harness tells versions apart.

**`samples.tsv`** lists the samples, with tabs between the columns:

```
id	r1	r2
sample1	https://example.org/sample1_1.fastq.gz	https://example.org/sample1_2.fastq.gz
```

**`judge.py`** compares one sample's results with the known answers. This one takes
files with one variant on each line:

```python
import sys

found, known = (set(open(path).read().split()) for path in sys.argv[1:3])
with open(sys.argv[3], "w") as out:
    print("item", "outcome", "detail", sep="\t", file=out)
    for variant in sorted(found | known):
        outcome = "extra" if variant not in known else "right" if variant in found else "wrong"
        print(variant, outcome, "", sep="\t", file=out)
```

The known answers of `sample1` go in `answers/sample1.txt`.
[Files of a benchmark](benchmark.md) has every setting.

## Run it

In the benchmark's folder, see what there is to run:

```bash
harness plan
```

Run it, three at a time. This downloads the samples first:

```bash
harness run -j 3
```

Then write `report.html`, and open it in a browser:

```bash
harness report
```

## Change something

Edit the pipeline. Before you run it again, write down what you expect:

```bash
harness change mine "Trim adapters first" --expect "Fewer extra variants, none lost"
```

Then run it, and write the report again:

```bash
harness run -j 3
```

```bash
harness report
```

The report compares the new version with the last one, and shows what you expected beside
what came out.

When you have looked at the results, free some space:

```bash
harness clean
```
