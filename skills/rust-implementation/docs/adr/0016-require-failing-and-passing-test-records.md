# Require failing and passing test records

Every Work Slice must include a Failing Test Record from before implementation
and a Passing Test Record for the same focused test afterward. If the test
already passes, the Worker requests `review` instead of claiming a test-driven
change. Saving the commands and relevant output adds coordination data, but
makes the red-to-green sequence observable rather than relying on an agent's
summary.
