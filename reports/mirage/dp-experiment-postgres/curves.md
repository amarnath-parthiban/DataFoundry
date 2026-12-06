# Data Mirage `dp` generator: fidelity and privacy risk against epsilon

Seeds 0, 1, 2; each cell is the mean over seeds, with the range in brackets when it is wider than 0.01. Epsilon is the budget per table. `-` means nothing was measured. Ticket 109 and ADR 0013 say what the guarantee covers.

## northwind: fidelity

| epsilon | column | pair | baseline pair | cross pair | pass | missed |
|---|---|---|---|---|---|---|
| copula (no DP) | 0.897 [0.876, 0.929] | 0.945 | 0.882 [0.864, 0.909] | 0.964 | yes | - |
| 0.1 | 0.611 [0.520, 0.667] | 0.716 [0.641, 0.773] | 0.882 [0.864, 0.909] | 0.959 [0.951, 0.968] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 0.2 | 0.604 [0.556, 0.664] | 0.754 [0.687, 0.834] | 0.882 [0.864, 0.909] | 0.963 [0.954, 0.976] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 0.5 | 0.680 [0.636, 0.738] | 0.806 [0.751, 0.838] | 0.882 [0.864, 0.909] | 0.947 [0.942, 0.956] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 1.0 | 0.739 [0.725, 0.747] | 0.869 [0.813, 0.913] | 0.882 [0.864, 0.909] | 0.967 | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 2.0 | 0.788 [0.747, 0.814] | 0.886 [0.860, 0.908] | 0.882 [0.864, 0.909] | 0.966 [0.956, 0.976] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 5.0 | 0.835 [0.816, 0.845] | 0.930 [0.891, 0.954] | 0.882 [0.864, 0.909] | 0.961 [0.949, 0.970] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 10.0 | 0.842 [0.821, 0.870] | 0.967 [0.947, 0.977] | 0.882 [0.864, 0.909] | 0.941 [0.930, 0.954] | no | median_column_fidelity |

## northwind: privacy audit

| epsilon | exact copy | rare-copy excess | judged rare-copy excess | DCR share | judged DCR share | judged membership AUC | pass | missed |
|---|---|---|---|---|---|---|---|---|
| copula (no DP) | 1.000 | -0.008 [-0.023, 0.015] | -0.021 | 0.889 [0.667, 1.000] | 0.543 [0.520, 0.571] | 0.534 [0.506, 0.551] | yes | - |
| 0.1 | 0.974 [0.922, 1.000] | 0.070 [-0.023, 0.255] | -0.023 | 0.902 [0.707, 1.000] | 0.520 [0.494, 0.571] | 0.511 [0.498, 0.522] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 0.2 | 1.000 | 0.222 [0.036, 0.566] | -0.023 | 0.963 [0.889, 1.000] | 0.523 [0.511, 0.542] | 0.503 [0.486, 0.521] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 0.5 | 0.961 [0.882, 1.000] | 0.134 [-0.023, 0.428] | -0.023 | 0.785 [0.667, 1.000] | 0.529 [0.509, 0.552] | 0.512 [0.497, 0.523] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 1.0 | 1.000 | 0.180 [-0.023, 0.566] | -0.023 | 0.640 [0.623, 0.649] | 0.528 [0.520, 0.542] | 0.511 [0.492, 0.535] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 2.0 | 1.000 | -0.023 | -0.023 | 0.794 [0.537, 1.000] | 0.521 [0.497, 0.537] | 0.518 [0.495, 0.546] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 5.0 | 1.000 | -0.023 | -0.023 | 0.779 [0.578, 1.000] | 0.526 [0.504, 0.537] | 0.523 [0.491, 0.579] | no | copula_beats_baseline, median_column_fidelity, median_pair_fidelity |
| 10.0 | 1.000 | -0.023 | -0.023 | 0.939 [0.818, 1.000] | 0.533 [0.508, 0.551] | 0.531 [0.501, 0.552] | no | median_column_fidelity |

## pagila: fidelity

| epsilon | column | pair | baseline pair | cross pair | pass | missed |
|---|---|---|---|---|---|---|
| copula (no DP) | 1.000 | 0.993 | 0.990 | 0.999 | yes | - |
| 0.1 | 1.000 | 0.939 [0.934, 0.946] | 0.990 | 0.999 | no | copula_beats_baseline, dcr_share |
| 0.2 | 1.000 | 0.943 [0.923, 0.955] | 0.990 | 0.999 | no | copula_beats_baseline |
| 0.5 | 1.000 | 0.979 [0.971, 0.993] | 0.990 | 0.998 | no | copula_beats_baseline |
| 1.0 | 1.000 | 0.984 [0.972, 0.993] | 0.990 | 0.998 | no | copula_beats_baseline |
| 2.0 | 1.000 | 0.990 | 0.990 | 0.997 | no | copula_beats_baseline |
| 5.0 | 1.000 | 0.992 | 0.990 | 0.995 | no | copula_beats_baseline |
| 10.0 | 1.000 | 0.993 | 0.990 | 0.996 | no | copula_beats_baseline |

## pagila: privacy audit

