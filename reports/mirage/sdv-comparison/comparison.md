# Data Mirage copula against SDV

Seeds 0, 1, 2; each cell is the mean over seeds. Same pass bar (version 2) for both. SDV is `GaussianCopulaSynthesizer` per table on the columns Data Mirage models; keys, links and the 20% holdout are Data Mirage's (ADR 0011).

| benchmark | generator | pass | column fidelity | pair fidelity | rare-copy excess | DCR share | seconds | missed |
|---|---|---|---|---|---|---|---|---|
| adventureworks | gaussian_copula | no | 0.988 | 0.986 | 0.023 | 0.951 | 52.411 | rare_copy_rate |
| adventureworks | sdv | no | 0.824 | 0.977 | 0.755 | 0.958 | 106.143 | dcr_share, median_column_fidelity, rare_copy_rate |
| chinook | gaussian_copula | yes | 0.968 | 0.923 | -0.007 | 0.805 | 0.525 | - |
| chinook | sdv | no | 0.781 | 0.855 | 0.038 | 0.675 | 1.334 | median_column_fidelity, median_pair_fidelity, rare_copy_rate |
| northwind | gaussian_copula | no | 0.913 | 0.937 | -0.008 | 0.889 | 0.458 | rare_copy_rate |
| northwind | sdv | no | 0.873 | 0.942 | 0.013 | 0.668 | 1.588 | median_column_fidelity, rare_copy_rate |
| pagila | gaussian_copula | yes | 1.000 | 0.994 | 0.000 | 0.565 | 2.202 | - |
| pagila | sdv | yes | 1.000 | 0.995 | 0.000 | 0.543 | 4.234 | - |
| tpch | gaussian_copula | yes | 0.992 | 0.997 | -0.000 | 0.577 | 7.714 | - |
| tpch | sdv | yes | 0.978 | 0.998 | -0.000 | 0.553 | 16.989 | - |
