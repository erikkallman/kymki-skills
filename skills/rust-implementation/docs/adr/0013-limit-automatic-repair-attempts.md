# Limit automatic repair to two attempts

A Worker may revise a failed Proposed Change automatically twice, with the
relevant checks rerun after each Repair Attempt. If the change still fails, the
Coordinator converts the result to `review` and presents the evidence and prior
attempts to the user. This may pause work that another retry could fix, but it
prevents silent loops and makes repeated failure visible.
