# Data Mirage `dp` generator: fidelity and privacy risk against epsilon

Seeds 0, 1, 2; each cell is the mean over seeds, with the range in brackets when it is wider than 0.01. Epsilon is the budget per table. `-` means nothing was measured. Ticket 109 and ADR 0013 say what the guarantee covers.

## chinook: fidelity

| epsilon | column | pair | baseline pair | cross pair | pass | missed |
|---|---|---|---|---|---|---|
| copula (no DP) | 0.968 [0.959, 0.975] | 0.923 [0.913, 0.940] | 0.754 [0.685, 0.789] | 0.762 [0.714, 0.858] | yes | - |
| 0.1 | 0.730 [0.721, 0.745] | 0.837 [0.628, 0.976] | 0.754 [0.685, 0.789] | 0.778 [0.714, 0.820] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 0.2 | 0.765 [0.735, 0.784] | 0.870 [0.787, 0.940] | 0.754 [0.685, 0.789] | 0.614 [0.487, 0.765] | no | median_column_fidelity, median_pair_fidelity |
| 0.5 | 0.874 [0.859, 0.888] | 0.874 [0.839, 0.901] | 0.754 [0.685, 0.789] | 0.721 [0.522, 0.828] | no | median_pair_fidelity |
| 1.0 | 0.903 [0.879, 0.918] | 0.897 [0.864, 0.927] | 0.754 [0.685, 0.789] | 0.712 [0.489, 0.848] | no | median_pair_fidelity |
| 2.0 | 0.920 [0.910, 0.927] | 0.922 | 0.754 [0.685, 0.789] | 0.812 [0.754, 0.843] | yes | - |
| 5.0 | 0.951 [0.937, 0.968] | 0.921 [0.912, 0.935] | 0.754 [0.685, 0.789] | 0.629 [0.356, 0.815] | yes | - |
| 10.0 | 0.955 [0.944, 0.969] | 0.913 | 0.754 [0.685, 0.789] | 0.748 [0.714, 0.816] | yes | - |

## chinook: privacy audit

| epsilon | exact copy | rare-copy excess | judged rare-copy excess | DCR share | judged DCR share | judged membership AUC | pass | missed |
|---|---|---|---|---|---|---|---|---|
| copula (no DP) | 1.000 | -0.007 | -0.007 | 0.805 [0.516, 1.000] | 0.524 [0.512, 0.542] | 0.519 [0.509, 0.529] | yes | - |
| 0.1 | 1.000 | 0.287 [-0.008, 0.487] | -0.007 | 0.757 [0.517, 1.000] | 0.514 [0.500, 0.542] | 0.502 | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 0.2 | 1.000 | 0.254 [0.029, 0.400] | -0.007 | 0.777 [0.661, 1.000] | 0.500 | 0.512 [0.500, 0.520] | no | median_column_fidelity, median_pair_fidelity |
| 0.5 | 1.000 | 0.129 [-0.008, 0.284] | -0.007 | 0.835 [0.505, 1.000] | 0.502 | 0.518 [0.500, 0.549] | no | median_pair_fidelity |
| 1.0 | 1.000 | -0.007 | -0.007 | 0.794 [0.506, 1.000] | 0.507 [0.500, 0.520] | 0.508 [0.500, 0.524] | no | median_pair_fidelity |
| 2.0 | 1.000 | -0.007 | -0.007 | 0.669 [0.506, 0.875] | 0.507 [0.500, 0.515] | 0.521 [0.500, 0.539] | yes | - |
| 5.0 | 1.000 | -0.007 | -0.007 | 0.689 [0.500, 1.000] | 0.504 [0.500, 0.512] | 0.509 [0.500, 0.528] | yes | - |
| 10.0 | 1.000 | -0.007 | -0.007 | 0.814 [0.553, 1.000] | 0.503 [0.500, 0.510] | 0.511 [0.500, 0.527] | yes | - |

## tpch: fidelity

| epsilon | column | pair | baseline pair | cross pair | pass | missed |
|---|---|---|---|---|---|---|
| copula (no DP) | 0.992 | 0.997 | 0.996 | 0.996 | yes | - |
| 0.1 | 0.918 [0.909, 0.925] | 0.943 [0.932, 0.965] | 0.996 | 0.996 | no | copula_beats_baseline |
| 0.2 | 0.968 | 0.977 | 0.996 | 0.995 | no | copula_beats_baseline |
| 0.5 | 0.986 | 0.986 | 0.996 | 0.995 | no | copula_beats_baseline |
| 1.0 | 0.992 | 0.994 | 0.996 | 0.996 | no | copula_beats_baseline |
| 2.0 | 0.993 | 0.994 | 0.996 | 0.995 | no | copula_beats_baseline |
| 5.0 | 0.994 | 0.997 | 0.996 | 0.995 | yes | - |
| 10.0 | 0.993 | 0.998 | 0.996 | 0.996 | yes | - |

## tpch: privacy audit

| epsilon | exact copy | rare-copy excess | judged rare-copy excess | DCR share | judged DCR share | judged membership AUC | pass | missed |
|---|---|---|---|---|---|---|---|---|
| copula (no DP) | 0.000 | -0.000 | -0.000 | 0.577 [0.517, 0.690] | 0.528 [0.517, 0.544] | 0.596 [0.578, 0.613] | yes | - |
| 0.1 | 0.000 | -0.000 | -0.000 | 0.554 [0.531, 0.593] | 0.554 [0.531, 0.593] | 0.518 [0.512, 0.529] | no | copula_beats_baseline |
| 0.2 | 0.000 | -0.000 | -0.000 | 0.531 [0.511, 0.560] | 0.528 [0.511, 0.551] | 0.531 [0.524, 0.536] | no | copula_beats_baseline |
| 0.5 | 0.000 | -0.000 | -0.000 | 0.550 [0.520, 0.600] | 0.528 [0.520, 0.533] | 0.515 [0.508, 0.528] | no | copula_beats_baseline |
| 1.0 | 0.000 | -0.000 | -0.000 | 0.554 [0.520, 0.620] | 0.520 | 0.535 [0.525, 0.547] | no | copula_beats_baseline |
| 2.0 | 0.000 | -0.000 | -0.000 | 0.524 [0.511, 0.532] | 0.518 [0.510, 0.532] | 0.522 [0.513, 0.528] | no | copula_beats_baseline |
| 5.0 | 0.000 | -0.000 | -0.000 | 0.543 [0.511, 0.600] | 0.518 [0.511, 0.525] | 0.524 | yes | - |
| 10.0 | 0.000 | -0.000 | -0.000 | 0.559 [0.518, 0.630] | 0.522 [0.518, 0.529] | 0.533 [0.518, 0.541] | yes | - |
