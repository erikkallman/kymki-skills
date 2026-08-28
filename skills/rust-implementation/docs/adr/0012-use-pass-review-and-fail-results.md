# Use pass, review, and fail check results

Each independent check returns `pass`, `review`, or `fail` with specific
evidence. `pass` lets the Proposed Change continue, `review` pauses the Run for
the user's decision, and `fail` sends the change back to its Worker
automatically. Three results are more complex than a binary gate, but they keep
human judgment separate from corrections an agent can make directly.
