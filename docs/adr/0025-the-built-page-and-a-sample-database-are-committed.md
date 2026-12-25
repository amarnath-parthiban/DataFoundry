# 25. The built page and a sample database are committed

Date: 2026-12-25. Status: proposed; accepted when the maintainer merges it. It is part of roadmap item S5.1.

## Context

A visitor should get from a clone to a first Verdict in under ten minutes, with one command after the package install and no database server, model or further download. The page is a Vite build, which needs Node.js and an `npm ci`. The sample database was downloaded on first use.

## Decision

- **The built page is committed** in `apps/web/dist`. CI builds it from source on every pull request and fails when the result differs from the committed files.
- **The licences of the libraries in the build** are committed beside it, in `licenses.md`, which Vite writes.
- **A copy of Chinook 1.4.5 with its declared keys removed** (474 KB) is part of the CLI package, with its MIT notice. It is the file that `prepare_benchmark` builds from the pinned download.
- **`datafoundry demo` uses the model that never trained on Chinook,** as `scripts/demo_platform.py` does, so its answers are inferred and not remembered.

## Alternatives

- **Ask the visitor for Node.js.** It is a second toolchain and a second download, for a page they do not change.
- **Build the page in the release and download it.** The demo would need the network, and a clone of `main` would get the page of the last release.
- **Download Chinook, as the scripts do.** The demo would fail offline.
- **A small database written by hand.** It would show an easy case that we chose, not a schema somebody else designed.

## Consequences

- A change to `apps/web/src`, or to the report kit's stylesheet, needs `npm run build` and the new files in the same commit. Two branches that change the page conflict in `dist`; build again to resolve it.
- Each change to the page adds about 250 KB to the repository's history, 80 KB compressed.
- A reviewer cannot read the built script. The CI comparison is what ties it to its source.
- The bundled database is not a benchmark: evaluation still uses the pinned download.
