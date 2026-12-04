"""SDV's per-table Gaussian copula behind the `Generator` port (ADR 0011). Needs the `sdv` extra.

SDV is under the Business Source License 1.1, so it is never a core dependency, and nothing
imports this module unless the `sdv` generator is asked for. SDV models only the columns the
built-in generator models, fitted on the same rows. Keys, links, the held-out rows and the
columns made at random come from the built-in generator, so the integrity check and the
privacy audit mean the same as for the copula. Rare labels are not dropped: SDV's output is
audited, not filtered.
"""

import dataclasses
import logging
from collections.abc import Callable, Mapping

import pandas as pd
from sdv.metadata import Metadata
from sdv.single_table import GaussianCopulaSynthesizer

from data_mirage.domain.generation import Generated, as_numbers, generate, number_decoder
from data_mirage.domain.model import Blueprint, GeneratedTable, GenerationConfig, SourceTable

# SDV logs every fit and sample at INFO, some under bare class names; Data Mirage logs its own.
for _name in ("sdv", "copulas", "rdt", "SingleTableSynthesizer", "Metadata", "SingleTableMetadata"):
    logging.getLogger(_name).setLevel(logging.WARNING)


def generate_with_sdv(
    blueprint: Blueprint, source: Mapping[str, SourceTable], config: GenerationConfig
) -> Generated:
    made = generate(
        blueprint, source, config.model_copy(update={"generator": "independent_marginals"})
    )
    return dataclasses.replace(
        made,
        tables=tuple(
            _resample(table, summary.columns, source[table.name], made.fitted[table.name], config)
            for table, summary in zip(made.tables, made.summaries, strict=True)
        ),
    )


def _resample(
    table: GeneratedTable,
    methods: Mapping[str, str],
    source: SourceTable,
    fitted: tuple[int, ...],
    config: GenerationConfig,
) -> GeneratedTable:
    frame: dict[str, list[object]] = {}
    sdtypes: dict[str, dict[str, str]] = {}
    decoders: dict[str, Callable[[object], object]] = {}
    for name, method in methods.items():
        seen = [source.columns[name][i] for i in fitted] if name in source.columns else []
        if method not in ("marginal", "categorical") or all(v is None for v in seen):
            continue
        numbers = as_numbers(seen)
        if numbers is not None:
            frame[name] = numbers.tolist()
            sdtypes[name] = {"sdtype": "numerical"}
            decoders[name] = _number(seen)
        else:  # booleans and labels, mapped back to the source's own values
            labels = {str(v): v for v in seen if v is not None}
            frame[name] = [None if v is None else str(v) for v in seen]
            sdtypes[name] = {"sdtype": "categorical"}
            decoders[name] = _label(labels)
    if len(fitted) < 2 or not frame or table.rows == 0:
        return table
    metadata = Metadata.load_from_dict({"tables": {"t": {"columns": sdtypes}}})
    synthesizer = GaussianCopulaSynthesizer(metadata)
    synthesizer.fit({"t": pd.DataFrame(frame)})
    # shortcut: SDV 2.x has no public seed; pinned <3, revisit if the extra's range widens.
    synthesizer._set_random_state(config.seed)
    sample = synthesizer.sample(num_rows=table.rows)["t"]
    columns = dict(table.columns)
    for name, decode in decoders.items():
        columns[name] = [decode(x) for x in sample[name].tolist()]
    return GeneratedTable(name=table.name, columns=columns)


def _label(labels: Mapping[str, object]) -> Callable[[object], object]:
    return lambda x: None if pd.isna(x) else labels[str(x)]


def _number(seen: list[object]) -> Callable[[object], object]:
    decode = number_decoder(seen)
    whole = all(isinstance(v, int) for v in seen if v is not None)

    def number(x: object) -> object:
        if pd.isna(x):
            return None
        assert isinstance(x, float | int)
        return round(x) if whole else decode(float(x))

    return number
