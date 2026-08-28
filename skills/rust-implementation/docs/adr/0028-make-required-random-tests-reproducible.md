# Make required random tests reproducible

Scientific code receives randomness explicitly through a seed, generator, or
generated input. Required tests use fixed seeds, report the seed on failure, and
never depend on the clock or thread-local randomness. Unseeded exploration,
fuzzing, and long statistical runs remain separate from required checks; this
trades some random coverage per run for repeatable failures and reviewable
evidence.
