"""First-step dependence and local explanations for a fitted recursive tree."""

import numpy as np
import pandas as pd


def diagnostics(reg, names, history, m, rows, actual=None):
    # Only vary distinct primitive lag coordinates. Rebuild all coupled features.
    positions = sorted({1, 2, 3, m})
    width = max(positions)
    lagged = np.array(
        [
            [history[i - k] for k in positions]
            for i in range(max(width, len(history) - 255), len(history) + 1)
        ]
    )
    if len(lagged) < 20:
        return {}
    first = {c["feature"]: c["feature_value"] for c in rows[0]["contributions"]}

    def predict(raw):
        raw = np.asarray(raw)
        table = pd.DataFrame([first] * len(raw))
        for k in (1, 2, 3, m):
            table["lag_" + str(k)] = raw[:, positions.index(k)]
        table["lag_m"] = raw[:, positions.index(m)]
        table["roll_mean_3"] = raw[:, :3].mean(axis=1)
        table["roll_std_3"] = raw[:, :3].std(axis=1)
        return reg.predict(table[names])

    center = lagged[-1]
    if not np.isclose(predict([center])[0], rows[0]["prediction"]):
        return {}
    grid = np.unique(np.quantile(lagged[:, 0], [0.1, 0.25, 0.5, 0.75, 0.9]))
    samples = lagged[-32:].copy()
    curves = []
    for v in grid:
        samples[:, 0] = v
        curves.append(predict(samples))
    results = {
        "PDP_ICE": dict(
            feature="lag_1",
            grid=grid.tolist(),
            mean=np.mean(curves, axis=1).tolist(),
            individual=np.array(curves).T.tolist(),
            scope="First-step calendar and schedule held fixed, rolling inputs recomputed, up to 32 recent windows",
        )
    }
    try:
        from lime.lime_tabular import LimeTabularExplainer

        labels = ["lag_" + str(k) for k in positions]
        runs = []
        for seed in (42, 43):
            engine = LimeTabularExplainer(
                lagged,
                mode="regression",
                feature_names=labels,
                discretize_continuous=False,
                sample_around_instance=True,
                random_state=seed,
            )
            explanation = engine.explain_instance(
                center, predict, num_features=len(labels), num_samples=512
            )
            if np.isfinite(explanation.score):
                runs.append(
                    dict(
                        seed=seed,
                        weighted_r2=float(explanation.score),
                        local_prediction=float(explanation.local_pred[0]),
                        weights={name: float(w) for name, w in explanation.as_list()},
                    )
                )
        if runs:
            results["lime_package"] = dict(
                method="lime.lime_tabular.LimeTabularExplainer",
                runs=runs,
                prediction=rows[0]["prediction"],
                scope="First step only. Gaussian perturbations can violate historical correlations. Weighted R2 is local in-sample fidelity.",
            )
    except (ImportError, ValueError, TypeError, RuntimeError):
        pass
    if actual is not None and len(rows) >= 5:
        X = pd.DataFrame(
            [
                {c["feature"]: c["feature_value"] for c in r["contributions"]}
                for r in rows
            ]
        )[names]
        mask = np.isfinite(actual)
        if mask.sum() >= 5:

            def rmse(x):
                return float(
                    np.sqrt(
                        np.mean((reg.predict(x)[mask] - np.asarray(actual)[mask]) ** 2)
                    )
                )

            base = rmse(X)
            rng = np.random.default_rng(42)
            results["permutation_importance"] = []
            for label, cols in [
                (
                    "lag and rolling block",
                    [c for c in names if c.startswith(("lag_", "roll_"))],
                ),
                (
                    "calendar and time",
                    [
                        c
                        for c in names
                        if not c.startswith(("lag_", "roll_", "external_"))
                    ],
                ),
                ("external schedule", [c for c in names if c.startswith("external_")]),
            ]:
                if not cols:
                    continue
                errors = []
                for _ in range(8):
                    changed = X.copy()
                    changed[cols] = X[cols].to_numpy()[rng.permutation(len(X))]
                    errors.append(rmse(changed) - base)
                results["permutation_importance"].append(
                    dict(
                        block=label,
                        baseline_rmse=base,
                        mean_delta_rmse=float(np.mean(errors)),
                        sd=float(np.std(errors)),
                        scope="Holdout on fixed recursive feature rows. Joint block shuffle can break temporal associations.",
                    )
                )
    return results
