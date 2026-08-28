# Require runnable failing tests

A Failing Test Record counts only when the test compiles, runs, and fails on the
expected behavior. For a new interface, the Worker may add the smallest
placeholder needed to make the test runnable before capturing the record;
temporary compiler errors do not count as test evidence. Every Proposed Change
must be compiler-clean before it leaves the Worker, trading a small amount of
scaffolding for an objective TDD signal.
