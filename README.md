# pipeline-dev-harness

Find out how well a bioinformatics pipeline does while you develop it, and whether a
change makes it better.

You bring samples with known answers, and one or more pipelines: CWL, Nextflow, or
anything else that runs from a command line. The harness runs them, with fewer and fewer
reads or different settings if you like, compares what comes out with the known answers, and
writes a report.

**[Documentation](https://dfornika.github.io/pipeline-dev-harness/)** ·
[Get started](https://dfornika.github.io/pipeline-dev-harness/getting-started/) ·
[Example report](https://dfornika.github.io/pipeline-dev-harness/assets/example-report.html)

> **An early version, for development only.** Its results say how a pipeline did on
> some samples. They aren't a validation.

## Install

It needs Python 3.11 or later. In a clone of this repository:

```bash
uv tool install --editable .
```

## Use

In a folder with a [benchmark](https://dfornika.github.io/pipeline-dev-harness/benchmark/),
such as [examples/tiling-amplicons](examples/tiling-amplicons/) or
[examples/bacterial-typing](examples/bacterial-typing/):

```bash
harness run -j 3
```

```bash
harness report
```

## Develop

Run the tests:

```bash
python3 -m unittest
```

Preview the documentation, which is in `docs/`:

```bash
uv run --no-project --with-requirements requirements-docs.txt zensical serve
```

## Licence

[MIT](LICENSE)
