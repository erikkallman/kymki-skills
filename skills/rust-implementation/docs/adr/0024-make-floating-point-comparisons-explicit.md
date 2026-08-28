# Make floating-point comparisons explicit

Exact floating-point equality is used only when exact representation is part of
the behavior. Other comparisons name how error is measured, use a stated and
justified absolute or relative tolerance, and define the treatment of zero,
`NaN`, and infinity. This requires more explanation than a shared magic epsilon,
but keeps numerical evidence distinct from mathematical equality and makes
failures interpretable.
