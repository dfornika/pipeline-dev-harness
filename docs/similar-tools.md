# Similar tools

Looked up on 2026-12-27, from their documentation rather than from using them:

- [Omnibenchmark](https://docs.omnibenchmark.org/) (University of Zurich) is the closest: benchmarks as a YAML
  plan of datasets, methods and metrics, run with Snakemake, with parameter sweeps, and only what changed runs again.
  Each step is a git repository with an entry point.
- [OpenEBench](https://openebench.bsc.es/) (ELIXIR) and [Open Problems](https://github.com/openproblems-bio/openproblems)
  are platforms where communities compare methods.
- [nf-core/variantbenchmarking](https://nf-co.re/variantbenchmarking) and
  [NCBench](https://github.com/ncbench/ncbench-workflow) compare variant calls with a truth set. A judge
  script could use the tools that they use.

Those are for comparing finished methods. This is for changing one: few reads to many, a version with the one
before it, expectations written down first, how sure the numbers are, samples held out, and cleaning up. We
haven't found a tool with those, which doesn't mean that there is none.