| epsilon | exact copy | rare-copy excess | judged rare-copy excess | DCR share | judged DCR share | judged membership AUC | pass | missed |
|---|---|---|---|---|---|---|---|---|
| copula (no DP) | 1.000 | 0.000 | -0.001 | 0.565 [0.545, 0.593] | 0.565 [0.545, 0.593] | 0.556 [0.542, 0.568] | yes | - |
| 0.1 | 1.000 | 0.002 | -0.001 | 0.542 [0.500, 0.619] | 0.542 [0.500, 0.619] | 0.522 [0.512, 0.533] | no | copula_beats_baseline, dcr_share |
| 0.2 | 1.000 | 0.000 | -0.001 | 0.527 [0.507, 0.562] | 0.527 [0.507, 0.562] | 0.530 [0.508, 0.554] | no | copula_beats_baseline |
| 0.5 | 1.000 | 0.000 | -0.001 | 0.528 [0.506, 0.572] | 0.528 [0.506, 0.572] | 0.530 [0.522, 0.538] | no | copula_beats_baseline |
| 1.0 | 1.000 | 0.000 | -0.001 | 0.509 [0.500, 0.515] | 0.509 [0.500, 0.515] | 0.523 [0.510, 0.532] | no | copula_beats_baseline |
| 2.0 | 1.000 | 0.000 | -0.001 | 0.527 [0.518, 0.537] | 0.527 [0.518, 0.537] | 0.521 [0.504, 0.538] | no | copula_beats_baseline |
| 5.0 | 1.000 | 0.000 | -0.001 | 0.518 [0.513, 0.527] | 0.518 [0.513, 0.527] | 0.522 [0.501, 0.543] | no | copula_beats_baseline |
| 10.0 | 1.000 | 0.000 | -0.001 | 0.534 [0.511, 0.554] | 0.534 [0.511, 0.554] | 0.547 [0.512, 0.576] | no | copula_beats_baseline |

## adventureworks: fidelity

| epsilon | column | pair | baseline pair | cross pair | pass | missed |
|---|---|---|---|---|---|---|
| copula (no DP) | 0.987 | 0.982 | 0.836 | 0.926 | no | rare_copy_rate |
| 0.1 | 0.818 | 0.902 [0.886, 0.911] | 0.836 | 0.924 [0.918, 0.932] | no | dcr_share, median_column_fidelity, median_pair_fidelity |
| 0.2 | 0.854 [0.835, 0.873] | 0.914 [0.898, 0.922] | 0.836 | 0.924 | no | dcr_share, median_column_fidelity, median_pair_fidelity |
| 0.5 | 0.897 | 0.943 | 0.836 | 0.927 [0.921, 0.934] | no | dcr_share |
| 1.0 | 0.927 | 0.956 | 0.836 | 0.922 | no | dcr_share |
| 2.0 | 0.949 | 0.965 [0.958, 0.970] | 0.836 | 0.922 [0.915, 0.928] | no | dcr_share |
| 5.0 | 0.956 | 0.981 | 0.836 | 0.929 | no | dcr_share |
| 10.0 | 0.958 | 0.987 | 0.836 | 0.927 | no | dcr_share |

## adventureworks: privacy audit

| epsilon | exact copy | rare-copy excess | judged rare-copy excess | DCR share | judged DCR share | judged membership AUC | pass | missed |
|---|---|---|---|---|---|---|---|---|
| copula (no DP) | 1.000 | 0.023 [0.002, 0.064] | 0.002 | 0.951 [0.882, 1.000] | 0.577 [0.557, 0.598] | 0.619 [0.587, 0.657] | no | rare_copy_rate |
| 0.1 | 1.000 | 0.207 | -0.000 | 1.000 | 0.669 [0.527, 0.884] | 0.528 [0.520, 0.544] | no | dcr_share, median_column_fidelity, median_pair_fidelity |
| 0.2 | 1.000 | 0.218 [0.207, 0.242] | -0.000 | 1.000 | 0.677 [0.532, 0.872] | 0.517 [0.513, 0.525] | no | dcr_share, median_column_fidelity, median_pair_fidelity |
| 0.5 | 1.000 | 0.228 [0.207, 0.271] | -0.000 | 0.938 [0.812, 1.000] | 0.667 [0.541, 0.887] | 0.520 [0.514, 0.531] | no | dcr_share |
| 1.0 | 1.000 | 0.207 | -0.000 | 1.000 | 0.659 [0.517, 0.887] | 0.542 [0.518, 0.556] | no | dcr_share |
| 2.0 | 1.000 | 0.207 | -0.000 | 0.961 [0.882, 1.000] | 0.672 [0.524, 0.893] | 0.531 [0.517, 0.559] | no | dcr_share |
| 5.0 | 1.000 | 0.245 [0.207, 0.321] | -0.000 | 0.961 [0.882, 1.000] | 0.661 [0.521, 0.893] | 0.524 [0.515, 0.537] | no | dcr_share |
| 10.0 | 1.000 | 0.264 [0.207, 0.380] | -0.000 | 1.000 | 0.669 [0.528, 0.894] | 0.519 | no | dcr_share |
