# 40. Formula reference: verified subset

These formulas are **implemented or directly delegated** at the cited calls. This is not yet the complete formula encyclopedia. `yᵢ` means an observed target, `ŷᵢ` its prediction, `n` the number of valid pairs, and `Σ` a sum. Percent metrics multiply a ratio by 100. Units are target units unless described otherwise.

| Formula | Meaning and worked example | Implementation |
|---|---|---|
| `MAE = Σ|yᵢ−ŷᵢ|/n` | Mean absolute error. Actual 10,20; predicted 12,16 gives `(2+4)/2=3` target units. | [evaluation/metrics.py](../../agents/evaluation/metrics.py#L9) |
| `MSE = Σ(yᵢ−ŷᵢ)²/n` | Mean squared error. Same data: `(4+16)/2=10` squared units. | [evaluation/metrics.py](../../agents/evaluation/metrics.py#L9) |
| `RMSE = √MSE` | Error in target units, with larger misses emphasized. Same data: `√10≈3.16`. | [forecasting/metrics.py](../../agents/forecasting/metrics.py#L14) |
| `MAPE = 100×mean(|yᵢ−ŷᵢ|/|yᵢ|)` | Average relative error; unavailable in evaluation if any `yᵢ=0`. | [evaluation/metrics.py](../../agents/evaluation/metrics.py#L9) |
| `sMAPE = 200×mean(|yᵢ−ŷᵢ|/(|yᵢ|+|ŷᵢ|))` | Symmetric relative error; evaluation returns unavailable if any pair has zero denominator. | [evaluation/metrics.py](../../agents/evaluation/metrics.py#L9) |
| `WAPE = 100×Σ|yᵢ−ŷᵢ|/Σ|yᵢ|` | Total relative error; unavailable if all actual magnitude sums to zero. | [evaluation/metrics.py](../../agents/evaluation/metrics.py#L9) |
| `MASE = MAE / mean(|train_t−train_(t−m)|)` | Scales holdout error by training seasonal lag `m`; unavailable in evaluation when scale is zero. | [evaluation/metrics.py](../../agents/evaluation/metrics.py#L9) |
| `R² = 1−Σ(yᵢ−ŷᵢ)²/Σ(yᵢ−ȳ)²` | Fraction of holdout variation explained; can be negative, unavailable for constant or one-point holdout. | [evaluation/metrics.py](../../agents/evaluation/metrics.py#L9) |
| `quality=clip(100−Σpenalties,0,100)` | Missing, duplicate, constant, severe-missing and dirty-type penalties; 10% missing cells alone produces 96. | [preprocessing/formulas.py](../../agents/preprocessing/formulas.py#L11) |
| `reliability=Σ(component_score×weight/100)` | Eight weighted evidence dimensions. A 100-point accuracy component contributes 25 to the total. Missing dimensions contribute zero. | [evaluation/pipeline.py](../../agents/evaluation/pipeline.py#L154) |
| `scenario_total=SUM(column)×(1+change_percent/100)` | Assumed arithmetic change; 200 with +10% becomes 220. No causal claim. | [BI/decisions.py](../../agents/business_intelligence/decisions.py#L53) |
| `outcome=Σ(coefficientᵢ×sampled_inputᵢ)` | Monte Carlo outcome for independently sampled user-specified inputs. | [BI/decisions.py](../../agents/business_intelligence/decisions.py#L193) |

**Library-delegated methods:** SARIMAX, exponential smoothing, Theta, Prophet, `scipy.stats` correlations, `scipy.optimize.linprog`, and PyTorch LSTM have mathematics inside third-party packages. The repository configures and calls them; it does not implement their solvers from first principles. Exact methods and conditions are in [forecasting models](../../agents/forecasting/models.py) and [BI analysis](../../agents/business_intelligence/analysis.py#L132). The educational equations for those methods still need detailed treatment.
